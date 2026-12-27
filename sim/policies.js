'use strict';
// Move policies: `random` and `rule` (a port of bot/rules.py, a greedy terraformer with
// no look-ahead). A policy answers one question at a time: choose(question, ctx) -> index[].

const Colonies = require('./colonies');
const {vpPerResource} = Colonies;

function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), a | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

class Rng {
  constructor(seed) { this.next = mulberry32(seed ?? (Math.random() * 4294967296)); }
  int(n) { return Math.floor(this.next() * n); }
  range(lo, hi) { return lo + this.int(hi - lo + 1); }
  sample(n, k) {
    const idx = Array.from({length: n}, (_, i) => i);
    for (let i = 0; i < k; i++) {
      const j = i + this.int(n - i);
      [idx[i], idx[j]] = [idx[j], idx[i]];
    }
    return idx.slice(0, k).sort((a, b) => a - b);
  }
}

function randomPick(q, rng) {
  const hi = Math.min(q.max, q.labels.length);
  const n = q.kind === 'or' ? 1 : Math.max(rng.range(Math.min(q.min, hi), hi), Math.min(q.min, hi));
  return rng.sample(q.labels.length, n);
}

function random(seed) {
  const rng = new Rng(seed);
  return {
    name: 'random',
    choose(q) {
      if (q.kind === 'or') {
        const ok = q.labels.map((l, i) => i).filter((i) => !q.labels[i].startsWith('Sell patents') || q.labels.length === 1);
        return [ok[rng.int(ok.length)]];
      }
      return randomPick(q, rng);
    },
  };
}

// Standard projects worth buying, best first (City only from CITY_GEN).
const SP_ORDER = ['Greenery', 'Aquifer', 'Asteroid:SP', 'City'];
const CITY_GEN = 8;
// Top-level action menu, best first. Never Sell patents, never Undo.
const TOP_ORDER = ['Claim a milestone', 'Convert 8 plants', 'Convert 7 plants', 'Convert 8 heat',
  'Convert 7 heat', 'Trade with', 'Play project card', 'Perform an action from a played card', 'Take first action'];
const INITIAL_BUY = 5;
const STOP_BUYING_GEN = 9; // from this generation on, buy no cards
const OCEAN = 1, GREENERY = 0, CITY = 2;

/** The Python rule player's space score. Quirk kept for parity: the +2 for ocean
 * adjacency applies only with exactly one adjacent ocean (its label test was "+2MC"). */
function spaceScore(ctx, id, title) {
  const board = ctx.game.board;
  const space = board.getSpaceOrThrow ? board.getSpaceOrThrow(id) : board.getSpace(id);
  let oceans = 0, greeneries = 0, ownCities = 0;
  for (const adj of board.getAdjacentSpaces(space)) {
    const type = adj.tile === undefined ? undefined : adj.tile.tileType;
    if (type === OCEAN) oceans++;
    else if (type === GREENERY) greeneries++;
    else if (type === CITY && adj.player !== undefined && adj.player.color === ctx.player.color) ownCities++;
  }
  let s = space.bonus.length + (oceans === 1 ? 2 : 0);
  const t = title.toLowerCase();
  if (t.includes('city')) s += 2 * greeneries;
  else if (t.includes('greenery') || title.includes('plants into')) s += 2 * ownCities + 0.5 * greeneries;
  return s;
}

/** My lead over the best opponent for each award named in `labels` (-Infinity if unknown). */
function awardLeads(ctx, labels) {
  return labels.map((name) => {
    const award = ctx.game.awards.find((a) => a.name === name);
    if (award === undefined) return -Infinity;
    const others = ctx.game.players.filter((p) => p !== ctx.player).map((p) => award.getScore(p));
    return award.getScore(ctx.player) - Math.max(...others);
  });
}

/**
 * Who or what an effect should hit, or undefined when this is not such a question: losses go
 * to an opponent, resources go to and come off the cards where they are worth most points.
 */
