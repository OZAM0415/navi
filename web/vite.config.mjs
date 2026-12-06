import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const repository = fileURLToPath(new URL('..', import.meta.url))
const backend = process.env.NABI_WEB_BACKEND_ORIGIN || 'http://127.0.0.1:18092'

export default defineConfig({
  plugins: [vue()],
  server: {
    host: '127.0.0.1',
    fs: { allow: [repository] },
    proxy: { '/api/v1': backend, '/health': backend, '/ready': backend },
  },
  build: {
    rolldownOptions: {
      output: { manualChunks(id) {
        if (id.includes('/node_modules/zrender/')) return 'chart-renderer'
        if (id.includes('/node_modules/echarts/')) return 'charts'
        if (/\/node_modules\/(@vue-flow|d3-[^/]+)\//.test(id)) return 'graph'
      } },
    },
  },
})
