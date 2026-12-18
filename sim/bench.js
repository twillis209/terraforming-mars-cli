'use strict';
// Playout speed from a saved position: node sim/bench.js SAVE.json N [random|rule]
const fs = require('fs');
const E = require('./engine');
const M = require('./moves');
const P = require('./policies');

/** Play `game` to the end with one policy per colour. Returns steps, or throws. */
function finish(game, policyFor, maxSteps = 5000) {
  let steps = 0;
  while (!E.over(game)) {
    const players = E.waiting(game);
    if (!players.length) throw new Error(`nobody to move in phase ${game.phase}`);
    for (const p of players) {
      if (p.getWaitingFor() === undefined) continue;
      E.apply(p, M.respond(game, p, policyFor(p)));
      if (++steps > maxSteps) throw new Error('step limit');
    }
  }
  return steps;
}

if (require.main === module) {
  const [file, nArg, kind = 'random'] = process.argv.slice(2);
  const text = fs.readFileSync(file, 'utf8');
  const n = Number(nArg);
  let ok = 0, steps = 0, gens = 0, cloneNs = 0n;
  const fails = {};
  const t0 = process.hrtime.bigint();
  for (let k = 0; k < n; k++) {
    const c0 = process.hrtime.bigint();
    const game = E.load(text);
    cloneNs += process.hrtime.bigint() - c0;
    const pol = {};
    game.players.forEach((p, i) => { pol[p.color] = P[kind](1000 * k + i); });
    try {
      steps += finish(game, (p) => pol[p.color]);
      gens += game.generation;
      ok++;
    } catch (e) {
      const key = String(e.message).slice(0, 100);
      fails[key] = (fails[key] || 0) + 1;
    }
  }
  const sec = Number(process.hrtime.bigint() - t0) / 1e9;
  E.out.log(JSON.stringify({policy: kind, n, ok, perSec: +(n / sec).toFixed(1), cloneMs: +(Number(cloneNs) / 1e6 / n).toFixed(2),
    stepsPerGame: Math.round(steps / Math.max(ok, 1)), endGen: +(gens / Math.max(ok, 1)).toFixed(1), fails}));
  process.exit(0);
}

module.exports = {finish};
