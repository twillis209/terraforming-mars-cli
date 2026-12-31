'use strict';
// Search at the action menu, on clones of the live game.
// flat: every candidate move gets N playouts by the rule policy; best mean wins.
const E = require('./engine');
const M = require('./moves');
const P = require('./policies');
const V = require('./value');

/** Finish `game` with one policy per colour; throws on a stuck game or the step limit. With
 * `until`, a generation, stop at its first action menu: afterwards the game is over or stands there. */
function finish(game, policyFor, until = Infinity, maxSteps = 5000) {
  let steps = 0;
  while (!E.over(game)) {
    const players = E.waiting(game);
    if (!players.length) throw new Error(`nobody to move in phase ${game.phase}`);
    for (const p of players) {
      const input = p.getWaitingFor();
      if (input === undefined) continue;
      if (game.generation >= until && M.isActionMenu(input.toModel(p))) return steps;
      E.apply(p, M.respond(game, p, policyFor(p)));
      if (++steps > maxSteps) throw new Error('step limit');
    }
  }
  return steps;
}

function margin(game, color) {
  const s = E.scores(game);
  let best = -Infinity;
  for (const c of Object.keys(s)) if (c !== color) best = Math.max(best, s[c]);
  return s[color] - best;
}

/**
 * Hide what `color` cannot see in a parsed save: pool the draw pile with every opponent's
 * hand, sort, shuffle by `seed`, and deal back at the same sizes; reseed the engine's
 * generator. The result depends only on the seed and on what `color` can see. The discard
 * pile is treated as known, which slightly overstates what a player sees. Later drafts are dropped:
 * playouts pick and buy at random, so four random cards a player are as good, and faster.
 */
function determinize(save, color, seed) {
  const next = P.mulberry32((Math.imul(seed | 0, 0x9E3779B1) + 97) >>> 0);
  const others = save.players.filter((p) => p.color !== color);
  const pool = save.projectDeck.drawPile.concat(...others.map((p) => p.cardsInHand)).sort();
  for (let i = pool.length - 1; i > 0; i--) {
    const j = Math.floor(next() * (i + 1));
    [pool[i], pool[j]] = [pool[j], pool[i]];
  }
  let at = 0;
  for (const p of others) { p.cardsInHand = pool.slice(at, at + p.cardsInHand.length); at += p.cardsInHand.length; }
  save.projectDeck.drawPile = pool.slice(at);
  save.rng = {kind: 'sfc32', state: [0, 1, 2, 3].map(() => Math.floor(next() * 4294967296))};
  save.gameOptions.draftVariant = false;
  hidePreludes(save, others, next);
  return save;
}

/** Pool the prelude pile with preludes the `others` still hold, shuffle, and deal back at the same sizes. */
function hidePreludes(save, others, next) {
  const deck = save.preludeDeck;
  if (!deck) return;
  const pool = deck.drawPile.concat(...others.map((p) => p.preludeCardsInHand || [])).sort();
  for (let i = pool.length - 1; i > 0; i--) {
    const j = Math.floor(next() * (i + 1));
    [pool[i], pool[j]] = [pool[j], pool[i]];
  }
  for (const p of others) if (p.preludeCardsInHand) p.preludeCardsInHand = pool.splice(0, p.preludeCardsInHand.length);
  deck.drawPile = pool;
}

/** One playout from a serialized position after `body`; the mover's final margin. With `stop`
 * {gens, net} it ends `gens` generations on, if the game has not, with the evaluator's estimate. */
function playout(text, color, body, seed, epsilon, fair, policy, foe = policy, stop) {
  const game = E.load(fair ? determinize(JSON.parse(text), color, seed) : text);
  const me = game.players.find((p) => p.color === color);
  const until = stop && game.generation + stop.gens;
  if (body !== undefined) E.apply(me, body);
  const pol = {};
  game.players.forEach((p, i) => { pol[p.color] = P.byName(p.color === color ? policy : foe, seed * 31 + i, epsilon); });
  finish(game, (p) => pol[p.color], until);
  return E.over(game) ? margin(game, color) : V.estimate(stop.net, game, me);
}

/** `playout`'s `stop` for `gens` generations, or undefined without `gens` or an evaluator for `policy`. */
function stopAt(gens, policy, game) {
  const net = gens && V.forPolicy(policy, game);
  return net ? {gens, net} : undefined;
}

function summary(xs) {
  const n = xs.length;
  if (!n) return {mean: NaN, se: Infinity, n};
  const mean = xs.reduce((a, b) => a + b, 0) / n;
  if (n === 1) return {mean, se: Infinity, n};
  const v = xs.reduce((a, b) => a + (b - mean) ** 2, 0) / (n - 1);
  return {mean, se: Math.sqrt(v / n), n};
}

