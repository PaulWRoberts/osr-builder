import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import { fileURLToPath } from 'node:url';

// Two builds from one config:
//   `vite build`        → the browser bundle, written straight into the
//                         FastAPI static dir as fixed names (app.js / app.css).
//                         Static files are served no-cache, so no hashing.
//   `vite build --ssr`  → a Node module that renders a page payload to HTML.
//                         Only the Python test suite uses it (see aose/web/ssr.py).
const STATIC_APP = fileURLToPath(new URL('../aose/web/static/app', import.meta.url));

export default defineConfig(({ isSsrBuild }) => ({
  plugins: [svelte()],
  base: '/static/app/',
  build: isSsrBuild
    ? {
        ssr: 'src/ssr.js',
        outDir: 'dist-ssr',
        emptyOutDir: true,
        rollupOptions: { output: { entryFileNames: 'ssr.js' } },
      }
    : {
        outDir: STATIC_APP,
        emptyOutDir: true,
        cssCodeSplit: false,
        rollupOptions: {
          input: 'src/main.js',
          output: {
            entryFileNames: 'app.js',
            chunkFileNames: 'app-[name].js',
            assetFileNames: 'app[extname]',
          },
        },
      },
}));
