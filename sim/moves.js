'use strict';
// Pending engine inputs -> complete response bodies. A port of bot/resolve.py and
// bot/payment.py for the base game, Corporate Era, Prelude and Colonies: the prompt tree is walked, each real choice is put
// to a policy as a question, and forced or trivial choices are made here.
const {up} = require('./engine');
const {newCard} = up('server/createCard');
const Colonies = require('./colonies');

class Infeasible extends Error {}
class Unhandled extends Error {}

const PAYMENT_KEYS = ['heat', 'megacredits', 'steel', 'titanium', 'plants', 'microbes', 'floaters',
  'lunaArchivesScience', 'spireScience', 'seeds', 'auroraiData', 'graphene', 'kuiperAsteroids'];

function titleOf(node) {
  const t = node.title;
  if (typeof t === 'string') return t;
  if (!t || typeof t.message !== 'string') return String(t ?? '');
  let m = t.message;
  (t.data || []).forEach((item, i) => {
    let v = item && typeof item === 'object' ? (item.value ?? '?') : item;
    if (Array.isArray(v)) v = v.join(', ');
    m = m.replace('${' + i + '}', String(v));
  });
  return m;
}

function cardLabel(c) {
  let label = c.name;
  if (c.calculatedCost !== undefined && c.calculatedCost !== null) label += ` (cost ${c.calculatedCost})`;
  if (c.resources) label += ` [${c.resources} resources]`;
  return label;
}

const live = (node) => (node.cards || []).filter((c) => !c.isDisabled);
const isUndo = (node) => titleOf(node).trim().toLowerCase().startsWith('undo');

function optionLabel(node) {
  let label = titleOf(node) || node.buttonLabel || node.type || '?';
  if (node.type === 'or' && label.startsWith('Claim a milestone')) {
    const names = (node.options || []).map(titleOf);
    if (names.length) label += ': ' + names.join(', ');
  }
  const cards = live(node);
  if (cards.length) label += ': ' + cards.slice(0, 8).map((c) => c.name).join(', ') + (cards.length > 8 ? ', ...' : '');
  return label;
}

function viable(node) {
  if (isUndo(node)) return false;
  if ((node.type === 'projectCard' || node.type === 'card') && node.cards && node.cards.length) {
    return live(node).length >= Math.max(1, node.type === 'card' ? (node.min ?? 1) : 1);
  }
  return true;
}

const tagCache = new Map();
function cardTags(name) {
  let tags = tagCache.get(name);
  if (tags === undefined) {
    try { tags = new Set(newCard(name).tags.map((t) => String(t).toLowerCase())); } catch (e) { tags = new Set(); }
    tagCache.set(name, tags);
  }
  return tags;
}

/** What may pay for `card` (a model card) at this prompt; mirrors Player.paymentOptionsForCard. */
function canUseFor(node, card) {
  const base = node.paymentOptions || {};
  if (card === undefined) return base;
  if (card.standardProjectCanPayWith && typeof card.standardProjectCanPayWith === 'object') {
    return {heat: !!base.heat, ...card.standardProjectCanPayWith};
  }
  const tags = cardTags(card.name);
  return {...base, steel: tags.has('building') || !!base.steel, titanium: tags.has('space') || !!base.titanium};
}

