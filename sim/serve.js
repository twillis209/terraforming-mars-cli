'use strict';
// Search service for tfmbot.py: one JSON request per line on stdin, one reply per line
// on stdout. Request: {id, save, color, player, seed}; `save` is the serialized game at
// an action menu, `color` the seat to move, `player` a name from sim/players.js.
// Reply: {id, body, stats, pick, searched, ms} or {id, error}.
const readline = require('readline');
const E = require('./engine');
const M = require('./moves');
const S = require('./search');
const P = require('./policies');

function handle(req) {
  const t0 = Date.now();
  const options = (req.save && req.save.gameOptions) || {};
  const on = Object.entries(options.expansions || {}).filter(([, v]) => v).map(([k]) => k);
  if (on.length) throw new Error(`only the base game is supported; this game has ${on.join(', ')}`);
  const game = E.load(req.save);
  const player = game.players.find((p) => p.color === req.color);
  if (player === undefined) throw new Error(`no ${req.color} seat in this save`);
  const input = player.getWaitingFor();
  if (input === undefined || !M.isActionMenu(input.toModel(player))) throw new Error('the save is not at this seat\'s action menu');
  const [kind, arg, arg2, arg3] = String(req.player).split(':');
  const seed = Number(req.seed || 1);
  const inner = P.rule(seed);
  let r;
  if (kind.startsWith('learned')) {
    // No search: one policy move, reported as a single candidate so the bot logs its label.
    const {own, cands, ownIsCandidate} = S.orderedCandidates(game, player, P.byName(kind, seed));
    r = {body: own, stats: ownIsCandidate ? [{label: cands[0].label, n: 0}] : [], searched: false};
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
