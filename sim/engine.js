'use strict';
// The upstream game engine, driven in-process. Nothing here touches a database:
// Database.instance is replaced by a no-op stub before any other upstream module loads.
// Design: docs/superpowers/specs/2026-12-17-inprocess-sim-design.md
const path = require('path');

if (Number(process.versions.node.split('.')[0]) < 22) {
  throw new Error(`sim needs Node 22+, got ${process.version} (set TFM_NODE)`);
}
const UPSTREAM = process.env.TFM_UPSTREAM || path.join(__dirname, '..', 'upstream');
const up = (p) => require(path.join(UPSTREAM, 'build', 'src', p));

// The engine logs to the console (e.g. on rejected input); keep our stdout clean.
const out = {log: console.log.bind(console), error: console.error.bind(console)};
if (!process.env.SIM_ENGINE_LOGS) console.log = console.warn = console.error = console.info = () => {};

const {Database} = up('server/database/Database');
Database.instance = new Proxy({}, {
  get: (_, name) => () => Promise.resolve(name === 'getGameIds' || name === 'getParticipants' ? [] : undefined),
});
up('server/globalInitialize').globalInitialize();
const {Game} = up('server/Game');
const {Player} = up('server/Player');
const {Phase} = up('common/Phase');
// The engine's gotoEndGame is async (it awaits a save). Search loops are synchronous, so each
// finished playout would leave a pending microtask holding its whole game. End the game in place.
Game.prototype.gotoEndGame = function() {
  this.phase = Phase.END;
};
const {SeededRandom} = up('common/utils/Random');

/** A live game from a serialized save (a JSON string, or an object that is consumed). */
function load(save) {
  return Game.deserialize(typeof save === 'string' ? JSON.parse(save) : save);
}

/** Players with a pending input, in seat order. */
function waiting(game) {
  return game.players.filter((p) => p.getWaitingFor() !== undefined);
}

/** Submit a response body as the route does. Throws when the engine rejects it. */
function apply(player, body) {
  if (body.requestId !== undefined || body.runId !== undefined) {
    body = {...body};
    delete body.requestId;
    delete body.runId;
  }
  for (const card of player.tableau) {
    card.clearWarnings();
    if (card.additionalProjectCosts !== undefined) card.additionalProjectCosts = undefined;
  }
  player.process(body);
}

function over(game) {
  return game.phase === 'end';
}

/** Every player's total victory points now, in seat order. */
function points(game) {
  return (totals && totals(game)) || game.players.map((p) => p.getVictoryPoints().total);
}

/** {color: total VP}. */
function scores(game) {
  const s = {};
  const vp = points(game);
  game.players.forEach((p, i) => { s[p.color] = vp[i]; });
  return s;
}

// The options tournament.py games are created with (tfm.py create defaults), minus undo.
const BASE_OPTIONS = {
  boardName: 'tharsis', draftVariant: false, initialDraftVariant: false, preludeDraftVariant: false,
  startingCorporations: 2, undoOption: false, showTimers: false, solarPhaseOption: false,
  fastModeOption: false, randomMA: 'No randomization',
  expansions: {corpera: false, promo: false, venus: false, colonies: false, prelude: false,
    prelude2: false, turmoil: false, community: false, ares: false, moon: false, pathfinders: false,
    ceo: false, starwars: false, underworld: false, deltaProject: false},
};

// The two supported setups: the base game, and Corporate Era, Prelude and Colonies all together. The
// second can also be played with a draft each generation.
const SETUPS = {
  base: {},
  full: {expansions: {...BASE_OPTIONS.expansions, corpera: true, prelude: true, colonies: true}},
};
SETUPS.draft = {...SETUPS.full, draftVariant: true};

/** 'base' or 'full' for a save's or game's options, or undefined for any other mix of expansions. */
function setupOf(gameOptions) {
  const on = Object.entries((gameOptions || {}).expansions || {}).filter(([, v]) => v).map(([k]) => k).sort().join(' ');
  return {'': 'base', 'colonies corpera prelude': 'full'}[on];
}

const totals = process.env.SIM_PLAIN_ENGINE ? undefined : require('./fast').install({up, setupOf});

/** A fresh two-player game (Tharsis, no draft, base cards unless `options` add more); same seed, same deal. */
function newGame(seed, options = {}) {
  const id = 'g' + String(seed).padStart(12, '0');
  const players = [
    new Player('seat0', 'red', false, 0, 'p' + String(seed).padStart(11, '0') + '0'),
    new Player('seat1', 'green', false, 0, 'p' + String(seed).padStart(11, '0') + '1'),
  ];
  return Game.newInstance(id, players, players[0].id, 's' + String(seed).padStart(12, '0'),
    {...BASE_OPTIONS, ...options}, new SeededRandom(seed / 4294967296));
}

module.exports = {load, waiting, apply, over, points, scores, newGame, SETUPS, setupOf, out, up, UPSTREAM};
