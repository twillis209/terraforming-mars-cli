// Builds the one-screen player page into ui/dist, from the game's own source in upstream/ with
// ui/OneScreen.vue in place of its PlayerHome.vue. Writes nothing under upstream/.
//   node ui/build.mjs
import {createRequire} from 'node:module';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const ui = import.meta.dirname;
const upstream = path.resolve(ui, '../upstream');
const from = createRequire(path.join(upstream, 'package.json'));
const load = (name) => import(pathToFileURL(from.resolve(name)).href);

process.chdir(upstream);
const {build} = await load('vite');
const vue = (await load('@vitejs/plugin-vue')).default;
const styles = path.join(upstream, 'src/styles');

// A list of plain choices inside a menu entry (which award, which milestone) starts with nothing
// chosen, and Confirm does nothing until one is: the game's own page ticks the first for you, which
// on this page is easy to confirm unseen. Changed as the source is read, never on disk.
const CHOICES = [
  ['      selectedOption: displayedOptions[selectedIdx],',
    `      selectedOption: this.showtitle === false && this.showsave === false && displayedOptions.length > 1 &&
        displayedOptions.every((o) => o.type === 'option') ? undefined : displayedOptions[selectedIdx],`],
  ['      if (!newOptions.includes(this.selectedOption)) {',
    '      if (this.selectedOption !== undefined && !newOptions.includes(this.selectedOption)) {'],
  ['      ref.saveData();', '      if (ref !== undefined) ref.saveData();'],
  ['    <label v-if="playerinput.warning !== undefined"',
    `    <label v-if="selectedOption === undefined" class="one-choose">{{ $t('Select one option') }}:</label>
    <label v-if="playerinput.warning !== undefined"`],
];
// The menus for trading and for building a colony say why the other tiles are missing.
const COLONIES = [
  ['    <div v-if="showsave === true" class="nofloat">',
    '    <ColonyNote :playerView="playerView" :input="playerinput" />\n    <div v-if="showsave === true" class="nofloat">'],
  ["import Colony from '@/client/components/colonies/Colony.vue';",
    `import Colony from '@/client/components/colonies/Colony.vue';\nimport ColonyNote from ${JSON.stringify(path.join(ui, 'ColonyNote.vue'))};`],
  ['    Colony,\n', '    Colony,\n    ColonyNote,\n'],
];
const CHANGES = {'OrOptions.vue': CHOICES, 'SelectColony.vue': COLONIES};
const changed = {
  name: 'one-screen-changes',
  enforce: 'pre',
  transform(code, id) {
    const file = Object.keys(CHANGES).find((name) => id.endsWith('/src/client/components/' + name));
    if (file === undefined) return null;
    for (const [from, to] of CHANGES[file]) {
      if (code.split(from).length !== 2) throw new Error(`ui/build.mjs: ${file} has changed near "${from.trim()}"`);
      code = code.replace(from, () => to);
    }
    return code;
  },
};

await build({
  configFile: false,
  root: upstream,
  cacheDir: path.join(ui, 'dist/.vite'),
  publicDir: false,
  logLevel: 'error',
  plugins: [changed, vue({template: {transformAssetUrls: false}})],
  resolve: {
    alias: [
      {find: '@/client/components/PlayerHome.vue', replacement: path.join(ui, 'OneScreen.vue')},
      {find: '@', replacement: path.join(upstream, 'src')},
      {find: /^vue$/, replacement: path.join(upstream, 'node_modules/vue/dist/vue.esm-bundler.js')},
    ],
  },
  define: {
    __VUE_OPTIONS_API__: 'true',
    __VUE_PROD_DEVTOOLS__: 'false',
    __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: 'false',
  },
  css: {
    preprocessorOptions: {
      less: {additionalData: '@import "variables.less"; @import "mixins.less";', paths: [styles]},
    },
  },
  build: {
    outDir: path.join(ui, 'dist'),
    emptyOutDir: true,
    target: 'es2021',
    cssCodeSplit: false,
    chunkSizeWarningLimit: 5000,
    rollupOptions: {
      input: path.join(upstream, 'index.html'),
      // Kept out of /assets, which is the game server's. The stylesheet stays at the root because it
      // names the server's images relative to itself.
      output: {
        entryFileNames: 'one/[name]-[hash].js',
        chunkFileNames: 'one/[name]-[hash].js',
        assetFileNames: (asset) => (asset.names?.[0]?.endsWith('.css') ? '' : 'one/') + '[name]-[hash][extname]',
      },
    },
  },
});
console.log('Built the one-screen page in ui/dist');
