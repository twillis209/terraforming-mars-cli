'use strict';
// Card buying by fair playouts: the research offer each generation, and the corporation,
// preludes and opening hand. Sets of cards are played out on copies with everything the player cannot see
// reshuffled; a least-squares fit gives each card's value in final margin. Draft picks are valued the
// same way, for both players.
// Design: docs/superpowers/specs/2026-12-22-buy-search-design.md
const E = require('./engine');
const M = require('./moves');
const P = require('./policies');
const S = require('./search');
const V = require('./value');
const {newCard} = E.up('server/createCard');

const names = (node) => (node.cards || []).map((c) => c.name);

/** The groups of an opening prompt as {corps, preludes, cards, order}, or undefined if it asks for anything else. */
function openingGroups(model) {
  const order = model.options.map((o) => {
    const t = M.titleOf(o).toLowerCase();
    return t.includes('corporation') ? 'corps' : t.includes('prelude') ? 'preludes' : t.includes('to buy') ? 'cards' : undefined;
  });
  if (order.includes(undefined) || !order.includes('corps') || !order.includes('cards')) return undefined;
  const g = {preludes: [], order};
  order.forEach((k, i) => { g[k] = names(model.options[i]); });
  return g;
}

/** 'research', 'opening' or 'draft' when `model` is a prompt this module answers, else undefined. */
function kindOf(model, phase) {
  if (model && phase === 'drafting') {
    return model.type === 'card' && !model.optional && M.titleOf(model).startsWith('Select a card to keep') ? 'draft' : undefined;
  }
  if (!model || phase !== 'research') return undefined;
  if (model.type === 'initialCards') return openingGroups(model) ? 'opening' : undefined;
  return model.type === 'card' && M.titleOf(model).includes('to buy') ? 'research' : undefined;
}

