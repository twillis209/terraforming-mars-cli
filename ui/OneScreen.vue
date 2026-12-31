<!-- The player page on one laptop screen, with no page scrolling. It stands in for the game's own
     PlayerHome.vue at build time (ui/build.mjs) and is made of the game's own parts, so every prompt and
     expansion the game's page handles works here too. -->
<template>
  <div id="player-home" class="one" :class="{'one--setup': setup, 'one--folded': !setup && !dockOpen}" ref="root"
       @click.capture="onClick" @change="refit" @mouseover="onHover" @mouseleave="preview = null">
    <Sidebar
      :actingPlayer="acting"
      :playerColor="thisPlayer.color"
      :generation="game.generation"
      :coloniesCount="game.colonies.length"
      :temperature="game.temperature"
      :oxygen="game.oxygenLevel"
      :oceans="game.oceans"
      :venus="game.venusScaleLevel"
      :turmoil="game.turmoil"
      :moonData="game.moon"
      :gameOptions="game.gameOptions"
      :playerNumber="playerView.players.length"
      :lastSoloGeneration="game.lastSoloGeneration"
      :deckSize="game.deckSize"
      :discardPileSize="game.discardPileSize"
      :otherDeckSizes="game.otherDeckSizes" />

    <template v-if="setup">
      <section class="one-panel one-setup" data-fit="flow" data-min="0.4" data-max="0.9">
        <div>
          <WaitingFor :playerView="playerView" :waitingfor="playerView.waitingFor" :requestId="playerView.requestId" />
          <!-- Before the cards can be chosen, or once they have been. -->
          <div v-if="!playerView.waitingFor || playerView.waitingFor.optional">
            <div v-for="card in pickedCards" :key="card.name" class="cardbox"><Card :card="card" /></div>
          </div>
        </div>
      </section>
      <section v-if="game.colonies.length > 0" class="one-tiles" data-fit="flow" data-min="0.3" data-max="0.6">
        <div class="one-colonies">
          <div v-for="colony in game.colonies" :key="colony.name" class="player-home-colony">
            <Colony :colony="colony" :active="colony.isActive" />
          </div>
          <ColonyNote :playerView="playerView" />
        </div>
      </section>
      <section v-if="playerView.players.length > 1" class="one-goals" data-fit="box" data-max="1">
        <div>
          <Milestones :milestones="game.milestones" />
          <Awards :awards="game.awards" />
        </div>
      </section>
    </template>

    <template v-else>
      <section class="one-board" data-fit="box" data-max="1.6">
        <div>
          <Board
            :spaces="game.spaces"
            :expansions="game.gameOptions.expansions"
            :venusScaleLevel="game.venusScaleLevel"
            :boardName="game.gameOptions.boardName"
            :oceans_count="game.oceans"
            :oxygen_level="game.oxygenLevel"
            :temperature="game.temperature"
            :altVenusBoard="game.gameOptions.altVenusBoard"
            :aresData="game.aresData"
            :tileView="tileView"
            @toggleTileView="cycleTileView()"
            id="shortkey-board" />
        </div>
      </section>

      <section class="one-players">
        <div v-for="p in playersInOrder" :key="p.color" data-fit="box" data-max="1">
          <PlayerInfo
            :player="p"
            :playerView="playerView"
            :firstForGen="p.color === playerView.players[0].color"
            :actionLabel="label(p)"
            :playerIndex="p.color === thisPlayer.color ? -1 : 0"
            :hideZeroTags="true" />
        </div>
      </section>

      <section class="one-panel one-actions" :class="{'one-actions--mine': acting}" data-fit="flow" data-min="0.42" data-max="0.9">
        <div>
          <template v-if="game.phase === 'end'">
            <span v-i18n>This game is over!</span> <a :href="'the-end?id=' + playerView.id" v-i18n>Go to game results</a>
          </template>
          <WaitingFor v-else :playerView="playerView" :waitingfor="playerView.waitingFor" :requestId="playerView.requestId" />
        </div>
      </section>

      <section v-if="playerView.players.length > 1" class="one-goals" data-fit="box" data-max="1">
        <div>
          <Milestones :milestones="game.milestones" />
          <Awards :awards="game.awards" />
        </div>
      </section>

      <section class="one-panel one-log">
        <LogPanel :viewModel="playerView" :step="game.step" @spaceClicked="flash" />
      </section>

      <nav class="one-tabs">
        <button v-for="t in tabs" :key="t.id" type="button" :class="{on: t.id === shownTab && dockOpen}"
                :title="t.id === shownTab && dockOpen ? $t('Hide') : ''" @click="toggleTab(t.id)">
          {{ $t(t.name) }} <b>{{ t.count }}</b>
        </button>
      </nav>
      <section v-if="dockOpen" class="one-panel one-dock" :key="shownTab" :data-fit="shownTab === 'colonies' ? 'flow' : 'row'" data-min="0.3" data-max="0.75">
        <div v-if="shownTab === 'hand'" class="one-hand">
          <SortableCards :playerId="playerView.id" :cards="hand" v-model:sortOrder="sortOrder" />
        </div>
        <div v-else-if="shownTab === 'colonies'" class="one-colonies">
          <div class="one-fleets">
            <template v-for="p in playerView.players" :key="p.color">
              <div v-for="i in fleets(p)" :key="p.color + i" :class="'colonies-fleet colonies-fleet-' + p.color"></div>
            </template>
          </div>
          <div v-for="colony in game.colonies" :key="colony.name" class="player-home-colony">
            <Colony :colony="colony" :active="colony.isActive" />
          </div>
          <ColonyNote :playerView="playerView" />
        </div>
        <div v-else class="one-row">
          <div v-for="card in tableau" :key="card.name" class="cardbox">
            <Card :card="card" :actionUsed="isCardActivated(card, tabPlayer)" :cubeColor="tabPlayer.color" />
          </div>
        </div>
      </section>
      <CardSortButtons v-if="dockOpen && shownTab === 'hand'" class="one-sort" v-model:sortOrder="sortOrder" />
    </template>

    <div v-if="preview" class="one-preview" :style="preview.style" v-html="preview.html"></div>
    <KeyboardShortcuts v-show="keyboardShortcutOpened" @close="keyboardShortcutOpened = false" />
  </div>
