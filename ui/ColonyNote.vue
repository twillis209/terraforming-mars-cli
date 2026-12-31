<template>
  <div v-if="lines.length > 0" class="one-colony-note">
    <div v-for="line in lines" :key="line.text"><b v-if="line.name">{{ $t(line.name) }}:</b> {{ line.text }}</div>
  </div>
</template>

<script lang="ts">
// Says why colony tiles are missing: from a menu, which lists only those that can be chosen now, or
// (without `input`) from the game, which uses only some of them.
import {defineComponent} from 'vue';
import {PlayerViewModel} from '@/common/models/PlayerModel';
import {SelectColonyModel} from '@/common/models/PlayerInputModel';
import {ColonyModel} from '@/common/models/ColonyModel';
import {ColonyName} from '@/common/colonies/ColonyName';
import {Color} from '@/common/Color';
import {getColonyOrThrow} from '@/client/colonies/ClientColonyManifest';

type Line = {name?: string, text: string};

export default defineComponent({
  name: 'ColonyNote',
  props: {
    playerView: {type: Object as () => PlayerViewModel, required: true},
    input: {type: Object as () => SelectColonyModel, required: false},
  },
  computed: {
    lines(): Array<Line> {
      const all = this.playerView.game.colonies;
      if (this.input === undefined) {
        return [
          {text: 'Each game uses only some of the colony tiles. These are the ones in this game.'},
          ...all.filter((c) => !c.isActive).map((c) => ({name: c.name, text: this.closed(c)})),
        ];
      }
      const title = typeof this.input.title === 'string' ? this.input.title : this.input.title.message;
      const building = this.input.buttonLabel === 'Build';
      if (!building && !/trade/i.test(title)) {
        return [];
      }
      const offered = this.input.coloniesModel.map((c) => c.name);
      const missing = all.filter((c) => !offered.includes(c.name))
        .map((c) => ({name: c.name, text: building ? this.unbuildable(c) : this.untradeable(c)}));
      return missing.length === 0 ? [] : [{text: 'Not available now:'}, ...missing];
    },
  },
  methods: {
    who(color: Color): string {
      return color === this.playerView.thisPlayer.color ? 'you' :
        this.playerView.players.find((p) => p.color === color)?.name ?? color;
    },
    closed(colony: ColonyModel): string {
      const holds = colony.name === ColonyName.VENUS ? 'Venus card that collects resources' :
        `card that collects ${(getColonyOrThrow(colony.name).cardResource ?? 'resource').toLowerCase()}s`;
      return `closed until a player plays a ${holds}.`;
    },
    untradeable(colony: ColonyModel): string {
      if (!colony.isActive) {
        return this.closed(colony);
      }
      if (colony.visitors.length > 0) {
        return `${this.who(colony.visitors[0])} already traded here this generation.`;
      }
      return 'can\'t be chosen for this trade.';
    },
    unbuildable(colony: ColonyModel): string {
      if (!colony.isActive) {
        return this.closed(colony);
      }
      if (colony.colonies.includes(this.playerView.thisPlayer.color)) {
        return 'you already have a colony here.';
      }
      if (colony.colonies.length >= 3) {
        return 'all three colony places are taken.';
      }
      return 'you can\'t build here now.';
    },
  },
});
</script>