function target(q, ctx) {
  const {kind, title, labels} = q;
  if (kind === 'player' && title.includes('decrease')) {
    const i = labels.findIndex((c) => c !== ctx.player.color);
    return i < 0 ? undefined : [i];
  }
  const removing = title.startsWith('Select card to remove');
  if (kind !== 'card' || q.max !== 1 || !(removing || title.startsWith('Select card to add'))) return undefined;
  let best = 0, top = -Infinity;
  q.cards.forEach((c, i) => {
    const owner = ctx.game.players.find((p) => p.tableau.has(c.name));
    const mine = owner === ctx.player;
    const worth = vpPerResource(owner && owner.tableau.get(c.name));
    const s = removing ? (mine ? -10 - worth : worth) : (mine ? worth : -10);
    if (s > top) { top = s; best = i; }
  });
  return [best];
}

/**
 * The learned policy's value of placing the tile named in `title` on a space, in rough
 * megacredits. `w` holds the weights ("tiles" in the weights file).
 *   bonus     per printed bonus: [titanium, steel, plant, card, heat]
 *   ocean     per adjacent ocean
 *   vp        per point scored at once: a greenery beside my city, a city beside a greenery
 *   deny      share of `vp` lost per opponent city beside my greenery
 *   room      city: per adjacent empty land space, where greeneries can follow
 *   cityspot  greenery: per adjacent empty land space
 *   fade      what printed bonuses and ocean money keep once no parameter steps are left
 */
function tileValue(ctx, id, title, w) {
  const {game, player} = ctx;
  const board = game.board;
  const space = board.getSpaceOrThrow(id);
  const t = title.toLowerCase();
  const city = t.includes('city');
  const greenery = !city && (t.includes('greenery') || t.includes('plants into'));
  let oceans = 0, greeneries = 0, mine = 0, theirs = 0, open = 0;
  for (const adj of board.getAdjacentSpaces(space)) {
    if (adj.tile === undefined) { if (adj.spaceType === 'land') open++; continue; }
    const type = adj.tile.tileType;
    if (type === OCEAN) oceans++;
    else if (type === GREENERY) greeneries++;
    else if (board.constructor.isCitySpace ? board.constructor.isCitySpace(adj) : type === CITY) {
      if (adj.player === player) mine++; else theirs++;
    }
  }
  const left = (8 - game.getTemperature()) / 2 + (14 - game.getOxygenLevel()) + (9 - board.getOceanSpaces().length);
  let money = w.ocean * oceans;
  for (const b of space.bonus) money += w.bonus[b] ?? 0;
  let v = money * (w.fade + (1 - w.fade) * Math.min(1, left / 15));
  if (city) v += w.vp * greeneries + w.room * open;
  else if (greenery) v += w.vp * (mine - w.deny * theirs) + w.cityspot * open;
  return v;
}

/** Answers to prompts only the expansions bring, or undefined: which colony, and which prelude first. */
function expansion(q, ctx) {
  const {kind, title, labels} = q;
  if (kind === 'colony') return [Colonies.choose(ctx.game, ctx.player, title, labels)];
  if (kind === 'or' && title.startsWith('Increase') && title.includes('colony track')) return [0];
  if (kind === 'card' && title.startsWith('Select prelude card to play')) {
    // Money first: a prelude that cannot be paid for is lost.
    const money = q.cards.map((c) => preludeMoney(c.name));
    return [money.indexOf(Math.max(...money))];
  }
  return undefined;
}

const moneyCache = new Map();
/** The MC a prelude gives at once. */
function preludeMoney(name) {
  if (!moneyCache.has(name)) {
    const {newCard} = require('./engine').up('server/createCard');
    let mc = 0;
    try { mc = newCard(name).startingMegaCredits; } catch (e) { /* unknown name */ }
    moneyCache.set(name, Number(mc) || 0);
  }
  return moneyCache.get(name);
}

