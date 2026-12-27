'use strict';
// What trading with a colony, or building on one, is worth in rough megacredits. Used to pick a
// colony wherever nothing searches, to leave out trades that yield nothing, and as policy inputs.
const {up} = require('./engine');
const {ColonyBenefit: B} = up('common/colonies/ColonyBenefit');

const WORTH = {megacredits: 1, steel: 2, titanium: 3, plants: 2, energy: 1, heat: 1};
const LAST = 6; // the end of a colony's track

/** Victory points per resource on a card, 0 when its points do not depend on resources. */
function vpPerResource(card) {
  const v = card && card.victoryPoints;
  return v && typeof v === 'object' && v.resourcesHere !== undefined ? (v.each ?? 1) / (v.per ?? 1) : 0;
}

/** Roughly how many generations are left, from the parameter steps still to take. */
function generationsLeft(game) {
  const left = (8 - game.getTemperature()) / 2 + (14 - game.getOxygenLevel()) + (9 - game.board.getOceanSpaces().length);
  return Math.max(0.5, Math.min(10, left / 3.5));
}

function benefit(game, player, meta, type, quantity, resource) {
  switch (type) {
  case B.GAIN_RESOURCES: return quantity * (WORTH[resource] ?? 1);
  case B.GAIN_PRODUCTION: return quantity * (WORTH[resource] ?? 1) * generationsLeft(game);
  case B.DRAW_CARDS: return quantity * 3.5;
  case B.DRAW_CARDS_AND_DISCARD_ONE: return 1.5;
  case B.PLACE_OCEAN_TILE: return game.board.getOceanSpaces().length < 9 ? 14 : 0;
  case B.ADD_RESOURCES_TO_CARD: {
    let best = 0;
    for (const c of player.tableau) {
      if (c.resourceType !== undefined && c.resourceType === meta.cardResource) best = Math.max(best, 1, 5 * vpPerResource(c));
    }
    return quantity * best;
  }
  default: return 0;
  }
}

const find = (game, name) => game.colonies.find((c) => c.name === name) || (game.discardedColonies || []).find((c) => c.name === name);

/** What one trade with `name` gives: {gain, mine, theirs}: its income, the bonus on my own colonies
 * there, and the bonus it hands the opponents on theirs. */
function trade(game, player, name) {
  const c = find(game, name);
  if (c === undefined || !c.isActive) return {gain: 0, mine: 0, theirs: 0};
  const {metadata: m} = c;
  const at = Math.min(c.trackPosition + player.colonies.tradeOffset, LAST);
  const resource = Array.isArray(m.trade.resource) ? m.trade.resource[at] : m.trade.resource;
  let mine = 0, theirs = 0;
  for (const id of c.colonies) {
    const owner = game.players.find((p) => p.id === id);
    const v = benefit(game, owner, m, m.colony.type, m.colony.quantity, m.colony.resource);
    if (owner === player) mine += v; else theirs += v;
  }
  return {gain: benefit(game, player, m, m.trade.type, m.trade.quantity[at], resource), mine, theirs};
}

function tradeValue(game, player, name) {
  const t = trade(game, player, name);
  return t.gain + t.mine - 0.7 * t.theirs;
}

/** The bonus for building on `name` now, plus what the colony there should bring in later. */
function buildValue(game, player, name) {
  const c = find(game, name);
  if (c === undefined) return 0;
  const {metadata: m} = c;
  const now = benefit(game, player, m, m.build.type, m.build.quantity[Math.min(c.colonies.length, 2)], m.build.resource);
  const later = benefit(game, player, m, m.colony.type, m.colony.quantity, m.colony.resource);
  return later ? now + 0.7 * generationsLeft(game) * later : now;
}

/** The index of the best colony in `names` for the prompt `title`. */
function choose(game, player, title, names) {
  const t = title.toLowerCase();
  const foe = game.players.find((p) => p !== player);
  const value = t.includes('decrease') ? (n) => tradeValue(game, foe, n) - tradeValue(game, player, n)
    : t.includes('trade') || t.includes('increase') ? (n) => tradeValue(game, player, n)
      : (n) => buildValue(game, player, n);
  let best = 0, top = -Infinity;
  names.forEach((n, i) => {
    const v = value(n);
    if (v > top) { top = v; best = i; }
  });
  return best;
}

/** Colonies `player` could trade with now for something: {name: {gain, mine, theirs}}. Empty without a free fleet. */
function trades(game, player) {
  const out = {};
  if (!player.colonies.canTrade()) return out;
  for (const c of game.colonies) {
    if (!c.isActive || c.visitors.length) continue;
    const t = trade(game, player, c.name);
    if (t.gain + t.mine > 0) out[c.name] = t;
  }
  return out;
}

module.exports = {vpPerResource, trade, trades, tradeValue, buildValue, choose, generationsLeft};