/** Candidates with the inner policy's own pick first. */
function orderedCandidates(game, player, inner) {
  const own = M.respond(game, player, inner);
  const cands = M.candidates(game, player, inner);
  const card = M.cardOf(own);
  const i = cands.findIndex((c) => c.index === own.index && (c.card === undefined || c.card === card));
  if (i > 0) cands.unshift(cands.splice(i, 1)[0]);
  return {own, cands, ownIsCandidate: i >= 0};
}

/**
 * Flat rollout search. Returns {body, stats} where stats lists every candidate's
 * {label, mean, se, n, failed}; body is the best mean (ties: the earlier, so the
 * inner policy's own pick wins a tie). `gens` stops the playouts early as in `plan`. Falls back to the own pick when there is
 * nothing to compare.
 */
function flat(game, player, {playouts = 16, seed = 1, epsilon = 0, inner, fair = false, policy, foe, record, gens}) {
  inner = inner || P.rule(seed);
  const {own, cands, ownIsCandidate} = orderedCandidates(game, player, inner);
  if (!ownIsCandidate || cands.length < 2 || playouts <= 0) return {body: own, stats: [], searched: false};
  const stop = stopAt(gens, policy, game);
  const text = JSON.stringify(game.serialize());
  const stats = cands.map((c) => ({label: c.label, margins: [], failed: 0}));
  for (let k = 0; k < playouts; k++) {
    const s = seed * 1009 + k;
    cands.forEach((c, j) => {
      try { stats[j].margins.push(playout(text, player.color, c.body, s, epsilon, fair, policy, foe, stop)); } catch (e) { stats[j].failed++; }
    });
  }
  let best = 0, top = -Infinity;
  stats.forEach((st, j) => {
    Object.assign(st, summary(st.margins));
    if (st.n && st.mean > top) { top = st.mean; best = j; }
  });
  if (record) {
    const F = require('./features');
    const state = F.stateOf(game, player);
    const cost = (c) => { const m = /\(cost (\d+)\)/.exec(c.label); return m ? Number(m[1]) : undefined; };
    record.push({gen: game.generation, pick: best,
      cands: cands.map((c, j) => ({f: F.featurize(state, c.label, c.card, cost(c)), mean: stats[j].n ? Math.round(stats[j].mean * 100) / 100 : null}))});
  }
  return {body: cands[best].body, pick: best, stats, searched: true};
}

/**
 * Fair playouts that start from `policy`'s own move. Every candidate gets `playouts` / 4, the
 * best four and the policy's move get the rest, and another move replaces the policy's only
 * when its lead over the same seeds is at least `z` standard errors. With `gens` the playouts
 * stop that many generations on, where there is an evaluator for `policy` (sim/value.js).
 */
function plan(game, player, {playouts = 16, z = 1, seed = 1, policy = 'learned', foe, gens}) {
  let {own, cands, ownIsCandidate} = orderedCandidates(game, player, P.byName(policy, seed));
  // A claim is not put to the playouts: their opponent seldom races for milestones, as people do.
  const {claim, free} = P.loadWeights(policy.split('=')[1], game);
  if (claim && cands[0].label.startsWith('Claim a milestone')) {
    return {body: own, stats: [{label: cands[0].label, n: 0}], searched: false, pick: 0};
  }
  if (free && cands.some((c) => P.isFree(game, player, c.label, c.card))) {
    cands = cands.filter((c, i) => i === 0 || !c.label.startsWith('Pass'));
  }
  if (!ownIsCandidate || cands.length < 2 || playouts <= 0) return {body: own, stats: [], searched: false};
  const stop = stopAt(gens, policy, game);
  const text = JSON.stringify(game.serialize());
  const runs = cands.map(() => []);
  const more = (js, from, to) => {
    for (let k = from; k < to; k++) {
      for (const j of js) {
        try { runs[j][k] = playout(text, player.color, cands[j].body, seed * 1009 + k, 0, true, policy, foe, stop); } catch (e) { /* no result */ }
      }
    }
  };
  const mean = (a) => { const v = a.filter((x) => x !== undefined); return v.length ? v.reduce((s, x) => s + x, 0) / v.length : -Infinity; };
  const all = cands.map((_, j) => j);
  const first = Math.max(2, Math.ceil(playouts / 4));
  more(all, 0, first);
  const kept = all.slice(1).sort((a, b) => mean(runs[b]) - mean(runs[a])).slice(0, 4);
  more([0, ...kept], first, playouts);
  let best = 0, top = 0;
  for (const j of kept) {
    const d = [];
    for (let k = 0; k < playouts; k++) if (runs[0][k] !== undefined && runs[j][k] !== undefined) d.push(runs[j][k] - runs[0][k]);
    const s = summary(d);
    if (s.n > 2 && s.mean > top && s.mean >= z * s.se) { top = s.mean; best = j; }
  }
  const stats = cands.map((c, j) => ({label: c.label, failed: 0, ...summary(runs[j].filter((x) => x !== undefined))}));
  return {body: cands[best].body, pick: best, stats, searched: true};
}

