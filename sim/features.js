'use strict';
// Features of one action-menu candidate, for the learned playout policy. A candidate is a
// top-level option label plus, for card plays and standard projects, a card name and cost.
// Scores are linear in these features; only differences between candidates matter, so every
// feature is tied to the candidate's kind or card.
const {up} = require('./engine');
const {newCard} = up('server/createCard');
const Colonies = require('./colonies');

const SP = ['Power Plant', 'Asteroid', 'Aquifer', 'Greenery', 'City', 'Build Colony'];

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
  if (label.startsWith('Trade with')) return 'trade';
  if (label.startsWith('Pass')) return 'pass';
  if (label.startsWith('End Turn')) return 'end';
  return 'other';
}

const STATE = ['gen', 'late', 'mc', 'prod', 'left', 'hand', 'temp', 'oxy', 'ocean', 'heat', 'plants', 'steel', 'ti',
  'trlead', 'prodlead', 'second', 'alone', 'slots', 'rival', 'finish', 'foefinish', 'lead'];
// Read only in games with colonies.
const COLONY_STATE = ['colonies', 'foecolonies', 'fleets', 'besttrade'];
const cardCache = new Map();
/** Static facts about a project card, from its declared behaviour. Cards with custom code show as zeros. */
function cardInfo(name) {
  let info = cardCache.get(name);
  if (info !== undefined) return info;
  info = {type: 'none', vp: 0, prod: 0, mcprod: 0, global: 0, tile: 0, draw: 0, stock: 0, tags: 0, req: 0,
    temp: 0, oxy: 0, ocean: 0, building: 0, space: 0, action: 0, names: [],
    psteel: 0, pti: 0, pplants: 0, penergy: 0, pheat: 0, city: 0, greenery: 0, science: 0,
    colony: 0, fleet: 0, tradeoff: 0};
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
    info.steel = num((b.stock || {}).steel);
    info.ti = num((b.stock || {}).titanium);
    info.stock = sum(b.stock);
    info.tags = (c.tags || []).length;
    info.req = (c.requirements || []).length ? 1 : 0;
    const g = b.global || {}, p = b.production || {};
    info.temp = num(g.temperature);
    info.oxy = num(g.oxygen) + (b.greenery ? 1 : 0);
    info.ocean = b.ocean ? num(b.ocean.count) || 1 : 0;
    const k = b.colonies || {};
    info.colony = k.buildColony ? 1 : 0;
    info.fleet = num(k.addTradeFleet);
    info.tradeoff = num(k.tradeDiscount) + num(k.tradeOffset);
    info.names = (c.tags || []).map(String);
    info.city = b.city ? 1 : 0;
    info.greenery = b.greenery ? 1 : 0;
    info.science = info.names.filter((t) => t === 'science').length;
    info.building = info.names.includes('building') ? 1 : 0;
    info.space = info.names.includes('space') ? 1 : 0;
    info.action = info.type === 'active' && typeof c.action === 'function' ? 1 : 0;
    for (const [k, r] of [['psteel', 'steel'], ['pti', 'titanium'], ['pplants', 'plants'], ['penergy', 'energy'], ['pheat', 'heat']]) info[k] = num(p[r]);
  } catch (e) { /* unknown name: zeros */ }
  cardCache.set(name, info);
  return info;
}

const NEED = {Terraformer: 35, Mayor: 3, Gardener: 3, Builder: 8, Planner: 16};

/** Unclaimed milestones while any can be claimed: {name: [steps I need, steps the opponent needs]}. */
function milestoneRace(game, player, foe) {
  const race = {};
  if (game.allMilestonesClaimed()) return race;
  for (const m of game.milestones) {
    const need = NEED[m.name];
    if (need === undefined || game.milestoneClaimed(m)) continue;
    race[m.name] = [Math.max(0, need - m.getScore(player)), Math.max(0, need - m.getScore(foe))];
  }
  return race;
}

/** Funded awards: {name: my score minus the opponent's}. */
function awardRace(game, player, foe) {
  const race = {};
  for (const {award} of game.fundedAwards) race[award.name] = award.getScore(player) - award.getScore(foe);
  return race;
}

/** Whether `p` can take every remaining step this generation with what they hold. */
function canFinish(game, p) {
  if (game.hasPassedThisActionPhase(p)) return 0;
  const warm = Math.max(0, (8 - game.getTemperature()) / 2 - Math.floor(p.heat / 8));
  const green = Math.max(0, 14 - game.getOxygenLevel() - Math.floor(p.plants / 8));
  const wet = 9 - game.board.getOceanSpaces().length;
  return 14 * warm + 23 * green + 18 * wet <= p.megaCredits ? 1 : 0;
}

const corpOf = (p) => { for (const c of p.tableau) if (String(c.type) === 'corporation') return c.name; return 'none'; };

