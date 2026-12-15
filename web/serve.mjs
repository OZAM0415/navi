import { createServer } from 'node:http'
import { readFile, stat } from 'node:fs/promises'
import { extname, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createApiProxy, writeError as error } from './api-proxy.mjs'

const dist = fileURLToPath(new URL('./dist', import.meta.url))
const preview = process.argv.includes('--real-preview')
const previewHost = '127.0.0.1'
const previewPort = 18697
const topicDataset = process.env.NABI_WEB_TOPIC_DATASET || 'mock'
const topicCatalogVersion = process.env.NABI_WEB_TOPIC_CATALOG_VERSION || '1'
if (!['mock', 'real'].includes(topicDataset)) throw new Error('NABI_WEB_TOPIC_DATASET must be mock or real')
if (!['1', '2'].includes(topicCatalogVersion)) throw new Error('NABI_WEB_TOPIC_CATALOG_VERSION must be 1 or 2')
const topicMarkers = preview ? ['<meta name="nabi-topic-preview" content="real" />']
  : topicDataset === 'real' ? ['<meta name="nabi-topic-dataset" content="real" />'] : []
if (!preview && topicDataset === 'real' && process.env.NABI_WEB_ENABLE_REAL_QUERY === '1') {
  topicMarkers.push('<meta name="nabi-topic-query" content="enabled" />')
}
if (!preview && topicCatalogVersion === '2') topicMarkers.push('<meta name="nabi-topic-catalog" content="2" />')
const backend = preview ? 'http://127.0.0.1:18696'
  : process.env.NABI_WEB_BACKEND_ORIGIN || 'http://127.0.0.1:18092'
const proxy = createApiProxy(backend, { topicOnly: preview })
const index = resolve(dist, 'index.html')

const mime = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.ico': 'image/x-icon', '.svg': 'image/svg+xml' }

async function serve(request, response) {
  response.setHeader('X-Content-Type-Options', 'nosniff')
  if (preview && request.headers.host !== `${previewHost}:${previewPort}`) {
    return error(response, 400, 'invalid_host')
  }
  if (await proxy(request, response)) return
  const url = new URL(request.url, 'http://localhost')
  if (url.pathname === '/healthz' && request.method === 'GET') {
    response.writeHead(200, { 'Content-Type': 'text/plain', 'Cache-Control': 'no-store' })
    return response.end('ok')
  }
  if (!['GET', 'HEAD'].includes(request.method)) return error(response, 405, 'method_not_allowed')
  let file = resolve(dist, `.${decodeURIComponent(url.pathname)}`)
  if (file !== resolve(dist) && !file.startsWith(`${resolve(dist)}${sep}`)) return error(response, 404, 'not_found')
  const exists = await stat(file).then(result => result.isFile()).catch(() => false)
  if (!exists) {
    if (url.pathname.startsWith('/assets/') || extname(url.pathname)) return error(response, 404, 'not_found')
    file = index
  }
  const configuredIndex = topicMarkers.length > 0 && file === index
  const cache = configuredIndex ? 'no-store'
    : file.startsWith(`${resolve(dist, 'assets')}${sep}`) ? 'public, max-age=31536000, immutable' : 'no-cache'
  const bytes = configuredIndex ? await readFile(file, 'utf8').then(html => Buffer.from(
    html.replace('<head>', `<head>\n    ${topicMarkers.join('\n    ')}`),
  )) : await readFile(file)
  response.writeHead(200, { 'Content-Type': mime[extname(file)] || 'application/octet-stream', 'Cache-Control': cache, 'Content-Length': bytes.length })
  response.end(request.method === 'HEAD' ? undefined : bytes)
}

await stat(index)
const server = createServer((request, response) => {
  void serve(request, response).catch(() => {
    if (!response.headersSent) error(response, 400, 'invalid_request')
    else response.destroy()
  })
})
server.requestTimeout = 15_000
server.listen(preview ? previewPort : Number(process.env.PORT || 8080),
  preview ? previewHost : process.env.HOST || '127.0.0.1', () => console.log('NABI Web ready'))
