'use strict';
// A small network's estimate of the final margin at the start of a generation, so that playouts
// can stop early. Fitted by sim/fit_value.py to self-play games of one set of player weights.
//   node sim/value.js --games 1000 --seed 1 [--policy learned[=FILE]] > POSITIONS.jsonl
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const E = require('./engine');
const M = require('./moves');
const P = require('./policies');

const TAGS = ['building', 'space', 'science', 'power', 'earth', 'jovian', 'plant', 'microbe', 'animal', 'city'];
const SIDE = ['tr', 'mc', 'steel', 'ti', 'plants', 'energy', 'heat', 'hand', 'pmc', 'psteel', 'pti', 'pplants', 'penergy', 'pheat',
  'fleet', 'cols', 'cards', 'act', ...TAGS.map((t) => 't' + t)];
/** What each number of `inputs` is. A net lists the names it reads. */
const NAMES = [...SIDE.map((k) => 'me:' + k), ...SIDE.map((k) => 'foe:' + k), 'vp', 'left', 'gen', 'first'];

function side(game, p) {
  let act = 0;
  const tags = Object.fromEntries(TAGS.map((t) => [t, 0]));
  const cards = p.tableau.asArray();
  for (const c of cards) {
    if (typeof c.action === 'function') act++;
    if (String(c.type) !== 'event') for (const t of c.tags) if (tags[t] !== undefined) tags[t]++;
  }
  const make = p.production;
  return [p.terraformRating, p.megaCredits, p.steel, p.titanium, p.plants, p.energy, p.heat, p.cardsInHand.length,
    make.megacredits, make.steel, make.titanium, make.plants, make.energy, make.heat,
    p.colonies.getFleetSize(), game.colonies.reduce((a, c) => a + c.colonies.filter((id) => id === p.id).length, 0),
    cards.length, act, ...TAGS.map((t) => tags[t])];
}

/** The position as `player` sees it, in the order of NAMES: of the opponent's hand only its size is read. */
function inputs(game, player) {
  const foe = game.players.find((p) => p !== player);
  const vp = E.points(game), i = game.players.indexOf(player);
  const left = (8 - game.getTemperature()) / 2 + 14 - game.getOxygenLevel() + 9 - game.board.getOceanSpaces().length;
  return [...side(game, player), ...side(game, foe), vp[i] - vp[1 - i], left, game.generation, player.getWaitingFor() !== undefined ? 1 : 0];
}

/** `player`'s expected final margin by `net` at a generation's first action menu. */
function estimate(net, game, player) {
  const all = inputs(game, player);
  let x = net.at.map((k, j) => (all[k] - net.mean[j]) / net.sd[j]);
  net.layers.forEach(({w, b}, n) => {
    const y = b.slice();
    for (let i = 0; i < x.length; i++) for (let h = 0; h < y.length; h++) y[h] += x[i] * w[i][h];
    x = n < net.layers.length - 1 ? y.map(Math.tanh) : y;
  });
  return x[0] * net.scale;
}

/** A net from `file`, ready for `estimate`. */
function read(file) {
  const net = JSON.parse(fs.readFileSync(file, 'utf8'));
  net.at = net.names.map((n) => NAMES.indexOf(n));
  if (net.at.includes(-1)) throw new Error(`${file} reads an unknown input`);
  return net;
}

const hash = (file) => crypto.createHash('md5').update(fs.readFileSync(file)).digest('hex');
const NET = path.join(__dirname, 'value-expansions.json');
const cache = new Map();
/** The net fitted to `policy` ("learned[=FILE]") for `game`, or undefined, with a warning, when there is none.
 * Weights in X.json may have their own net beside them, in X.value.json. */
function forPolicy(policy, game) {
  const [kind, file] = String(policy).split('=');
  const full = E.setupOf(game.gameOptions) === 'full';
  const key = `${policy} ${full}`;
  if (!cache.has(key)) {
    let net, why;
    try {
      if (!full) why = 'only games with the expansions have one';
      else if (kind !== 'learned') why = `${kind} has none`;
      else {
        const own = file && P.weightsFile(file, game).replace(/\.json$/, '.value.json');
        const found = read(own && fs.existsSync(own) ? own : NET);
        if (found.fitted === hash(P.weightsFile(file, game))) net = found;
        else why = 'it was fitted to other player weights';
      }
    } catch (e) { why = e.message; }
    if (net === undefined) E.out.error(`no evaluator for ${policy}: ${why}; playing whole games`);
    cache.set(key, net);
  }
  return cache.get(key);
}

/** Both players' inputs at each generation's first menu of one self-play game, with the final margins. */
function positions(seed, policy) {
  const game = E.newGame(seed, E.SETUPS.full);
  const pol = {}, rows = [];
  game.players.forEach((p, i) => { pol[p.color] = P.byName(policy, seed * 2 + i); });
  let gen = 1, steps = 0;
  while (!E.over(game)) {
    for (const p of E.waiting(game)) {
      const w = p.getWaitingFor();
      if (w === undefined) continue;
      if (game.generation > gen && M.isActionMenu(w.toModel(p))) {
        gen = game.generation;
        game.players.forEach((q, i) => rows.push({game: seed, seat: i, x: inputs(game, q)}));
      }
      E.apply(p, M.respond(game, p, pol[p.color]));
      if (++steps > 5000) throw new Error('step limit');
    }
  }
  const vp = E.points(game);
  return rows.map((r) => ({...r, y: vp[r.seat] - vp[1 - r.seat]}));
}

module.exports = {NAMES, inputs, estimate, read, forPolicy, positions, hash};

if (require.main === module) {
  const args = {};
  const argv = process.argv.slice(2);
  for (let i = 0; i < argv.length; i += 2) args[argv[i].replace(/^--/, '')] = argv[i + 1];
  const policy = args.policy || 'learned';
  const file = P.weightsFile(policy.split('=')[1], E.newGame(1, E.SETUPS.full));
  E.out.log(JSON.stringify({names: NAMES, fitted: hash(file)}));
  for (let k = 0; k < Number(args.games || 1000); k++) {
    try {
      for (const r of positions(Number(args.seed || 1) + k, policy)) E.out.log(JSON.stringify(r));
    } catch (e) { E.out.error(`game ${k}: ${e.message}`); }
  }
}