function rule(seed, epsilon = 0) {
  const rng = new Rng(seed);
  const topMenu = (labels, gen) => {
    const find = (prefix) => labels.findIndex((l) => l.startsWith(prefix));
    for (const prefix of TOP_ORDER) {
      const i = find(prefix);
      if (i >= 0) return i;
    }
    let i = find('Standard projects');
    const wanted = SP_ORDER.slice(0, 3).concat(gen >= CITY_GEN ? ['City'] : []);
    if (i >= 0 && wanted.some((s) => labels[i].includes(s))) return i;
    i = find('Pass for this generation');
    if (i < 0) i = find('End Turn');
    if (i < 0) i = labels.findIndex((l) => !l.startsWith('Undo') && !l.startsWith('Sell patents'));
    return Math.max(i, 0);
  };
  return {
    name: 'rule',
    choose(q, ctx) {
      const extra = expansion(q, ctx);
      if (extra) return extra;
      const {labels, title} = q;
      const gen = ctx.game.generation;
      const find = (prefix) => labels.findIndex((l) => l.startsWith(prefix));
      if (q.kind === 'or' && (title.startsWith('Take your') || title.startsWith('Select one option'))) {
        if (epsilon && title.startsWith('Take your') && rng.next() < epsilon) {
          const legal = labels.map((_, i) => i).filter((i) => !labels[i].startsWith('Undo') && !labels[i].startsWith('Sell patents'));
          if (legal.length) return [legal[rng.int(legal.length)]];
        }
        return [topMenu(labels, gen)];
      }
      if (q.kind === 'projectCard' && title.startsWith('Standard projects')) {
        for (const s of SP_ORDER) {
          const i = find(s);
          if (i >= 0) return [i];
        }
      }
      if (q.kind === 'projectCard') {
        let best = 0;
        for (let i = 1; i < q.cards.length; i++) {
          if ((q.cards[i].calculatedCost ?? 0) > (q.cards[best].calculatedCost ?? 0)) best = i;
        }
        return [best];
      }
      if (title.includes('to buy')) {
        const want = title.includes('initial') ? INITIAL_BUY : (gen >= STOP_BUYING_GEN ? 0 : 1 + rng.int(2));
        const n = Math.max(q.min, Math.min(want, q.max, labels.length));
        return rng.sample(labels.length, n);
      }
      if (q.kind === 'space') {
        let best = 0, top = -Infinity;
        q.spaces.forEach((id, i) => {
          const s = spaceScore(ctx, id, title) + rng.next() * 0.1;
          if (s > top) { top = s; best = i; }
        });
        return [best];
      }
      if (q.kind === 'or' && title.includes('remove')) {
        let best = -1, most = -1;
        labels.forEach((l, i) => {
          const m = /(\d+)/.exec(l);
          if (l.startsWith('Remove') && !l.endsWith(`from ${ctx.player.color}`) && m && Number(m[1]) > most) {
            most = Number(m[1]);
            best = i;
          }
        });
        if (best >= 0) return [best];
        const skip = find('Skip');
        return [skip >= 0 ? skip : 0];
      }
      const hit = target(q, ctx);
      if (hit) return hit;
      if (q.kind === 'or' && title.startsWith('Fund an award')) {
        const leads = awardLeads(ctx, labels);
        return [leads.indexOf(Math.max(...leads))];
      }
      if (q.kind === 'or' && title.startsWith('Place any final greenery')) return [0];
      if (q.kind === 'amount') return [labels.length - 1];
      return randomPick(q, rng);
    },
  };
}

/** Whether a menu entry scores or terraforms at no cost worth keeping: plants to greenery, heat to
 * temperature, or the action of a card that collects points. Unused by the pass, these are lost. */
function isFree(game, player, label, card) {
  if (label.startsWith('Convert')) return label.includes('plants') || game.getTemperature() < 8;
  return label.startsWith('Perform an action') && card !== undefined && vpPerResource(player.tableau.get(card)) > 0;
}

const weightCache = new Map();
const BASE_WEIGHTS = 'policy-weights.json', FULL_WEIGHTS = 'policy-weights-expansions.json';
const defaultWeights = (game) => (game && Object.values(game.gameOptions.expansions).some(Boolean) ? FULL_WEIGHTS : BASE_WEIGHTS);

/** The path of the weights that `loadWeights` reads. */
function weightsFile(file, game) {
  const path = require('path');
  return file ? path.resolve(file) : path.join(__dirname, defaultWeights(game));
}

/** The learned policy's {weights, award} from a JSON file (default sim/policy-weights.json, or
 * sim/policy-weights-expansions.json when `game` has any expansion on).
 * `award` is optional: fund an award when leading by `lead` with at most `left` parameter steps to go. */
function loadWeights(file, game) {
  const key = file || defaultWeights(game);
  if (!weightCache.has(key)) weightCache.set(key, JSON.parse(require('fs').readFileSync(weightsFile(file, game), 'utf8')));
  return weightCache.get(key);
}