</template>

<script lang="ts">
import {defineComponent} from 'vue';
import Awards from '@/client/components/Awards.vue';
import Board from '@/client/components/Board.vue';
import Card from '@/client/components/card/Card.vue';
import CardSortButtons from '@/client/components/CardSortButtons.vue';
import Colony from '@/client/components/colonies/Colony.vue';
import ColonyNote from './ColonyNote.vue';
import KeyboardShortcuts from '@/client/components/KeyboardShortcuts.vue';
import LogPanel from '@/client/components/logpanel/LogPanel.vue';
import Milestones from '@/client/components/Milestones.vue';
import PlayerInfo from '@/client/components/overview/PlayerInfo.vue';
import Sidebar from '@/client/components/Sidebar.vue';
import SortableCards from '@/client/components/SortableCards.vue';
import WaitingFor from '@/client/components/WaitingFor.vue';
import {ActionLabel} from '@/client/components/overview/ActionLabel';
import {KeyboardNavigation} from '@/client/components/KeyboardNavigation';
import {HomeMixin} from '@/client/mixins/HomeMixin';
import {sortActiveCards} from '@/client/utils/ActiveCardsSortingOrder';
import {getCardsByType, isCardActivated} from '@/client/utils/CardUtils';
import {setDocumentTitle} from '@/client/utils/documentTitle';
import {SortOrder} from '@/client/utils/SortOrder';
import {CardType} from '@/common/cards/CardType';
import {SpaceId} from '@/common/Types';
import {CardModel} from '@/common/models/CardModel';
import {GameModel} from '@/common/models/GameModel';
import {PlayerViewModel, PublicPlayerModel} from '@/common/models/PlayerModel';

type DataModel = {
  /** 'hand', 'colonies' or the color of the player whose played cards are shown. */
  tab: string;
  /** The player folded the card strip away. */
  folded: boolean;
  sortOrder: SortOrder | undefined;
  preview: {html: string, style: Record<string, string>} | null;
};