/** Steel/titanium first with no redundant unit, then MC, then heat and plants if allowed. */
function choosePayment(amount, player, canUse, reserve) {
  reserve = reserve || {};
  const have = (key, stock) => Math.max(0, (stock || 0) - (reserve[key] || 0));
  const sv = player.getSteelValue();
  const tv = player.getTitaniumValue();
  const steelMax = canUse.steel ? have('steel', player.steel) : 0;
  const tiMax = canUse.titanium ? have('titanium', player.titanium) : 0;
  let best;
  for (let s = 0; s <= Math.min(steelMax, Math.floor(amount / sv) + 1); s++) {
    for (let t = 0; t <= Math.min(tiMax, Math.floor(amount / Math.max(tv, 1)) + 1); t++) {
      const covered = s * sv + t * tv;
      const overpay = Math.max(0, covered - amount);
      if ((s && overpay >= sv) || (t && overpay >= tv)) continue;
      const key = [Math.max(0, amount - covered), overpay, t];
      if (best === undefined || key[0] < best.key[0] || (key[0] === best.key[0] &&
          (key[1] < best.key[1] || (key[1] === best.key[1] && key[2] < best.key[2])))) best = {key, s, t};
    }
  }
  const payment = {};
  for (const k of PAYMENT_KEYS) payment[k] = 0;
  payment.steel = best.s;
  payment.titanium = best.t;
  const remainder = Math.max(0, amount - best.s * sv - best.t * tv);
  payment.megacredits = Math.min(remainder, have('megacredits', player.megaCredits));
  let short = remainder - payment.megacredits;
  for (const [key, rate, stock] of [['heat', 1, player.heat], ['plants', 3, player.plants]]) {
    if (short <= 0) break;
    if (!canUse[key]) continue;
    const units = Math.min(have(key, stock), Math.ceil(short / rate));
    payment[key] = units;
    short -= units * rate;
  }
  if (short > 0) return undefined;
  return payment;
}

/** Most project cards a corporation can buy at startup, or undefined for no cap. */
function maxAffordable(corporation, playerCardCost) {
  if (corporation === 'Beginner Corporation') return undefined;
  let card;
  try { card = newCard(corporation); } catch (e) { return undefined; }
  if (!card || card.startingMegaCredits === undefined) return undefined;
  const cost = card.cardCost ?? playerCardCost;
  return cost > 0 ? Math.floor(card.startingMegaCredits / cost) : undefined;
}

/** The trade fee to pay: a floater, else energy (heat at best otherwise), else MC, else titanium. */
function tradeFee(options) {
  const order = ['floater', 'energy', 'M€', 'titanium'];
  const rank = options.map((o) => { const i = order.findIndex((w) => titleOf(o).includes(w)); return i < 0 ? order.length : i; });
  return rank.indexOf(Math.min(...rank));
}

const isTrade = (opt) => opt.type === 'and' && titleOf(opt).startsWith('Trade with');

/** The colonies a trade option offers that would give this player anything; `worth` is Colonies.trades if known. */
function tradeTargets(opt, game, player, worth = Colonies.trades(game, player)) {
  const pick = opt.options.find((o) => o.type === 'colony');
  return ((pick && pick.coloniesModel) || []).map((c) => c.name).filter((n) => worth[n] !== undefined);
}

class Resolver {
  /** ctx: {game, player}; policy: {choose(question, ctx) -> index[]}. */
  constructor(ctx, policy) {
    this.ctx = ctx;
    this.policy = policy;
  }

  ask(q) {
    const n = q.labels.length;
    if (q.min > n) throw new Infeasible(`${q.title}: needs ${q.min} of only ${n} choices`);
    if (n === 1 && q.min === 1) return [0];
    if (q.min === q.max && q.max === n) return q.labels.map((_, i) => i);
    if (q.max === 0) return [];
    return this.policy.choose(q, this.ctx);
  }

  resolve(node, top = false) {
    const h = this['h_' + node.type];
    if (h === undefined) throw new Unhandled(`unhandled prompt type ${node.type}: ${titleOf(node)}`);
    return h.call(this, node, top);
  }

  h_option() { return {type: 'option'}; }

  h_and(node) {
    const heat = /^Select how to spend (\d+) heat$/.exec(titleOf(node));
    if (heat) return this.spendHeat(node, Number(heat[1]));
    return {type: 'and', responses: node.options.map((o) => this.resolve(o))};
  }

  /** Stormcraft pays a heat cost with heat first, then floaters at 2 heat each, wasting neither. */
  spendHeat(node, cost) {
    const [heat, floaters] = node.options.map((o) => Number(o.max ?? 0));
    const f = Math.min(floaters, Math.ceil(Math.max(0, cost - heat) / 2));
    const h = Math.min(heat, Math.max(0, cost - 2 * f));
    if (h + 2 * f < cost) throw new Infeasible(`${titleOf(node)}: cannot pay ${cost}`);
    return {type: 'and', responses: [{type: 'amount', amount: h}, {type: 'amount', amount: f}]};
  }

