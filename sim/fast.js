'use strict';
// Quicker versions of a few busy engine functions, swapped in at run time; upstream's files are
// untouched. Each gives exactly the engine's answer in the two setups the simulator plays, and
// hands over to the engine's own version for any other mix of expansions. SIM_PLAIN_ENGINE=1
// leaves them out, to check that games come out the same.

function install({up, setupOf}) {
  const {Player} = up('server/Player');
  const {Card} = up('server/cards/Card');
  const {StandardProjectCard} = up('server/cards/StandardProjectCard');
  const {MarsBoard} = up('server/boards/MarsBoard');
  const {Board} = up('server/boards/Board');
  const {DEFAULT_PAYMENT_VALUES: RATE} = up('common/inputs/Payment');
  const {OCEAN_TILES, OCEAN_UPGRADE_TILES, CITY_TILES, GREENERY_TILES, TileType} = up('common/TileType');

  const known = new WeakMap();
  /** Whether this game is one of the two setups: no Turmoil, Moon, Venus or promo cards. */
  const plain = (game) => {
    let v = known.get(game);
    if (v === undefined) known.set(game, v = setupOf(game.gameOptions) !== undefined);
    return v;
  };

  // The cards in play that make others cheaper, remembered until another card is played.
  const cheaper = new WeakMap();
  const discounters = (cards) => {
    let v = cheaper.get(cards);
    if (v === undefined || v.n !== cards.length || v.last !== cards[cards.length - 1]) {
      const list = cards.filter((x) => x.getCardDiscount !== undefined &&
        (x.cardDiscount !== undefined || x.getCardDiscount !== Card.prototype.getCardDiscount));
      cheaper.set(cards, v = {n: cards.length, last: cards[cards.length - 1], list});
    }
    return v.list;
  };

  const cost = Player.prototype.getCardCost;
  Player.prototype.getCardCost = function(card) {
    if (!plain(this.game) || this.removedFromPlayCards.length) return cost.call(this, card);
    let c = card.cost - this.colonies.cardDiscount;
    for (const x of discounters(this.tableau.asArray())) c -= x.getCardDiscount(this, card);
    return Math.max(c, 0);
  };

  // What a card would do to the terraform rating matters only under Turmoil's Reds.
  const options = Player.prototype.affordOptionsForCard;
  Player.prototype.affordOptionsForCard = function(card) {
    if (!plain(this.game)) return options.call(this, card);
    const o = this.paymentOptionsForCard(card);
    o.cost = this.getCardCost(card);
    o.reserveUnits = card.reserveUnits;
    o.tr = {};
    return o;
  };

  // A card dearer than everything the player owns together needs no closer look.
  const play = Player.prototype.canPlay;
  Player.prototype.canPlay = function(card) {
    if (plain(this.game) && this.getCardCost(card) > this.megaCredits + this.steel * this.getSteelValue() +
        this.titanium * this.getTitaniumValue() + this.availableHeat() + this.plants * RATE.plants +
        this.getSpendable('microbes') * RATE.microbes + this.getSpendable('floaters') * RATE.floaters) {
      card.additionalProjectCosts = undefined;
      return false;
    }
    return play.call(this, card);
  };

  const afford = Player.prototype.canAffordInternal;
  Player.prototype.canAffordInternal = function(o) {
    if (!plain(this.game)) return afford.call(this, o);
    const r = o.reserveUnits;
    const heat = this.availableHeat();
    if (r !== undefined && (r.megacredits > this.megaCredits || r.steel > this.steel || r.titanium > this.titanium ||
        r.plants > this.plants || r.energy > this.energy || r.heat > (r.heat > 0 ? heat : this.heat))) return {canAfford: false, redsCost: 0};
    const left = (have, k) => have - ((r && r[k]) || 0);
    let sum = left(this.megaCredits, 'megacredits');
    if (o.steel) sum += left(this.steel, 'steel') * this.getSteelValue();
    if (o.titanium) sum += left(this.titanium, 'titanium') * this.getTitaniumValue();
    else if (this.canUseTitaniumAsMegacredits) sum += left(this.titanium, 'titanium') * (this.getTitaniumValue() - 1);
    if (this.canUseHeatAsMegaCredits) sum += left(heat, 'heat');
    if (o.plants) sum += left(this.plants, 'plants') * RATE.plants;
    if (o.microbes) sum += this.getSpendable('microbes') * RATE.microbes;
    if (o.floaters) sum += this.getSpendable('floaters') * RATE.floaters;
    return {canAfford: o.cost <= sum, redsCost: 0};
  };

  // Look for a place to build only when the project is affordable.
  const act = StandardProjectCard.prototype.canAct;
  const PLACED = new Set(['Greenery', 'City', 'Build Colony']);
  StandardProjectCard.prototype.canAct = function(player) {
    if (plain(player.game) && PLACED.has(this.name) && !player.canAfford(this.canPlayOptions(player))) {
      this.clearWarnings();
      return false;
    }
    return act.call(this, player);
  };

  MarsBoard.prototype.getOceanSpaces = function(include) {
    const out = [];
    for (const s of this.spaces) {
      const t = s.tile && s.tile.tileType;
      if (t === undefined || !OCEAN_TILES.has(t)) continue;
      if (OCEAN_UPGRADE_TILES.has(t) ? include?.upgradedOceans ?? true : t === TileType.WETLANDS ? include?.wetlands ?? false : true) out.push(s);
    }
    return out;
  };

  // The same description of a card, without the parts no card in these setups has.
  const Models = up('server/models/ModelUtils');
  const describe = Models.cardsToModel;
  const PROJECT = new Set(['automated', 'active', 'event']);
  Models.cardsToModel = (player, cards, o = {}) => {
    if (!plain(player.game) || player.getSelfReplicatingRobotsTargetCards().length) return describe(player, cards, o);
    return cards.map((card, i) => {
      const {type, name, cardDiscount: d} = card;
      const project = PROJECT.has(type), standard = type === 'standard_project';
      const extra = o.extras && o.extras.get(name);
      let calculatedCost = card.cost;
      if (o.showCalculatedCost) {
        if (standard) calculatedCost = extra?.overriddenCost ?? card.getAdjustedCost(player);
        else if (project && card.cost !== undefined) calculatedCost = player.getCardCost(card);
      }
      const m = {
        resources: o.showResources ? card.resourceCount : undefined,
        name,
        calculatedCost,
        bonusResource: project ? card.bonusResource : undefined,
        discount: d === undefined || Array.isArray(d) ? d : [d],
        cloneTag: 'cloneTag' in card ? card.cloneTag : undefined,
      };
      if (standard) m.standardProjectCanPayWith = card.canPayWith(player);
      if (card.isDisabled || (o.enabled && o.enabled[i] === false)) m.isDisabled = true;
      if (project && card.additionalProjectCosts) m.additionalProjectCosts = card.additionalProjectCosts;
      if (extra && extra.reserveUnits !== undefined) m.reserveUnits = extra.reserveUnits;
      if (card.warnings.size > 0) m.warnings = Array.from(card.warnings);
      return m;
    });
  };

  const {Landlord} = up('server/awards/Landlord');
  const {HAZARD_TILES} = up('common/TileType');
  const landlord = Landlord.prototype.getScore;
  Landlord.prototype.getScore = function(player) {
    if (!plain(player.game)) return landlord.call(this, player);
    let n = 0;
    for (const s of player.game.board.spaces) {
      if (s.tile !== undefined && s.player === player && s.tile.tileType !== TileType.OCEAN && !HAZARD_TILES.has(s.tile.tileType)) n++;
    }
    return n;
  };

  /** Every player's total points in seat order, or undefined where only the engine can tell. */
  function totals(game) {
    const {players, board} = game;
    if (players.length !== 2 || !plain(game) || game.gameOptions.escapeVelocity !== undefined) return undefined;
    const vp = players.map((p) => {
      let n = p.terraformRating + Math.max(0, p.colonies.getVictoryPoints());
      for (const c of p.tableau.asArray()) if (c.victoryPoints !== undefined) n += c.getVictoryPoints(p);
      for (const m of game.claimedMilestones) if (m.player !== undefined && m.player.id === p.id) n += 5;
      return n;
    });
    for (const {award} of game.fundedAwards) {
      const a = award.getScore(players[0]), b = award.getScore(players[1]);
      if (a >= b) vp[0] += 5;
      if (b >= a) vp[1] += 5;
    }
    for (const s of board.spaces) {
      if (s.tile === undefined) continue;
      const green = GREENERY_TILES.has(s.tile.tileType);
      if (!green && !CITY_TILES.has(s.tile.tileType)) continue;
      const n = (green ? 1 : 0) + (CITY_TILES.has(s.tile.tileType) ? board.getAdjacentSpaces(s).filter(Board.isGreenerySpace).length : 0);
      players.forEach((p, i) => { if (Board.spaceOwnedBy(s, p)) vp[i] += n; });
    }
    return vp;
  }
  return totals;
}

module.exports = {install};