/**
 * The rule player with its action-menu choice replaced by a linear model fitted to what
 * flat search picks (sim/features.js, sim/fit_policy.py). Every other prompt goes to
 * the rule player.
 */
function learned(seed, epsilon = 0, file) {
  const M = require('./moves');
  const F = require('./features');
  const base = rule(seed, 0);
  const rng = new Rng(seed ^ 0x5bd1e995);
  let wanted; // the card chosen at the menu, for the card prompt that follows
  return {
    name: 'learned',
    choose(q, ctx) {
      const {weights, award, tiles, free, claim} = loadWeights(file, ctx.game);
      if (q.kind === 'or' && q.top && q.title.startsWith('Take your') && q.options) {
        wanted = undefined;
        const state = F.stateOf(ctx.game, ctx.player);
        const score = F.scorer(weights, state);
        // Claim a milestone at once: only three can be claimed, and the opponent may be a move away.
        const m = claim ? q.labels.findIndex((l) => l.startsWith('Claim a milestone')) : -1;
        if (m >= 0) return [m];
        if (award && state.left * 42 <= award.left) {
          // Fund an award I lead clearly once the game is far enough on.
          const i = q.labels.findIndex((l) => l.startsWith('Fund an award'));
          if (i >= 0) {
            const lead = Math.max(...awardLeads(ctx, q.options[i].options.map((o) => o.title)));
            if (lead >= award.lead) return [i];
          }
        }
        const entries = [];
        q.labels.forEach((label, i) => {
          if (label.startsWith('Undo') || label.startsWith('Sell patents')) return;
          if (M.isWasted(ctx.game, label)) return;
          const opt = q.options[i];
          if (opt.type === 'projectCard' || M.isCardAction(opt)) {
            for (const c of (opt.cards || [])) {
              if (c.isDisabled || M.isWasted(ctx.game, label, c.name)) continue;
              entries.push({i, card: c.name, s: score(label, c.name, c.calculatedCost)});
            }
          } else if (M.isTrade(opt)) {
            for (const name of M.tradeTargets(opt, ctx.game, ctx.player, state.trades)) {
              entries.push({i, card: name, s: score(label, name)});
            }
          } else {
            entries.push({i, s: score(label)});
          }
        });
        if (!entries.length) return base.choose(q, ctx);
        let pick = entries[0];
        if (epsilon && rng.next() < epsilon) pick = entries[rng.int(entries.length)];
        else for (const e of entries) if (e.s > pick.s) pick = e;
        if (free && q.labels[pick.i].startsWith('Pass')) {
          const left = entries.filter((e) => isFree(ctx.game, ctx.player, q.labels[e.i], e.card));
          if (left.length) pick = left.reduce((a, e) => (e.s > a.s ? e : a));
        }
        wanted = pick.card;
        return [pick.i];
      }
      if (tiles && q.kind === 'space') {
        let best = 0, top = -Infinity;
        q.spaces.forEach((id, i) => {
          const s = tileValue(ctx, id, q.title, tiles) + rng.next() * 0.1;
          if (s > top) { top = s; best = i; }
        });
        return [best];
      }
      if (q.kind === 'colony' && wanted !== undefined && q.labels.includes(wanted)) {
        const i = q.labels.indexOf(wanted);
        wanted = undefined;
        return [i];
      }
      if ((q.kind === 'projectCard' || q.kind === 'card') && wanted !== undefined) {
        const i = q.cards.findIndex((c) => c.name === wanted);
        wanted = undefined;
        if (i >= 0) return [i];
      } else {
        wanted = undefined;
      }
      return base.choose(q, ctx);
    },
  };
}

/** A playout or arena policy by name: "rule", "random" or "learned[=FILE]". */
function byName(name, seed, epsilon = 0) {
  const [kind, file] = String(name || 'rule').split('=');
  if (kind === 'learned') return learned(seed, epsilon, file);
  if (kind === 'random') return random(seed);
  return rule(seed, epsilon);
}

module.exports = {isFree, loadWeights, weightsFile, random, rule, learned, byName, Rng, mulberry32, _spaceScore: spaceScore};