/** State numbers shared by every candidate of one decision. */
function stateOf(game, player) {
  const left = (8 - game.getTemperature()) / 2 + (14 - game.getOxygenLevel()) +
    (9 - game.board.getOceanSpaces().length);
  const others = game.players.filter((p) => p !== player);
  const cap = (x, n) => Math.min(x, n) / n;
  const foe = others[0];
  const race = foe ? milestoneRace(game, player, foe) : {};
  const rival = Math.min(...Object.values(race).map((v) => v[1]), 9);
  const tags = {};
  for (const c of player.tableau) {
    if (String(c.type) !== 'event') for (const t of c.tags) tags[t] = (tags[t] || 0) + 1;
  }
  return {
    ...(game.gameOptions.expansions.colonies ? colonyState(game, player, foe) : {}),
    // Third generation of inputs (2026-12-25): the race for milestones, awards and the game's end.
    race,
    awards: foe ? awardRace(game, player, foe) : {},
    corp: corpOf(player),
    foecorp: foe ? corpOf(foe) : 'none',
    slots: (3 - game.claimedMilestones.length) / 3,
    rival: 1 / (1 + rival), // 1 when the opponent can claim now
    finish: left > 0 ? canFinish(game, player) : 0,
    foefinish: foe && left > 0 ? canFinish(game, foe) : 0,
    // Who is ahead on points matters once somebody may end the game.
    lead: foe && left <= 6 ? Math.max(-2, Math.min(2, (player.getVictoryPoints().total - foe.getVictoryPoints().total) / 20)) : 0,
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

/** Trading and colonies: what each trade now would give, and who has built what. */
function colonyState(game, player, foe) {
  const trades = Colonies.trades(game, player);
  const mine = (p) => game.colonies.reduce((a, c) => a + c.colonies.filter((id) => id === p.id).length, 0);
  const net = Object.values(trades).map((t) => t.gain + t.mine - 0.7 * t.theirs);
  const sites = player.colonies.getPlayableColonies().map((c) => Colonies.buildValue(game, player, c.name));
  return {
    trades,
    colonies: Math.min(mine(player), 5) / 5,
    foecolonies: foe ? Math.min(mine(foe), 5) / 5 : 0,
    fleets: Math.max(0, player.colonies.getFleetSize() - player.colonies.usedTradeFleets) / 2,
    besttrade: Math.min(Math.max(0, ...net), 30) / 15,
    site: Math.min(Math.max(0, ...sites), 40) / 20,
  };
}

/** What a candidate adds towards each milestone and award, in their own units. */
function progress(kind, c) {
  const sp = (n) => (kind === 'sp:' + n ? 1 : 0);
  const v = (k) => (c ? c[k] : 0);
  const green = sp('Greenery') + (kind === 'plants' ? 1 : 0) + v('greenery');
  const city = sp('City') + v('city');
  return {
    Terraformer: sp('Asteroid') + sp('Aquifer') + green + (kind === 'heat' ? 1 : 0) + (c ? c.global - c.greenery : 0),
    Mayor: city, Gardener: green, Builder: v('building'),
    Landlord: green + city, Banker: v('mcprod'), Scientist: v('science'),
    Thermalist: kind === 'heat' ? -8 : v('pheat'), Miner: v('steel') + v('ti'),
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
  if (state.trades) {
    for (const s of COLONY_STATE) f[`k:${kind}*${s}`] = state[s];
    if (kind === 'sp:Build Colony') f['t:site'] = state.site;
    const t = kind === 'trade' && state.trades[card];
    if (t) {
      f[`t:${card}`] = 1;
      for (const [k, v] of [['gain', t.gain / 15], ['mine', t.mine / 10], ['theirs', t.theirs / 10]]) {
        if (!v) continue;
        f[`t:${k}`] = v;
        f[`t:${k}*left`] = v * state.left;
      }
    }
  }
  f[`k:${kind}*me:${state.corp}`] = 1;
  f[`k:${kind}*foe:${state.foecorp}`] = 1;
  const add = progress(kind, kind === 'play' && card ? cardInfo(card) : undefined);
  let reach = 0, near = 0, race = 0, take = 0, hold = 0, lose = 0;
  for (const m in state.race) {
    const [mine, theirs] = state.race[m];
    if (!(add[m] > 0) || mine === 0) continue;
    if (add[m] >= mine) reach = 1; // I could claim it next
    near = Math.max(near, 1 / mine);
    if (theirs <= mine) race = Math.max(race, 1 / (1 + theirs));
  }
  for (const a in state.awards) {
    const lead = state.awards[a], d = add[a] || 0;
    if (d > 0 && lead <= 0) take = Math.max(take, d > -lead ? 1 : d / -lead / 2);
    else if (d > 0) hold = Math.max(hold, 1 / (1 + lead));
    else if (d < 0 && lead >= 0 && lead < -d) lose = 1;
  }
  for (const [k, v] of [['reach', reach], ['near', near], ['race', race], ['take', take], ['hold', hold], ['lose', lose]]) {
    if (!v) continue;
    f[`r:${k}`] = v;
    f[`r:${k}*left`] = v * state.left;
  }
  // The step that ends the game, by who is ahead.
  if (state.left > 0 && state.left * 42 <= 1.01 && add.Terraformer > 0) {
    f['r:end'] = 1;
    f['r:end*lead'] = state.lead;
  }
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
      colony: c.colony * (state.site ?? 0), fleet: c.fleet, tradeoff: c.tradeoff,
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

module.exports = {milestoneRace, awardRace, canFinish, progress, kindOf, cardInfo, stateOf, featurize, score};
