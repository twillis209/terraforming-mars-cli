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

await build({
  configFile: false,
  root: upstream,
  cacheDir: path.join(ui, 'dist/.vite'),
  publicDir: false,
  logLevel: 'error',
  plugins: [vue({template: {transformAssetUrls: false}})],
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
