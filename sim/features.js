'use strict';
// Features of one action-menu candidate, for the learned playout policy. A candidate is a
// top-level option label plus, for card plays and standard projects, a card name and cost.
// Scores are linear in these features; only differences between candidates matter, so every
// feature is tied to the candidate's kind or card.
const {up} = require('./engine');
const {newCard} = up('server/createCard');

const SP = ['Power Plant', 'Asteroid', 'Aquifer', 'Greenery', 'City'];

/** The candidate's kind, from its top-level label and card name. */
function kindOf(label, card) {
  if (label.startsWith('Standard projects')) {
    const name = SP.find((s) => (card || label).includes(s));
    return name ? 'sp:' + name : 'sp:other';
  }
  if (label.startsWith('Play project card')) return 'play';
  if (label.startsWith('Convert') && label.includes('plants')) return 'plants';
  if (label.startsWith('Convert') && label.includes('heat')) return 'heat';
  if (label.startsWith('Perform an action')) return 'action';
  if (label.startsWith('Claim a milestone')) return 'milestone';
  if (label.startsWith('Fund an award')) return 'award';
  if (label.startsWith('Pass')) return 'pass';
  if (label.startsWith('End Turn')) return 'end';
  return 'other';
}

const STATE = ['gen', 'late', 'mc', 'prod', 'left', 'hand', 'temp', 'oxy', 'ocean', 'heat', 'plants', 'steel', 'ti',
  'trlead', 'prodlead', 'second', 'alone'];
const cardCache = new Map();
/** Static facts about a project card, from its declared behaviour. Cards with custom code show as zeros. */
function cardInfo(name) {
  let info = cardCache.get(name);
  if (info !== undefined) return info;
  info = {type: 'none', vp: 0, prod: 0, mcprod: 0, global: 0, tile: 0, draw: 0, stock: 0, tags: 0, req: 0,
    temp: 0, oxy: 0, ocean: 0, building: 0, space: 0, action: 0, names: [],
    psteel: 0, pti: 0, pplants: 0, penergy: 0, pheat: 0};
  try {
    const c = newCard(name);
    const b = c.behavior || {};
    const num = (x) => (typeof x === 'number' ? x : x ? 1 : 0);
    const sum = (o) => Object.values(o || {}).reduce((a, v) => a + num(v), 0);
    info.type = String(c.type);
    info.vp = typeof c.victoryPoints === 'number' ? c.victoryPoints : c.victoryPoints ? 1 : 0;
    info.prod = sum(b.production);
    info.mcprod = num((b.production || {}).megacredits);
    info.global = sum(b.global) + num(b.tr) + (b.ocean ? 1 : 0) + (b.greenery ? 1 : 0);
    info.tile = (b.city ? 1 : 0) + (b.greenery ? 1 : 0) + (b.ocean ? 1 : 0) + (b.tile ? 1 : 0);
    info.draw = num(b.drawCard);
    info.stock = sum(b.stock);
    info.tags = (c.tags || []).length;
    info.req = (c.requirements || []).length ? 1 : 0;
    const g = b.global || {}, p = b.production || {};
    info.temp = num(g.temperature);
    info.oxy = num(g.oxygen) + (b.greenery ? 1 : 0);
    info.ocean = b.ocean ? num(b.ocean.count) || 1 : 0;
    info.names = (c.tags || []).map(String);
    info.building = info.names.includes('building') ? 1 : 0;
    info.space = info.names.includes('space') ? 1 : 0;
    info.action = info.type === 'active' && typeof c.action === 'function' ? 1 : 0;
    for (const [k, r] of [['psteel', 'steel'], ['pti', 'titanium'], ['pplants', 'plants'], ['penergy', 'energy'], ['pheat', 'heat']]) info[k] = num(p[r]);
  } catch (e) { /* unknown name: zeros */ }
  cardCache.set(name, info);
  return info;
}