/** Answer every pending non-menu prompt with the rule policy until some player is at
 * an action menu (returned) or the game is over (undefined). Deterministic for a given
 * state and seed, so a tree edge always leads to the same position. */
function advance(game, seed) {
  const pol = {};
  let guard = 0;
  while (!E.over(game)) {
    const players = E.waiting(game);
    if (!players.length) throw new Error(`nobody to move in phase ${game.phase}`);
    for (const p of players) {
      const input = p.getWaitingFor();
      if (input === undefined) continue;
      if (M.isActionMenu(input.toModel(p))) return p;
      if (pol[p.color] === undefined) pol[p.color] = P.rule(seed + (p.color === game.players[0].color ? 0 : 1));
      E.apply(p, M.respond(game, p, pol[p.color]));
      if (++guard > 500) throw new Error('advance: step limit');
    }
  }
  return undefined;
}

/**
 * UCT over action-menu moves of both players. Each simulation clones the root, walks
 * the tree by UCB1 (the root player maximises its final margin, the other minimises
 * it), adds one node, and finishes with a rule playout. Prompts between menus are
 * answered by the rule policy. Returns the most visited root move.
 * c is the exploration constant on margins divided by `scale` VP.
 */
function uct(game, player, {budget = 128, seed = 1, c = 1.4, scale = 20, epsilon = 0, inner}) {
  inner = inner || P.rule(seed);
  const first = orderedCandidates(game, player, inner);
  if (!first.ownIsCandidate || first.cands.length < 2 || budget <= 0) return {body: first.own, stats: [], searched: false};
  const text = JSON.stringify(game.serialize());
  const me = player.color;
  const newNode = () => ({cands: undefined, children: [], n: 0, w: 0, color: undefined});
  const root = newNode();
  root.cands = first.cands;
  root.color = me;
  let failed = 0, maxDepth = 0;
  for (let sim = 0; sim < budget; sim++) {
    try {
      const g = E.load(text);
      let node = root;
      let mover = g.players.find((p) => p.color === me);
      const path = [root];
      let depth = 0;
      let value;
      for (;;) {
        if (node.cands === undefined) {
          node.cands = orderedCandidates(g, mover, P.rule(seed * 131 + depth)).cands;
          node.color = mover.color;
        }
        if (!node.cands.length) break; // nothing to choose here: evaluate by playout
        let j;
        const expand = node.children.length < node.cands.length;
        if (expand) {
          j = node.children.length;
          node.children.push(newNode());
        } else {
          const sign = node.color === me ? 1 : -1;
          const logN = Math.log(node.n);
          let top = -Infinity;
          node.children.forEach((ch, i) => {
            const u = sign * (ch.w / ch.n) / scale + c * Math.sqrt(logN / ch.n);
            if (u > top) { top = u; j = i; }
          });
        }
        E.apply(mover, node.cands[j].body);
        node = node.children[j];
        path.push(node);
        depth++;
        mover = advance(g, seed * 131 + depth);
        if (mover === undefined) { value = margin(g, me); break; }
        if (expand) break;
      }
      if (value === undefined) {
        const pol = {};
        g.players.forEach((p, i) => { pol[p.color] = P.rule((seed * 1009 + sim) * 31 + i, epsilon); });
        finish(g, (p) => pol[p.color]);
        value = margin(g, me);
      }
      if (depth > maxDepth) maxDepth = depth;
      for (const nd of path) { nd.n++; nd.w += value; }
    } catch (e) {
      failed++;
    }
  }
  let best = 0;
  root.children.forEach((ch, i) => { if (ch.n > root.children[best].n) best = i; });
  const stats = root.cands.map((cd, i) => {
    const ch = root.children[i];
    return {label: cd.label, n: ch ? ch.n : 0, mean: ch && ch.n ? ch.w / ch.n : NaN};
  });
  return {body: root.cands[best].body, pick: best, stats, searched: true, failed, maxDepth};
}

/** "N[~GENS]" as {playouts, gens}. */
function budget(arg, playouts = 16) {
  const [n, gens] = String(arg || playouts).split('~').map(Number);
  if (!(n >= 0) || (gens !== undefined && !(gens >= 1))) throw new Error(`bad playouts "${arg}"`);
  return {playouts: n, gens};
}

module.exports = {budget, plan, determinize, hidePreludes, flat, uct, advance, playout, finish, margin, summary, orderedCandidates};
