'use strict';
// In-process matches between two named players, as mirrored pairs (the same deal
// twice with seats swapped), spread over worker threads.
//   node sim/arena.js --a flat:16 --b rule --pairs 50 [--threads 10] [--seed 1] [--out FILE]
//                      [--setup full|draft]   (Corporate Era, Prelude and Colonies; draft: and a draft each generation)
//                      [--record FILE]   (append one line per search decision, for sim/fit_policy.py)
const {Worker, isMainThread, parentPort, workerData} = require('worker_threads');
const os = require('os');
const fs = require('fs');

const T975 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179,
  2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056,
  2.052, 2.048, 2.045, 2.042];
const t975 = (df) => (df >= 1 && df <= T975.length ? T975[df - 1] : 1.96);

/** One game: the deal for `seed`; side A sits in seat 0 unless `swap`. */
function playGame({a, b, seed, swap, record, setup}) {
  const E = require('./engine');
  const {make} = require('./players');
  const game = E.newGame(seed, E.SETUPS[setup || 'base']);
  const sides = swap ? ['B', 'A'] : ['A', 'B'];
  const agents = {};
  const records = record ? [] : undefined;
  game.players.forEach((p, i) => { agents[p.color] = {side: sides[i], agent: make(sides[i] === 'A' ? a : b, seed * 4 + (sides[i] === 'A' ? 1 : 2) + (swap ? 2 : 0), {record: records})}; });
  const t0 = Date.now();
  let steps = 0;
  try {
    while (!E.over(game)) {
      const players = E.waiting(game);
      if (!players.length) throw Object.assign(new Error(`nobody to move in phase ${game.phase}`), {blame: 'both'});
      for (const p of players) {
        if (p.getWaitingFor() === undefined) continue;
        try {
          E.apply(p, agents[p.color].agent.act(game, p));
        } catch (e) {
          throw Object.assign(e, {blame: agents[p.color].side});
        }
        if (++steps > 5000) throw Object.assign(new Error('step limit'), {blame: 'both'});
      }
    }
  } catch (e) {
    return {seed, swap, failure: String(e.message).slice(0, 200), blame: e.blame || 'both'};
  }
  const vp = {};
  const s = E.scores(game);
  for (const p of game.players) vp[agents[p.color].side] = s[p.color];
  const stats = {};
  for (const c of Object.keys(agents)) stats[agents[c].side] = agents[c].agent.stats;
  return {seed, swap, vp, gen: game.generation, steps, seconds: (Date.now() - t0) / 1000, stats, records};
}

if (!isMainThread) {
  parentPort.on('message', (job) => parentPort.postMessage(playGame({...workerData, ...job})));
} else if (require.main === module) {
  const args = {};
  const argv = process.argv.slice(2);
  for (let i = 0; i < argv.length; i += 2) args[argv[i].replace(/^--/, '')] = argv[i + 1];
  if (!args.a || !args.b || !args.pairs) {
    console.error('usage: node sim/arena.js --a PLAYER --b PLAYER --pairs N [--threads T] [--seed S] [--out FILE]');
    process.exit(2);
  }
  if (args.setup && !['base', 'full', 'draft'].includes(args.setup)) {
    console.error('--setup is base, full or draft');
    process.exit(2);
  }
  const pairs = Number(args.pairs);
  const base = Number(args.seed || 1);
  const threads = Math.max(1, Math.min(Number(args.threads || Math.max(1, os.cpus().length - 2)), pairs * 2));
  const jobs = [];
  for (let d = 0; d < pairs; d++) for (const swap of [false, true]) jobs.push({seed: base + d, swap});
  const results = [];
  if (args.out) fs.writeFileSync(args.out, '');
  const t0 = Date.now();
  let live = threads, lost = 0;
  const done = () => {
    const byDeal = new Map();
    for (const r of results) byDeal.set(r.seed, (byDeal.get(r.seed) || []).concat([r]));
    const diffs = [];
    const fail = {A: 0, B: 0, both: 0};
    const wins = {A: 0, B: 0, tie: 0};
    let gens = 0, games = 0, secs = 0;
    const agg = {A: {}, B: {}};
    for (const r of results) {
      if (r.failure) { fail[r.blame]++; continue; }
      games++; gens += r.gen; secs += r.seconds;
      wins[r.vp.A > r.vp.B ? 'A' : r.vp.A < r.vp.B ? 'B' : 'tie']++;
      for (const side of ['A', 'B']) for (const [k, v] of Object.entries(r.stats[side] || {})) agg[side][k] = (agg[side][k] || 0) + v;
    }
    for (const rs of byDeal.values()) {
      if (rs.length === 2 && !rs.some((r) => r.failure)) diffs.push(rs.reduce((x, r) => x + r.vp.A - r.vp.B, 0) / 2);
    }
    const n = diffs.length;
    const mean = n ? diffs.reduce((x, y) => x + y, 0) / n : NaN;
    let ci = '(need 2+ pairs for an interval)';
    if (n >= 2) {
      const sd = Math.sqrt(diffs.reduce((x, y) => x + (y - mean) ** 2, 0) / (n - 1));
      const half = t975(n - 1) * sd / Math.sqrt(n);
      ci = `(95% interval ${(mean - half).toFixed(1)} to ${(mean + half).toFixed(1)})`;
    }
    const wall = (Date.now() - t0) / 1000;
    console.log(`arena: A = ${args.a}, B = ${args.b}; ${n} complete pairs of ${pairs}, ${threads} threads, ${wall.toFixed(0)} s`);
    console.log(`VP difference (A - B) per game: ${mean >= 0 ? '+' : ''}${mean.toFixed(1)} ${ci}`);
    console.log(`Games won: A ${wins.A}, B ${wins.B}, tied ${wins.tie} (of ${games}); mean end generation ${(gens / Math.max(games, 1)).toFixed(1)}; ${(secs / Math.max(games, 1)).toFixed(1)} s per game`);
    console.log(`Failed games: A ${fail.A}, B ${fail.B}, both ${fail.both}${lost ? `; ${lost} lost to worker crashes` : ''}`);
    for (const side of ['A', 'B']) if (Object.keys(agg[side]).length) console.log(`${side} search: ${JSON.stringify(agg[side])}`);
    for (const r of results) if (r.failure) console.log(`  failure seed ${r.seed}${r.swap ? ' (swapped)' : ''}, blame ${r.blame}: ${r.failure}`);
    process.exit(0);
  };
  for (let w = 0; w < threads; w++) {
    const worker = new Worker(__filename, {workerData: {a: args.a, b: args.b, record: Boolean(args.record), setup: args.setup}});
    let current;
    const next = () => {
      current = jobs.shift();
      if (current === undefined) { worker.terminate(); if (--live === 0) done(); return; }
      worker.postMessage(current);
    };
    worker.on('message', (r) => {
      if (r.records) {
        if (args.record) fs.appendFileSync(args.record, r.records.map((x) => JSON.stringify(x)).join('\n') + (r.records.length ? '\n' : ''));
        delete r.records;
      }
      results.push(r);
      if (args.out) fs.appendFileSync(args.out, JSON.stringify(r) + '\n'); // as they finish, so a stopped run keeps them
      if (results.length % 20 === 0) process.stderr.write(`  ${results.length}/${pairs * 2} games, ${((Date.now() - t0) / 1000).toFixed(0)} s\n`);
      next();
    });
    worker.on('error', (e) => {
      lost++;
      if (current) results.push({...current, failure: `worker crashed: ${String(e.message).slice(0, 120)}`, blame: 'both'});
      if (--live === 0) done();
    });
    next();
  }
}

module.exports = {playGame};