  h_or(node, top) {
    const options = node.options;
    if (titleOf(node) === 'Pay trade fee') {
      const i = tradeFee(options);
      return {type: 'or', index: i, response: this.resolve(options[i])};
    }
    let offered = options.map((_, i) => i).filter((i) => viable(options[i]));
    if (!offered.length) offered = options.map((_, i) => i).filter((i) => !isUndo(options[i]));
    for (let attempt = 0; ; attempt++) {
      const q = {kind: 'or', title: titleOf(node), labels: offered.map((i) => optionLabel(options[i])),
        min: 1, max: 1, top, options: offered.map((i) => options[i])};
      const i = offered[this.ask(q)[0]];
      try {
        return {type: 'or', index: i, response: this.resolve(options[i])};
      } catch (e) {
        if (!(e instanceof Infeasible) || attempt || offered.length < 2) throw e;
        offered = offered.filter((x) => x !== i);
      }
    }
  }

  h_card(node, _top, kind = 'card', cap = undefined) {
    const cards = live(node);
    const min = node.min ?? 1;
    let most = Math.min(node.max ?? 1, cards.length);
    if (cap !== undefined) most = Math.max(min, Math.min(most, cap));
    const q = {kind, title: titleOf(node), labels: cards.map(cardLabel), min, max: most, cards};
    return {type: 'card', cards: this.ask(q).map((i) => cards[i].name)};
  }

  h_initialCards(node) {
    const responses = [];
    let corporation;
    for (const g of node.options) {
      const title = titleOf(g);
      let cap;
      if (corporation && title.toLowerCase().includes('buy')) cap = maxAffordable(corporation, this.ctx.player.cardCost ?? 3);
      const r = this.h_card(g, false, 'initialCards', cap);
      if (title.toLowerCase().includes('corporation') && r.cards.length) corporation = r.cards[0];
      responses.push(r);
    }
    return {type: 'initialCards', responses};
  }

  h_projectCard(node) {
    const affordable = [];
    for (const c of live(node)) {
      const payment = choosePayment(c.calculatedCost ?? 0, this.ctx.player, canUseFor(node, c), c.reserveUnits);
      if (payment !== undefined) affordable.push([c, payment]);
    }
    if (!affordable.length) throw new Infeasible(`${titleOf(node)}: no card is affordable`);
    const q = {kind: 'projectCard', title: titleOf(node), labels: affordable.map(([c]) => cardLabel(c)),
      min: 1, max: 1, cards: affordable.map(([c]) => c)};
    const [card, payment] = affordable[this.ask(q)[0]];
    return {type: 'projectCard', card: card.name, payment};
  }

  h_payment(node) {
    const payment = choosePayment(node.amount ?? 0, this.ctx.player, canUseFor(node), node.reserveUnits);
    if (payment === undefined) throw new Infeasible(`${titleOf(node)}: cannot pay ${node.amount}`);
    return {type: 'payment', payment};
  }

  h_space(node) {
    const ids = node.spaces || [];
    const q = {kind: 'space', title: titleOf(node), labels: ids.map(String), min: 1, max: 1, spaces: ids};
    return {type: 'space', spaceId: ids[this.ask(q)[0]]};
  }

  h_amount(node) {
    const lo = Number(node.min ?? 0);
    const hi = Number(node.max ?? 0);
    const values = [];
    for (let v = lo; v <= hi; v++) values.push(v);
    const q = {kind: 'amount', title: titleOf(node), labels: values.map(String), min: 1, max: 1};
    return {type: 'amount', amount: values[this.ask(q)[0]]};
  }

  h_player(node) {
    const colors = node.players || [];
    const q = {kind: 'player', title: titleOf(node), labels: colors.map(String), min: 1, max: 1};
    return {type: 'player', player: colors[this.ask(q)[0]]};
  }

  h_colony(node) {
    const names = (node.coloniesModel || []).map((c) => c.name);
    const q = {kind: 'colony', title: titleOf(node), labels: names, min: 1, max: 1};
    return {type: 'colony', colonyName: names[this.ask(q)[0]]};
  }

  h_resource(node) {
    const keys = node.include || [];
    const q = {kind: 'resource', title: titleOf(node), labels: keys.map(String), min: 1, max: 1};
    return {type: 'resource', resource: keys[this.ask(q)[0]]};
  }
}

