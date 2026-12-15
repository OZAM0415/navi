import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { createApiProxy } from './api-proxy.mjs'

const repository = fileURLToPath(new URL('..', import.meta.url))
const backend = process.env.NABI_WEB_BACKEND_ORIGIN || 'http://127.0.0.1:18092'

export default defineConfig({
  plugins: [vue(), {
    name: 'nabi-api-proxy',
    configureServer(server) {
      const proxy = createApiProxy(backend)
      server.middlewares.use((request, response, next) => {
        void proxy(request, response).then(handled => { if (!handled) next() }, next)
      })
    },
  }],
  server: {
    host: '127.0.0.1',
    fs: { allow: [repository] },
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