function shuffle(a, next) {
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(next() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

/**
 * A copy of a two-player game at `color`'s buy prompt that depends only on `seed` and on what
 * `color` can see. `offer` is my research offer (undefined at the opening). `hidden` lists
 * opponent offer cards that are in neither the save's pile nor a hand.
 *
 * Loading a save in the research phase makes the engine deal again, four cards a player in
 * seat order from the front of the pile, so the pile is built to deal my own offer back. After a
 * draft the offers are in the save instead; the copy deals mine in the same way, without the draft.
 */
function fairCopy(text, color, {offer, hidden = []}, seed) {
  const save = JSON.parse(text);
  const next = P.mulberry32((Math.imul(seed | 0, 0x9E3779B1) + 97) >>> 0);
  const me = save.players.find((p) => p.color === color);
  const opp = save.players.find((p) => p.color !== color);
  const deck = save.projectDeck;
  save.gameOptions.draftVariant = false;
  if (offer) {
    const mine = new Set(offer);
    const pool = shuffle(deck.drawPile.concat(opp.cardsInHand, opp.draftedCards || [], hidden).filter((c) => !mine.has(c)).sort(), next);
    opp.cardsInHand = pool.splice(0, opp.cardsInHand.length);
    // A nearly empty pile takes in the discards, as the engine's would.
    if (pool.length < 4) pool.push(...shuffle(deck.discardPile.splice(0).sort(), next));
    const theirs = pool.splice(0, 4);
    deck.drawPile = (save.players[0] === me ? offer.concat(theirs) : theirs.concat(offer)).concat(pool);
  } else {
    // The opponent may already have picked. Undo that: deal them a random hand and corporations.
    const mine = new Set(me.dealtProjectCards);
    const myCorps = new Set(me.dealtCorporationCards);
    const all = new Set(deck.drawPile.concat(deck.discardPile, opp.dealtProjectCards, opp.cardsInHand));
    const pool = shuffle([...all].filter((c) => !mine.has(c)).sort(), next);
    opp.cardsInHand = [];
    opp.dealtProjectCards = pool.splice(0, opp.dealtProjectCards.length);
    deck.drawPile = pool;
    deck.discardPile = [];
    const corps = save.corporationDeck;
    const allCorps = new Set(corps.drawPile.concat(corps.discardPile, opp.dealtCorporationCards));
    const corpPool = shuffle([...allCorps].filter((c) => !myCorps.has(c)).sort(), next);
    opp.dealtCorporationCards = corpPool.splice(0, opp.dealtCorporationCards.length);
    corps.drawPile = corpPool;
    corps.discardPile = [];
    delete opp.pickedCorporationCard;
  }
  save.rng = {kind: 'sfc32', state: [0, 1, 2, 3].map(() => Math.floor(next() * 4294967296))};
  const preludes = save.preludeDeck;
  if (!offer && (opp.dealtPreludeCards || []).length) {
    const known = new Set(me.dealtPreludeCards);
    const all = new Set(preludes.drawPile.concat(preludes.discardPile, opp.dealtPreludeCards, opp.preludeCardsInHand || []));
    preludes.drawPile = shuffle([...all].filter((c) => !known.has(c)).sort(), next);
    preludes.discardPile = [];
    opp.dealtPreludeCards = preludes.drawPile.splice(0, opp.dealtPreludeCards.length);
    opp.preludeCardsInHand = [];
  } else {
    S.hidePreludes(save, [opp], next);
  }
  return E.load(save);
}

/** My final margin after `body` at the buy prompt of a fair copy. An opponent who has already
 * bought (`oppDone`) is offered cards again by the copy and buys none. With `gens` the game stops
 * that many generations on and the evaluator judges it, where `policy` has one. */
function rollout(text, color, view, body, seed, policy, gens) {
  const game = fairCopy(text, color, view, seed);
  const net = gens && V.forPolicy(policy, game);
  const until = net ? game.generation + gens : undefined;
  const pol = {};
  game.players.forEach((p, i) => { pol[p.color] = P.byName(policy, seed * 31 + i); });
  if (view.oppDone && view.offer) E.apply(game.players.find((p) => p.color !== color), {type: 'card', cards: []});
  E.apply(game.players.find((p) => p.color === color), body);
  S.finish(game, (p) => pol[p.color], until);
  return E.over(game) ? S.margin(game, color) : V.estimate(net, game, game.players.find((p) => p.color === color));
}

/**
 * A draft position for `color` as a game at both players' buying, after dealing out the cards on
 * offer: `share[i]` is 0 if card i goes to me, 1 if to the opponent, 2 if to nobody. It depends only
 * on `seed`, `share` and what `color` can see. That includes the hand I passed on last round; what the
 * opponent drafted, or is choosing from in the first round, is reshuffled.
 */
function draftCopy(text, color, offer, share, seed) {
  const save = JSON.parse(text);
  const next = P.mulberry32((Math.imul(seed | 0, 0x9E3779B1) + 97) >>> 0);
  const me = save.players.find((p) => p.color === color);
  const opp = save.players.find((p) => p.color !== color);
  const deck = save.projectDeck;
  const kept = me.draftedCards || [];
  let passed = [];
  if (save.draftRound > 1) {
    // Whether the opponent has already picked from it is not mine to see: put the pick back.
    passed = opp.draftHand.concat(opp.needsToDraft ? [] : opp.draftedCards.splice(-1)).sort();
    opp.draftHand = [];
  }
  const known = new Set([...offer, ...kept, ...passed]);
  const pool = shuffle(deck.drawPile.concat(opp.cardsInHand, opp.draftHand, opp.draftedCards).filter((c) => !known.has(c)).sort(), next);
  opp.cardsInHand = pool.splice(0, opp.cardsInHand.length);
  const to = (k) => offer.filter((_, i) => share[i] === k);
  // The engine asks nothing of a player with no cards, so each gets a stray one.
  me.draftedCards = to(0).concat(kept, pool.splice(0, 1));
  opp.draftedCards = to(1).concat(passed, pool.splice(0, 1));
  deck.discardPile.push(...to(2));
  deck.drawPile = pool;
  for (const p of [me, opp]) {
    p.draftHand = [];
    delete p.needsToDraft;
  }
  save.phase = 'research';
  save.rng = {kind: 'sfc32', state: [0, 1, 2, 3].map(() => Math.floor(next() * 4294967296))};
  S.hidePreludes(save, [opp], next);
  const game = E.load(save); // still a draft game here, so that it offers draftedCards
  game.gameOptions.draftVariant = false;
  return {game, kept, passed, next};
}

/**
 * The pick at a draft prompt. In each reshuffled world every card on offer goes once to me, once to
 * the opponent and once to nobody, and whoever gets it buys it; the fit gives its worth to each of us.
 * Two players pick in turn from one hand, so the card to take is the one with the most worth in all.
 */
function draft(text, color, offer, picks, {seed, playouts, policy, gens}, count) {
  const rows = [], y = [];
  const n = offer.length;
  const has = (list) => (c) => (list.includes(c) ? 1 : 0);
  for (let k = 0; k * 3 < playouts; k++) {
    const world = seed * 1009 + k;
    const base = P.mulberry32((world * 31 + 7) >>> 0);
    const first = offer.map(() => Math.floor(base() * 3));
    for (let turn = 0; turn < 3; turn++) {
      const share = first.map((s) => (s + turn) % 3);
      try {
        count.playouts++;
        const {game, kept, passed, next} = draftCopy(text, color, offer, share, world);
        const net = gens && V.forPolicy(policy, game);
        const until = net ? game.generation + gens : undefined;
        const pol = {};
        const got = [[], []];
        game.players.forEach((p, i) => { pol[p.color] = P.byName(policy, world * 31 + i); });
        game.players.slice().forEach((p) => {
          const who = p.color === color ? 0 : 1;
          const max = p.getWaitingFor().toModel(p).max;
          const extra = (who ? passed : kept).filter(() => next() < (who ? 0.35 : 0.5));
          got[who] = shuffle(offer.filter((_, i) => share[i] === who), next).concat(extra).slice(0, max);
          E.apply(p, {type: 'card', cards: got[who]});
        });
        S.finish(game, (p) => pol[p.color], until);
        y.push(E.over(game) ? S.margin(game, color) : V.estimate(net, game, game.players.find((p) => p.color === color)));
        rows.push([1, ...offer.map(has(got[0])), ...offer.map(has(got[1])), ...kept.map(has(got[0]))]);
      } catch (e) {
        count.failed++;
        count.error = String(e.message).slice(0, 120);
      }
    }
  }
  if (rows.length < 4 * n) throw new Error('too few finished playouts');
  const w = fit(rows, y, 1);
  const worth = offer.map((_, i) => Math.max(w[1 + i], 0) + Math.max(-w[1 + n + i], 0));
  const take = offer.map((_, i) => i).sort((a, b) => worth[b] - worth[a] || w[1 + b] - w[1 + a]).slice(0, picks);
  return {body: {type: 'card', cards: take.map((i) => offer[i])},
    stats: offer.map((c, i) => ({label: c, mean: worth[i], n: rows.length, bought: take.includes(i), mine: w[1 + i], theirs: -w[1 + n + i]}))};
}

/** Ridge least squares by Gauss-Jordan; column 0 is the unpenalised intercept. */
function fit(rows, y, ridge) {
  const k = rows[0].length;
  const A = Array.from({length: k}, (_, i) => Array.from({length: k + 1}, (__, j) => (i === j && i ? ridge : 0)));
  rows.forEach((x, r) => {
    for (let i = 0; i < k; i++) {
      for (let j = 0; j < k; j++) A[i][j] += x[i] * x[j];
      A[i][k] += x[i] * y[r];
    }
  });
  for (let c = 0; c < k; c++) {
    let p = c;
    for (let r = c + 1; r < k; r++) if (Math.abs(A[r][c]) > Math.abs(A[p][c])) p = r;
    [A[c], A[p]] = [A[p], A[c]];
    if (!A[c][c]) continue;
    for (let r = 0; r < k; r++) {
      if (r === c) continue;
      const f = A[r][c] / A[c][c];
      for (let j = c; j <= k; j++) A[r][j] -= f * A[c][j];
    }
  }
  return A.map((row, i) => (row[i] ? row[k] / row[i] : 0));
}

function research(run, cards, max, playouts) {
  const sets = [];
  for (let b = 0; b < (1 << cards.length); b++) {
    const row = cards.map((_, i) => (b >> i) & 1);
    if (row.reduce((a, x) => a + x, 0) <= max) sets.push(row);
  }
  const body = (row) => ({type: 'card', cards: cards.filter((_, i) => row[i])});
  if (sets.length < 2) return {body: body(sets[0]), stats: []};
  const rows = [], y = [];
  for (let k = 0; k * sets.length < playouts; k++) {
    for (const row of sets) {
      const m = run(body(row), k);
      if (m !== undefined) { rows.push([1, ...row]); y.push(m); }
    }
  }
  if (rows.length < 2 * cards.length) throw new Error('too few finished playouts');
  const w = fit(rows, y, 1).slice(1);
  const buy = cards.map((_, i) => i).filter((i) => w[i] > 0).sort((a, b) => w[b] - w[a]).slice(0, max);
  return {body: body(cards.map((_, i) => (buy.includes(i) ? 1 : 0))),
    stats: cards.map((c, i) => ({label: c, mean: w[i], n: rows.length, bought: buy.includes(i)}))};
}

function opening(run, model, seed, playouts) {
  const {corps, preludes, cards, order} = openingGroups(model);
  const next = P.mulberry32((seed * 77 + 5) >>> 0);
  const caps = corps.map((c) => {
    const card = newCard(c);
    return Math.min(cards.length, Math.floor(card.startingMegaCredits / (card.cardCost ?? 3)));
  });
  const keep = preludes.length ? 2 : 0;
  const body = (ci, set, pair) => ({type: 'initialCards',
    responses: order.map((k) => ({type: 'card', cards: k === 'corps' ? [corps[ci]] : k === 'preludes' ? pair : set}))});
  const row = (ci, set, pair) => [1, ...corps.slice(1).map((_, i) => (ci === i + 1 ? 1 : 0)),
    ...cards.map((c) => (set.includes(c) ? 1 : 0)), set.length * set.length / 10,
    ...preludes.map((c) => (pair.includes(c) ? 1 : 0))];
  const rows = [], y = [];
  for (let k = 0; k < playouts; k++) {
    const ci = k % corps.length;
    const set = shuffle(cards.slice(), next).slice(0, Math.floor(next() * (caps[ci] + 1)));
    const pair = shuffle(preludes.slice(), next).slice(0, keep);
    const m = run(body(ci, set, pair), Math.floor(k / corps.length));
    if (m !== undefined) { rows.push(row(ci, set, pair)); y.push(m); }
  }
  if (rows.length < 2 * (cards.length + 2 + preludes.length)) throw new Error('too few finished playouts');
  const w = fit(rows, y, 2);
  const value = cards.map((c, i) => [w[corps.length + i], c]).sort((a, b) => b[0] - a[0]);
  const worth = preludes.map((c, i) => [w[corps.length + cards.length + 1 + i], c]).sort((a, b) => b[0] - a[0]);
  const pair = worth.slice(0, keep).map((t) => t[1]);
  let best;
  corps.forEach((_, ci) => {
    for (let n = 0; n <= caps[ci]; n++) {
      const set = value.slice(0, n).map((t) => t[1]);
      const v = row(ci, set, pair).reduce((a, x, i) => a + x * w[i], 0);
      if (best === undefined || v > best.v) best = {v, ci, set};
    }
  });
  return {body: body(best.ci, best.set, pair),
    stats: corps.map((c, i) => ({label: c, mean: i ? w[i] : 0, n: rows.length, bought: i === best.ci}))
      .concat(worth.map(([v, c]) => ({label: c, mean: v, n: rows.length, bought: pair.includes(c)})))
      .concat(value.map(([v, c]) => ({label: c, mean: v, n: rows.length, bought: best.set.includes(c)})))};
}

/**
 * The buy at `model`, `color`'s pending prompt in the serialized game `text`.
 * Returns {body, stats: [{label, mean, n, bought}], playouts, failed}; throws when it is not
 * a prompt for this module or too few playouts finish.
 */
function choose({text, color, model, phase, hidden = [], oppDone = false, seed = 1, playouts = 32, gens, policy = 'learned'}) {
  const kind = kindOf(model, phase);
  if (kind === undefined) throw new Error('not a buy prompt');
  const offer = kind === 'research' ? names(model) : undefined;
  const count = {playouts: 0, failed: 0};
  if (kind === 'draft') return {...draft(text, color, names(model), model.min, {seed, playouts, policy, gens}, count), ...count};
  const run = (body, k) => {
    try {
      count.playouts++;
      return rollout(text, color, {offer, hidden, oppDone}, body, seed * 1009 + k, policy, gens);
    } catch (e) {
      count.failed++;
      count.error = String(e.message).slice(0, 120);
      return undefined;
    }
  };
  // The opening decides far more than one research offer, so it gets four times the playouts.
  const r = kind === 'research' ? research(run, offer, Math.min(model.max, offer.length), playouts)
    : opening(run, model, seed, 4 * playouts);
  return {...r, ...count};
}

/** `choose` for a live in-process game, where the opponent's offer is outside the save. */
function forGame(game, player, model, opts) {
  const opp = game.players.find((p) => p !== player);
  const w = opp.getWaitingFor();
  return choose({...opts, text: JSON.stringify(game.serialize()), color: player.color, model, phase: game.phase,
    hidden: w && game.phase === 'research' && model.type === 'card' ? names(w.toModel(opp)) : [], oppDone: !w});
}

/** Split "NAME+buy[:N[~GENS]]" / "NAME+buyall[:N[~GENS]]" into {base, buy, playouts, gens, policy}. A learned or
 * plan player's buys are judged by games it plays itself, so its weights file carries over. */
function parse(spec) {
  const m = /^(.*)\+(buy|buyall)(?::(\d+(?:~\d+)?))?$/.exec(String(spec));
  if (!m) return {base: String(spec)};
  const [kind, , , searched] = m[1].split(':');
  const policy = kind.startsWith('learned') ? m[1] : ((kind === 'plan' || kind === 'teach') && searched) || 'learned';
  return {base: m[1], buy: m[2], ...S.budget(m[3], 32), policy};
}

/** Whether a player with suffix `buy` searches the prompt `model`. */
function handles(buy, model, phase) {
  const kind = kindOf(model, phase);
  return kind === 'research' || kind === 'draft' ? buy !== undefined : kind === 'opening' && buy === 'buyall';
}

module.exports = {kindOf, fairCopy, choose, forGame, parse, handles, names};
