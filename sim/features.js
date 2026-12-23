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

const cardCache = new Map();
/** Static facts about a project card, from its declared behaviour. Cards with custom code show as zeros. */
function cardInfo(name) {
  let info = cardCache.get(name);
  if (info !== undefined) return info;
  info = {type: 'none', vp: 0, prod: 0, mcprod: 0, global: 0, tile: 0, draw: 0, stock: 0, tags: 0, req: 0};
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
  } catch (e) { /* unknown name: zeros */ }
  cardCache.set(name, info);
  return info;
}

/** State numbers shared by every candidate of one decision. */
function stateOf(game, player) {
  const left = (8 - game.getTemperature()) / 2 + (14 - game.getOxygenLevel()) +
    (9 - game.board.getOceanSpaces().length);
  return {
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
  for (const s of ['gen', 'late', 'mc', 'prod', 'left', 'hand']) f[`k:${kind}*${s}`] = state[s];
  if (kind === 'play' && card) {
    const c = cardInfo(card);
    const price = (cost ?? 0) / 30;
    const x = {
      cost: price, [`type:${c.type}`]: 1, vp: c.vp, prod: c.prod / 3, mcprod: c.mcprod / 3,
      global: c.global, tile: c.tile, draw: c.draw, stock: c.stock / 5, tags: c.tags / 2, req: c.req,
      spare: (state.mc * 50 - (cost ?? 0)) / 50,
    };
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
