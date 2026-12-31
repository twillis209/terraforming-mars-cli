'use strict';
// Search service for tfmbot.py: one JSON request per line on stdin, one reply per line
// on stdout. Request: {id, save, color, player, seed}; `save` is the serialized game at
// an action menu, `color` the seat to move, `player` a name from sim/players.js. With a
// "+buy" or "+buyall" player the save may instead be at that seat's buy prompt or draft pick; then `offer`
// lists the card names really on offer, to check that the reloaded save deals the same.
// A follow-up prompt inside a move (where to put a tile, whom to hit) is in no save: send
// `prompt` (the real waitingFor) and `replay`, the seat's own answers since the save.
// Reply: {id, body, stats, pick, searched, ms} or {id, error}.
const readline = require('readline');
const E = require('./engine');
const M = require('./moves');
const S = require('./search');
const P = require('./policies');
const B = require('./buy');

/** The buy at `model`. The save predates the deal, so the opponent's offer is still in its pile. */
function buy(req, model, spec, t0) {
  const dealt = (model.type === 'card' ? [model] : model.options).flatMap(B.names).sort().join('|');
  if (dealt !== (req.offer || []).slice().sort().join('|')) throw new Error('the save does not deal the real offer');
  const r = B.choose({text: JSON.stringify(req.save), color: req.color, model, phase: req.save.phase,
    seed: Number(req.seed || 1), playouts: spec.playouts, gens: spec.gens, policy: spec.policy});
  return {body: r.body, stats: r.stats.map((s) => ({label: s.label, mean: +s.mean.toFixed(2), se: null, n: s.n, bought: s.bought})),
    searched: true, playouts: r.playouts, failed: r.failed, ms: Date.now() - t0};
}

/** What identifies a prompt: its type, title and choices. */
function signature(m) {
  return JSON.stringify([m.type, M.titleOf(m), m.spaces || null, (m.cards || []).map((c) => c.name).sort(),
    (m.coloniesModel || []).map((c) => c.name).sort(), m.players || null, m.min ?? null, m.max ?? null, (m.options || []).map((o) => [o.type, M.titleOf(o)])]);
}

/** Answer a follow-up prompt with the policy, after replaying the seat's answers. */
function followUp(req, game, player, t0) {
  for (const body of req.replay || []) E.apply(player, body);
  const input = player.getWaitingFor();
  if (input === undefined || signature(input.toModel(player)) !== signature(req.prompt)) throw new Error('replay does not reach the real prompt');
  const [kind, , , planPolicy] = B.parse(req.player).base.split(':');
  const policy = P.byName(kind.startsWith('learned') ? kind : (kind === 'plan' && planPolicy) || 'learned', Number(req.seed || 1));
  return {body: M.respond(game, player, policy), stats: [], searched: false, ms: Date.now() - t0};
}

function handle(req) {
  const t0 = Date.now();
  const options = (req.save && req.save.gameOptions) || {};
  if (E.setupOf(options) === undefined) {
    const on = Object.entries(options.expansions).filter(([, v]) => v).map(([k]) => k);
    throw new Error(`only the base game, or corpera, prelude and colonies all together, are supported; this game has ${on.join(', ')}`);
  }
  const game = E.load(JSON.stringify(req.save)); // loading consumes an object
  const player = game.players.find((p) => p.color === req.color);
  if (player === undefined) throw new Error(`no ${req.color} seat in this save`);
  if (req.prompt) return followUp(req, game, player, t0);
  const input = player.getWaitingFor();
  const spec = B.parse(req.player);
  const model = input && input.toModel(player);
  if (B.handles(spec.buy, model, game.phase)) return buy(req, model, spec, t0);
  if (input === undefined || !M.isActionMenu(input.toModel(player))) throw new Error('the save is not at this seat\'s action menu');
  const [kind, arg, arg2, arg3] = spec.base.split(':');
  const seed = Number(req.seed || 1);
  const inner = P.rule(seed);
  let r;
  if (kind.startsWith('learned')) {
    // No search: one policy move, reported as a single candidate so the bot logs its label.
    const {own, cands, ownIsCandidate} = S.orderedCandidates(game, player, P.byName(kind, seed));
    r = {body: own, stats: ownIsCandidate ? [{label: cands[0].label, n: 0}] : [], searched: false};
  } else if (kind === 'plan') {
    r = S.plan(game, player, {...S.budget(arg), z: Number(arg2 || 1), seed, policy: arg3});
  } else if (kind === 'flat' || kind === 'fairflat') {
    const playouts = game.generation < Number(arg2 || 1) ? 0 : Number(arg || 16);
    r = S.flat(game, player, {playouts, seed, inner, fair: kind === 'fairflat', policy: arg3});
  }
  else if (kind === 'uct') r = S.uct(game, player, {budget: Number(arg || 128), c: Number(arg2 || 1.4), seed, inner});
  else throw new Error(`unknown search player ${req.player}`);
  const stats = (r.stats || []).map((s) => ({label: s.label, mean: Number.isFinite(s.mean) ? +s.mean.toFixed(2) : null,
    se: Number.isFinite(s.se) ? +s.se.toFixed(2) : null, n: s.n}));
  return {body: r.body, stats, pick: r.pick ?? 0, searched: r.searched, ms: Date.now() - t0};
}

readline.createInterface({input: process.stdin}).on('line', (line) => {
  let req = {};
  let reply;
  try {
    req = JSON.parse(line);
    reply = {id: req.id, ...handle(req)};
  } catch (e) {
    reply = {id: req.id, error: String(e.message).slice(0, 300)};
  }
  process.stdout.write(JSON.stringify(reply) + '\n');
}).on('close', () => process.exit(0));