/** Observers and the pending frame; not reactive. */
const live: {resize?: ResizeObserver, mutation?: MutationObserver, frame: number} = {frame: 0};

export default defineComponent({
  name: 'PlayerHome',
  mixins: [HomeMixin],
  components: {
    Awards, Board, Card, CardSortButtons, Colony, ColonyNote, KeyboardShortcuts, LogPanel, Milestones, PlayerInfo, Sidebar,
    SortableCards, WaitingFor,
  },
  props: {
    playerView: {type: Object as () => PlayerViewModel, required: true},
  },
  data(): DataModel {
    return {tab: 'hand', folded: false, sortOrder: undefined, preview: null};
  },
  computed: {
    game(): GameModel {
      return this.playerView.game;
    },
    thisPlayer(): PublicPlayerModel {
      return this.playerView.thisPlayer;
    },
    /** Choosing the opening cards, which gets the whole screen. */
    setup(): boolean {
      return this.thisPlayer.tableau.length === 0;
    },
    acting(): boolean {
      const input = this.playerView.waitingFor;
      return this.playerView.players.length > 1 && input !== undefined && !input.optional;
    },
    /** This player first, then the others in turn order. */
    playersInOrder(): Array<PublicPlayerModel> {
      const players = this.playerView.players;
      const at = players.findIndex((p) => p.color === this.thisPlayer.color);
      return [...players.slice(at), ...players.slice(0, at)];
    },
    hand(): Array<CardModel> {
      const v = this.playerView;
      return [...v.preludeCardsInHand, ...v.ceoCardsInHand, ...v.cardsInHand, ...v.draftedCards];
    },
    pickedCards(): Array<CardModel> {
      const v = this.playerView;
      return [...v.pickedCorporationCard, ...v.preludeCardsInHand, ...v.ceoCardsInHand, ...v.cardsInHand];
    },
    tabs(): Array<{id: string, name: string, count: number}> {
      const tabs = [
        {id: 'hand', name: 'Hand', count: this.hand.length},
        ...this.playersInOrder.map((p) => ({
          id: p.color as string,
          name: p.color === this.thisPlayer.color ? 'Played' : p.name,
          count: p.tableau.length,
        })),
      ];
      if (this.game.colonies.length > 0) {
        tabs.push({id: 'colonies', name: 'Colonies', count: this.game.colonies.length});
      }
      return tabs;
    },
    shownTab(): string {
      return this.tabs.some((t) => t.id === this.tab) ? this.tab : 'hand';
    },
    /** Folded by the player or for want of cards, the strip leaves its room to the board and the actions. */
    dockOpen(): boolean {
      return !this.folded && this.tabs.some((t) => t.id === this.shownTab && t.count > 0);
    },
    tabPlayer(): PublicPlayerModel {
      return this.playerView.players.find((p) => p.color === this.shownTab) ?? this.thisPlayer;
    },
    /** Corporation first, then cards with actions or effects, the rest and events. */
    tableau(): Array<CardModel> {
      const cards = this.tabPlayer.tableau;
      return [
        ...getCardsByType(cards, [CardType.CORPORATION, CardType.CEO]),
        ...sortActiveCards(getCardsByType(cards, [CardType.ACTIVE])),
        ...getCardsByType(cards, [CardType.PRELUDE]),
        ...getCardsByType(cards, [CardType.AUTOMATED]),
        ...getCardsByType(cards, [CardType.EVENT]),
        ...this.tabPlayer.selfReplicatingRobotsCards,
      ];
    },
    isCardActivated(): typeof isCardActivated {
      return isCardActivated;
    },
  },
  methods: {
    label(p: PublicPlayerModel): ActionLabel {
      if (this.game.phase === 'research') {
        return p.needsToResearch ? 'researching' : 'none';
      }
      if (this.game.phase === 'drafting') {
        return p.needsToDraft ? 'drafting' : 'none';
      }
      if (this.game.passedPlayers.includes(p.color)) {
        return 'passed';
      }
      return p.isActive ? 'active' : 'none';
    },
    fleets(p: PublicPlayerModel): number {
      return Math.max(0, p.fleetSize - p.tradesThisGeneration);
    },
    /** The game's parts jump down the long page; here the same clicks open a tab. */
    onClick(event: MouseEvent) {
      this.refit();
      const at = event.target as HTMLElement;
      const link = at.closest('a[href^="#"]')?.getAttribute('href');
      const info = at.closest('.player-info-details, .played-cards-button');
      if (link) {
        event.preventDefault();
        this.open(link === '#cards' ? 'hand' : link.slice(1));
      } else if (info) {
        event.preventDefault();
        event.stopPropagation();
        const rows = Array.from(this.$el.querySelectorAll('.one-players > div'));
        this.open(this.playersInOrder[rows.indexOf(info.closest('.one-players > div') as Element)].color);
      }
    },
    open(id: string) {
      if (this.tabs.some((t) => t.id === id)) {
        this.tab = id;
        this.folded = false;
      }
    },
    toggleTab(id: string) {
      if (id === this.shownTab && this.dockOpen) {
        this.folded = true;
      } else {
        this.open(id);
      }
    },
    /** Replaces HomeMixin's keys, which scroll the page. */
    navigatePage(event: KeyboardEvent) {
      const at = event.target as HTMLElement;
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(at.nodeName) && (at as HTMLInputElement).type !== 'radio') {
        return;
      }
      if (event.key === '?') {
        this.keyboardShortcutOpened = !this.keyboardShortcutOpened;
      } else if (!(event.shiftKey || event.ctrlKey || event.metaKey || event.altKey)) {
        const tab = {
          [KeyboardNavigation.PLAYERSOVERVIEW as string]: this.thisPlayer.color as string,
          [KeyboardNavigation.HAND]: 'hand',
          [KeyboardNavigation.COLONIES]: 'colonies',
        }[event.code] ?? this.tabs[Number(/^Digit(\d)$/.exec(event.code)?.[1]) - 1]?.id;
        if (tab) {
          this.open(tab);
        }
      }
    },
    /** A space clicked in the log lights up on the board. */
    flash(id: SpaceId) {
      for (const el of this.$el.querySelectorAll('.board-log-highlight')) {
        if (el.getAttribute('data_log_highlight_id') === id) {
          el.classList.add('highlight');
          setTimeout(() => el.classList.remove('highlight'), 3000);
        }
      }
    },
    /** Shows a full-size copy of a shrunken card or colony under the mouse. */
    onHover(event: MouseEvent) {
      const at = (event.target as HTMLElement).closest<HTMLElement>('.one-panel .card-container, .one-panel .colony-card');
      // The size at rest: on screen, a card may be growing under the mouse.
      const inner = at?.closest<HTMLElement>('[data-fit] > *');
      const zoom = Number(inner?.style.zoom || 1) * (at?.classList.contains('colony-card') ? 0.5 : 1);
      if (!at || at.offsetWidth * zoom > 200) {
        this.preview = null;
        return;
      }
      const r = at.getBoundingClientRect();
      const width = at.classList.contains('card-container') ? 250 : 430;
      const height = at.classList.contains('card-container') ? 360 : 285;
      const left = r.right + 12 + width < innerWidth ? r.right + 12 : r.left - 12 - width;
      this.preview = {
        html: at.outerHTML,
        style: {
          left: Math.max(4, left) + 'px',
          top: Math.max(4, Math.min(r.top + r.height / 2 - height / 2, innerHeight - height - 4)) + 'px',
        },
      };
    },
    refit() {
      cancelAnimationFrame(live.frame);
      live.frame = requestAnimationFrame(() => this.fitAll());
    },
    /** Shrinks or grows each [data-fit] box's content to the room it has. Measured at zoom 1, where all
     *  browsers agree on sizes. 'box' scales a fixed shape; 'flow' re-wraps cards and text as it scales,
     *  and scrolls inside the box if even the smallest size is too tall. 'row' is one row of cards as tall as
     *  the box, overlapping like a fanned hand when there are many. */
    fitAll() {
      const root = this.$refs.root as HTMLElement | undefined;
      for (const box of root?.querySelectorAll<HTMLElement>('[data-fit]') ?? []) {
        const inner = box.firstElementChild as HTMLElement | null;
        const css = getComputedStyle(box);
        const w = box.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight);
        const h = box.clientHeight - parseFloat(css.paddingTop) - parseFloat(css.paddingBottom);
        if (inner === null || w <= 0) {
          continue;
        }
        const scrolled = box.scrollTop;
        const max = Number(box.dataset.max);
        let zoom = max;
        inner.style.zoom = '1';
        if (box.dataset.fit === 'box') {
          inner.style.width = 'max-content';
          zoom = Math.min(max, w / inner.offsetWidth, h > 0 ? h / inner.offsetHeight : max);
        } else if (box.dataset.fit === 'row') {
          const cards = inner.querySelectorAll<HTMLElement>('.cardbox');
          const tallest = Math.max(1, ...Array.from(cards, (c) => c.offsetHeight));
          zoom = Math.min(max, h / tallest);
          inner.style.width = w / zoom + 'px';
          const width = (cards[0]?.offsetWidth ?? 0) + 12;
          const step = cards.length > 1 ? (w / zoom - width) / (cards.length - 1) : width;
          inner.style.setProperty('--step', Math.max(width * 0.36, Math.min(width, step - 0.5)) + 'px');
        } else {
          for (const min = Number(box.dataset.min); ; zoom -= 0.03) {
            zoom = Math.max(zoom, min);
            inner.style.width = w / zoom + 'px';
            if (zoom === min || inner.offsetHeight * zoom <= h) {
              break;
            }
          }
        }
        inner.style.zoom = String(zoom);
        box.scrollTop = scrolled;
      }
    },
  },
  watch: {
    dockOpen() {
      this.preview = null;
      this.refit();
    },
    playerView() {
      this.preview = null;
    },
  },
  mounted() {
    setDocumentTitle(this.game.name);
    const root = this.$refs.root as HTMLElement;
    live.resize = new ResizeObserver(() => this.refit());
    live.resize.observe(root);
    // Not the style attribute, which fitAll writes, nor the players' clocks, which tick every second.
    live.mutation = new MutationObserver((all) => {
      if (all.some((m) => !(m.target as HTMLElement).closest?.('.one-preview, .player-status') && m.target !== root)) {
        this.refit();
      }
    });
    live.mutation.observe(root, {childList: true, subtree: true});
    document.fonts?.ready.then(() => this.refit());
    this.refit();
  },
  unmounted() {
    live.resize?.disconnect();
    live.mutation?.disconnect();
  },
});
</script>