/** State numbers shared by every candidate of one decision. */
function stateOf(game, player) {
  const left = (8 - game.getTemperature()) / 2 + (14 - game.getOxygenLevel()) +
    (9 - game.board.getOceanSpaces().length);
  const others = game.players.filter((p) => p !== player);
  const cap = (x, n) => Math.min(x, n) / n;
  const tags = {};
  for (const c of player.tableau) {
    if (String(c.type) !== 'event') for (const t of c.tags) tags[t] = (tags[t] || 0) + 1;
  }
  return {
    // Second generation of inputs (2026-12-22); weights fitted before then do not read them.
    temp: Math.max(0, (8 - game.getTemperature()) / 38),
    oxy: Math.max(0, (14 - game.getOxygenLevel()) / 14),
    ocean: Math.max(0, (9 - game.board.getOceanSpaces().length) / 9),
    heat: cap(player.heat, 24),
    plants: cap(player.plants, 24),
    steel: cap(player.steel, 10),
    ti: cap(player.titanium, 10),
    trlead: (player.terraformRating - Math.max(...others.map((p) => p.terraformRating))) / 20,
    prodlead: (player.production.megacredits - Math.max(...others.map((p) => p.production.megacredits))) / 20,
    second: player.actionsTakenThisRound > 0 ? 1 : 0,
    alone: others.every((p) => game.hasPassedThisActionPhase(p)) ? 1 : 0,
    tags,
    gen: game.generation / 14,
    late: game.generation >= 9 ? 1 : 0,
    mc: Math.min(player.megaCredits, 100) / 50,
    prod: player.production.megacredits / 20,
    left: left / 42,
    hand: Math.min(player.cardsInHand.length, 15) / 10,
  };
}

/**
 * Sparse features {name: value} for one candidate. `cost` is the card's calculated cost when
 * known. `count` is the number of candidates in the decision.
 */
function featurize(state, label, card, cost) {
  const kind = kindOf(label, card);
  const f = {};
  f[`k:${kind}`] = 1;
  for (const s of STATE) f[`k:${kind}*${s}`] = state[s];
  if (kind === 'action' && card) {
    f[`a:${card}`] = 1;
    f[`a:${card}*left`] = state.left;
  }
  if (kind === 'play' && card) {
    f[`p:${card}`] = 1;
    const c = cardInfo(card);
    const price = (cost ?? 0) / 30;
    const x = {
      cost: price, [`type:${c.type}`]: 1, vp: c.vp, prod: c.prod / 3, mcprod: c.mcprod / 3,
      global: c.global, tile: c.tile, draw: c.draw, stock: c.stock / 5, tags: c.tags / 2, req: c.req,
      spare: (state.mc * 50 - (cost ?? 0)) / 50,
    };
    // What the card's global steps, metals and tags are worth here, rather than in general.
    const here = {
      temp: Math.min(c.temp, 1) * (state.temp > 0 ? 1 : 0), oxy: Math.min(c.oxy, 1) * (state.oxy > 0 ? 1 : 0),
      ocean: c.ocean * (state.ocean > 0 ? 1 : 0), dead: (c.temp && !state.temp ? 1 : 0) + (c.oxy && !state.oxy ? 1 : 0) + (c.ocean && !state.ocean ? 1 : 0),
      steel: c.building * state.steel, ti: c.space * state.ti, action: c.action,
      same: c.names.reduce((a, t) => a + Math.min(state.tags[t] || 0, 6), 0) / 6,
      psteel: c.psteel, pti: c.pti, pplants: c.pplants, penergy: c.penergy, pheat: c.pheat,
    };
    Object.assign(x, here);
    for (const [k, v] of Object.entries(x)) {
      if (!v) continue;
      f[`c:${k}`] = v;
      f[`c:${k}*gen`] = v * state.gen;
      f[`c:${k}*left`] = v * state.left;
    }
  }
  return f;
}

/** The dot product of a feature object with a weight object. */
function score(weights, f) {
  let s = 0;
  for (const k in f) { const w = weights[k]; if (w !== undefined) s += w * f[k]; }
  return s;
}

module.exports = {kindOf, cardInfo, stateOf, featurize, score};
