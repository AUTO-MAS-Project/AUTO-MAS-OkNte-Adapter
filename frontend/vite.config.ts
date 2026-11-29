import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig({
  base: './',
  publicDir: false,
  plugins: [
    vue(),
    {
      name: 'oknte-panel-classic-script',
      transformIndexHtml: {
        order: 'pre',
        handler(html) {
          return html.replace('<script defer src="./panel/main.ts">', '<script type="module" src="./panel/main.ts">')
        },
      },
      generateBundle: {
        order: 'post',
        handler(_options, bundle) {
          const chunks = Object.values(bundle).filter(output => output.type === 'chunk')
          if (chunks.length !== 1 || chunks[0].fileName !== 'assets/main.js') {
            this.error('The three panels must share assets/main.js')
          }
          // Opaque-origin panels cannot load module dependencies from the asset server.
          for (const output of Object.values(bundle)) {
            if (
              output.type === 'chunk' &&
              (output.imports.length || output.dynamicImports.length || output.exports.length)
            ) {
              this.error('The panel runtime must be a standalone classic script')
            }
            if (output.type === 'asset' && output.fileName.endsWith('.html')) {
              output.source = String(output.source)
                .replaceAll(' type="module"', ' defer')
                .replaceAll(' crossorigin', '')
            }
          }
        },
      },
    },
  ],
  build: {
    outDir: '../src/auto_mas_oknte_adapter/ui',
    emptyOutDir: false,
    assetsInlineLimit: 0,
    modulePreload: false,
    rolldownOptions: {
      input: { script: 'script.html', user: 'user.html', plan: 'plan.html' },
      output: {
        entryFileNames: 'assets/[name].js',
        chunkFileNames: 'assets/[name].js',
        assetFileNames: 'assets/[name][extname]',
      },
    },
  },
})