<style lang="less">
#player-home.one {
  position: fixed;
  inset: 0;
  overflow: clip;
  padding: 6px 8px 6px 68px;
  box-sizing: border-box;
  display: grid;
  gap: 6px;
  grid-template-columns: minmax(0, 11fr) minmax(0, 7fr) minmax(0, 8fr);
  grid-template-rows: auto minmax(0, 1fr) clamp(112px, 18.5vh, 170px) 26px clamp(134px, 21.5vh, 210px);
  grid-template-areas:
    'board players players'
    'board actions actions'
    'board goals   log'
    'tabs  tabs    tabs'
    'dock  dock    dock';

  &.one--folded {
    grid-template-columns: minmax(0, 14fr) minmax(0, 7fr) minmax(0, 7fr);
    grid-template-rows: auto minmax(0, 1fr) clamp(112px, 20vh, 190px) 26px;
    grid-template-areas: 'board players players' 'board actions actions' 'board goals log' 'tabs tabs tabs';
  }

  > section { min-width: 0; min-height: 0; }

  .one-panel {
    background: rgba(20, 20, 24, 0.75);
    border: 1px solid #3a3a42;
    border-radius: 8px;
    padding: 6px 8px;
    overflow: hidden auto;
    overscroll-behavior: contain;
  }
  .one-board { grid-area: board; display: flex; justify-content: center; align-items: center; overflow: clip; }
  .one-players {
    grid-area: players;
    > div { overflow: clip; }
    .player-info { margin: 0 0 6px; flex-wrap: nowrap; }
  }
  .one-actions { grid-area: actions; }
  .one-actions--mine { border-color: #e28c22; }
  .one-goals { grid-area: goals; overflow: clip; }
  .one-log {
    grid-area: log;
    overflow: clip;
    padding: 4px 6px;
    .log-container { zoom: 0.65; height: 100%; display: flex; flex-direction: column; }
    h2 { display: none; }
    .log-panel { flex: 1; min-height: 0; width: auto; max-width: none; height: auto; margin: 0; }
    .log-panel .panel-body { height: 100%; max-height: none; }
  }
  .one-tabs {
    grid-area: tabs;
    display: flex;
    gap: 4px;
    button {
      background: #26262c;
      color: #bbb;
      border: 1px solid #3a3a42;
      border-radius: 6px;
      padding: 0 14px;
      font: 14px Ubuntu, sans-serif;
      cursor: pointer;
      b { color: #fff; margin-left: 4px; }
      &.on { background: #5b54d6; color: #fff; }
    }
  }
  .one-sort { grid-area: tabs; justify-self: end; align-self: center; zoom: 0.75; }
  .one-dock { grid-area: dock; }
  .one-row, .sortable-cards {
    display: flex;
    flex-wrap: wrap;
    > div { width: var(--step); margin: 0; }
  }
  .one-dock .cardbox { margin: 0; }
  .one-colonies { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }

  /* The menu on the left and what goes with the chosen entry on the right, so both stay in view. The
     flexible last row takes the extra height of the right side; otherwise the menu's rows would spread. */
  .one-actions .wf-root > .wf-options {
    display: grid;
    grid-template-columns: 250px minmax(0, 1fr);
    grid-template-rows: repeat(24, min-content) 1fr;
    column-gap: 14px;
    > div { display: contents; }
    > label, > div > label { grid-column: 1; margin: 0; }
    > div > label + div { grid-column: 2; grid-row: 1 / -1; margin: 0 !important; }
    > div > .wf-action { grid-column: 1; }
  }

  // The button that confirms a choice stays in view when a long choice scrolls.
  .one-panel .wf-component > .nofloat:last-child, .one-panel .payments-save, .select-initial-cards > .btn {
    position: sticky;
    bottom: 0;
    z-index: 20;
    width: fit-content;
    background: #141418;
    border-radius: 6px;
  }
  .one-actions .cardbox:has(> .colony-card) { zoom: 0.47; }
  .one-colony-note { max-width: 520px; margin: 6px 0; color: #ccc; font: 17px/1.35 Ubuntu, sans-serif; }
  .one-colonies .one-colony-note { font-size: 24px; }
  .one-choose { color: #f5b041; margin: 0 0 4px; }

  // Short windows: the sidebar's two groups of icons would run into each other.
  @media (max-height: 760px) { .sidebar-cont { zoom: 0.85; } }
  @media (max-height: 660px) { .sidebar-cont { zoom: 0.72; } }

  &.one--setup {
    grid-template-columns: minmax(0, 1fr) 400px;
    grid-template-rows: minmax(0, 1fr) clamp(112px, 18.5vh, 170px);
    grid-template-areas: 'setup setup' 'tiles goals';
  }
  .one-setup { grid-area: setup; }
  .one-tiles { grid-area: tiles; overflow: clip; }
  .select-initial-cards {
    display: flex;
    flex-wrap: wrap;
    gap: 0 40px;
    align-items: center;
    // Corporations, preludes, the colonies Aridor may add, then the project cards on rows of their own.
    > * { order: 1; }
    > .wf-component { order: 0; }
    > .wf-component:not(:has(~ .wf-component)) { order: 1; flex-basis: 100%; }
    > .player-home-colony-cont { zoom: 0.9; }
  }

  // The enlarged copy replaces the game's own slight growth of a card under the mouse.
  .one-panel .card-container.filter-div:hover { transform: none; }

  .one-preview {
    position: fixed;
    z-index: 1000;
    pointer-events: none;
    filter: drop-shadow(0 6px 24px #000);
  }
}
.topmost-player-home .notice { display: none; }
</style>