/** The response body for `player`'s pending input, every choice made by `policy`. */
function respond(game, player, policy) {
  const input = player.getWaitingFor();
  return new Resolver({game, player}, policy).resolve(input.toModel(player), true);
}

const MENU_TITLES = ['Take your first action', 'Take your next action'];
const EXCLUDED = ['Sell patents', 'Undo'];

function isActionMenu(model) {
  return model !== undefined && model.type === 'or' && MENU_TITLES.some((t) => titleOf(model).startsWith(t));
}

/** The card a menu answer names: the one played, or the one whose action is used; for a trade, the colony. */
function cardOf(body) {
  const r = body.response || {};
  if (r.type === 'and') return (r.responses.find((x) => x.type === 'colony') || {}).colonyName;
  return r.type === 'card' && r.cards.length === 1 ? r.cards[0] : r.card;
}

/** Whether a menu option is "Perform an action from a played card". */
function isCardAction(opt) {
  return opt.type === 'card' && titleOf(opt).startsWith('Perform an action');
}

/** A policy that takes option `index` at the menu (and card `card` under it), else defers. */
function forcing(inner, model, index, card) {
  const topTitle = titleOf(model);
  const topLabel = optionLabel(model.options[index]);
  const subTitle = titleOf(model.options[index]);
  let usedTop = false;
  return {
    choose(q, ctx) {
      if (!usedTop && q.kind === 'or' && q.title === topTitle) {
        usedTop = true;
        const i = q.labels.indexOf(topLabel);
        if (i < 0) throw new Infeasible(`forced option ${topLabel} not offered`);
        return [i];
      }
      if (card !== undefined && (q.kind === 'projectCard' || q.kind === 'card') && q.title === subTitle) {
        const i = q.cards.findIndex((c) => c.name === card);
        if (i < 0) throw new Infeasible(`forced card ${card} not offered`);
        return [i];
      }
      if (card !== undefined && q.kind === 'colony' && subTitle.startsWith('Trade with')) {
        const i = q.labels.indexOf(card);
        if (i < 0) throw new Infeasible(`forced colony ${card} not offered`);
        return [i];
      }
      return inner.choose(q, ctx);
    },
  };
}

/** Whether a menu entry pays for a temperature or ocean step that no longer exists. The engine still offers these. */
function isWasted(game, label, card) {
  if (card === 'Asteroid:SP' || (label.startsWith('Convert') && label.includes('heat'))) return game.getTemperature() >= 8;
  return card === 'Aquifer' && game.board.getOceanSpaces().length >= 9;
}

/**
 * Moves at the action menu: one per enabled card under "Play project card", per usable card
 * action, per enabled standard project and per colony worth trading with, one per other option; no Sell patents, no Undo, nothing wasted. Each is
 * {label, index, card, body}; sub-choices are filled by `policy`. Unbuildable ones are dropped.
 */
function candidates(game, player, policy) {
  const model = player.getWaitingFor().toModel(player);
  if (!isActionMenu(model)) return [];
  const out = [];
  const build = (label, index, card) => {
    if (isWasted(game, label, card)) return;
    try {
      const body = new Resolver({game, player}, forcing(policy, model, index, card)).resolve(model, true);
      if (body.index !== index) return;
      if (card !== undefined && cardOf(body) !== card) return;
      out.push({label, index, card, body});
    } catch (e) {
      if (!(e instanceof Infeasible)) throw e;
    }
  };
  model.options.forEach((opt, i) => {
    const title = titleOf(opt);
    if (EXCLUDED.some((x) => title.trim().startsWith(x)) || !viable(opt)) return;
    if (opt.type === 'projectCard' || isCardAction(opt)) {
      for (const c of live(opt)) build(`${title}: ${cardLabel(c)}`, i, c.name);
    } else if (isTrade(opt)) {
      for (const name of tradeTargets(opt, game, player)) build(`${title}: ${name}`, i, name);
    } else {
      build(optionLabel(opt), i, undefined);
    }
  });
  return out;
}

module.exports = {respond, candidates, isWasted, cardOf, isCardAction, isTrade, tradeTargets, isActionMenu, titleOf, optionLabel, cardLabel, choosePayment,
  Resolver, Infeasible, Unhandled};
