'use strict';
// Named players for the arena and the server bridge: "random", "rule", "flat:N[:fromGen]", "fairflat:N[:fromGen[:POLICY]]" (flat with hidden cards reshuffled per playout;
// POLICY names the playout policy: rule or learned[=FILE]), "learned[=FILE]",
// "uct:BUDGET[:c]", "plan:N[~GENS][:Z[:POLICY]]" (POLICY's move unless fair playouts clearly beat it; with
// ~GENS the playouts stop that many generations on and an evaluator judges the position, sim/value.js).
// Any of them with "+buy[:N[~GENS]]" searches research buys and draft picks, "+buyall[:N[~GENS]]" also the opening (sim/buy.js).
// A player is {name, act(game, player) -> response body, stats}.
const M = require('./moves');
const P = require('./policies');
const S = require('./search');
const B = require('./buy');

/** `inner` with its card buying searched. */
function withBuying(inner, {buy, playouts, gens, policy}, spec, seed) {
  const stats = Object.assign(inner.stats, {buys: 0, buyPlayouts: 0, buyPlayoutsFailed: 0, buyErrors: 0});
  let n = 0;
  return {name: spec, stats, act(game, player) {
    const model = game.phase === 'research' || game.phase === 'drafting' ? player.getWaitingFor().toModel(player) : undefined;
    if (!B.handles(buy, model, game.phase)) return inner.act(game, player);
    try {
      const r = B.forGame(game, player, model, {seed: seed * 7919 + n++, playouts, gens, policy});
      stats.buys++;
      stats.buyPlayouts += r.playouts;
      stats.buyPlayoutsFailed += r.failed;
      return r.body;
    } catch (e) {
      stats.buyErrors++;
      return inner.act(game, player);
    }
  }};
}

function make(spec, seed, opts = {}) {
  const parsed = B.parse(spec);
  if (parsed.buy) return withBuying(make(parsed.base, seed, opts), parsed, spec, seed);
  const [kind, arg, arg2, arg3, foe] = String(spec).split(':');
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
  if (kind === 'plan') {
    // plan:N[:Z[:POLICY[:FOE]]] (FOE plays the opponent in the playouts): POLICY's move unless fair playouts beat it by Z standard errors.
    const policy = arg3 || 'learned';
    const inner = P.byName(policy, seed);
    const stats = {searches: 0, changed: 0, playouts: 0};
    let n = 0;
    return {name: spec, stats, act(game, player) {
      if (!M.isActionMenu(player.getWaitingFor().toModel(player))) return M.respond(game, player, inner);
      const r = S.plan(game, player, {...S.budget(arg), z: Number(arg2 || 1), seed: seed * 7919 + n++, policy, foe});
      if (r.searched) {
        stats.searches++;
        stats.playouts += r.stats.reduce((a, s) => a + s.n, 0);
        if (r.pick !== 0) stats.changed++;
      }
      return r.body;
    }};
  }
  if (kind === 'teach') {
    // teach:N[~GENS]:PERCENT[:POLICY[:FOE]]: plays POLICY, and has fair search grade PERCENT of its menus for --record.
    const policy = P.byName(arg3 || 'learned', seed);
    const rng = P.mulberry32((seed * 2654435761) >>> 0);
    let n = 0;
    return {name: spec, stats: {}, act(game, player) {
      if (opts.record && rng() * 100 < Number(arg2) && M.isActionMenu(player.getWaitingFor().toModel(player))) {
        S.flat(game, player, {...S.budget(arg), seed: seed * 7919 + n++, fair: true, policy: arg3 || 'learned', foe, record: opts.record});
      }
      return M.respond(game, player, policy);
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
