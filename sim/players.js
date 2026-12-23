'use strict';
// Named players for the arena and the server bridge: "random", "rule", "flat:N[:fromGen]", "fairflat:N[:fromGen[:POLICY]]" (flat with hidden cards reshuffled per playout;
// POLICY names the playout policy: rule or learned[=FILE]), "learned[=FILE]",
// "uct:BUDGET[:c]".
// A player is {name, act(game, player) -> response body, stats}.
const M = require('./moves');
const P = require('./policies');
const S = require('./search');

function make(spec, seed, opts = {}) {
  const [kind, arg, arg2, arg3] = String(spec).split(':');
  if (kind === 'random' || kind === 'rule' || kind.startsWith('learned')) {
    const policy = P.byName(kind, seed);
    return {name: spec, stats: {}, act: (game, player) => M.respond(game, player, policy)};
  }
  if (kind === 'flat' || kind === 'fairflat') {
    const fair = kind === 'fairflat';
    const playouts = Number(arg || 16);
    const fromGen = Number(arg2 || 1);
    const inner = P.rule(seed);
    const stats = {searches: 0, changed: 0, playouts: 0};
    let n = 0;
    return {name: spec, stats, act(game, player) {
      const input = player.getWaitingFor();
      if (game.generation < fromGen || !M.isActionMenu(input.toModel(player))) return M.respond(game, player, inner);
      const r = S.flat(game, player, {playouts, seed: seed * 7919 + n++, inner, fair, policy: arg3, record: opts.record});
      if (r.searched) {
        stats.searches++;
        stats.playouts += r.stats.reduce((a, s) => a + s.n, 0);
        if (r.pick !== 0) stats.changed++;
      }
      return r.body;
    }};
  }
  if (kind === 'uct') {
    const budget = Number(arg || 128);
    const c = Number(arg2 || 1.4);
    const inner = P.rule(seed);
    const stats = {searches: 0, changed: 0, playouts: 0, failed: 0, depth: 0};
    let n = 0;
    return {name: spec, stats, act(game, player) {
      const input = player.getWaitingFor();
      if (!M.isActionMenu(input.toModel(player))) return M.respond(game, player, inner);
      const r = S.uct(game, player, {budget, c, seed: seed * 7919 + n++, inner});
      if (r.searched) {
        stats.searches++;
        stats.playouts += budget;
        stats.failed += r.failed;
        stats.depth += r.maxDepth;
        if (r.pick !== 0) stats.changed++;
      }
      return r.body;
    }};
  }
  throw new Error(`unknown player ${spec}`);
}

module.exports = {make};
