import { createServer } from 'node:http'
import { readFile, stat } from 'node:fs/promises'
import { extname, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createApiProxy, writeError as error } from './api-proxy.mjs'

const dist = fileURLToPath(new URL('./dist', import.meta.url))
const proxy = createApiProxy(process.env.NABI_WEB_BACKEND_ORIGIN || 'http://127.0.0.1:18092')

const mime = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.ico': 'image/x-icon', '.svg': 'image/svg+xml' }

async function serve(request, response) {
  response.setHeader('X-Content-Type-Options', 'nosniff')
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
    file = resolve(dist, 'index.html')
  }
  const cache = file.startsWith(`${resolve(dist, 'assets')}${sep}`) ? 'public, max-age=31536000, immutable' : 'no-cache'
  const bytes = await readFile(file)
  response.writeHead(200, { 'Content-Type': mime[extname(file)] || 'application/octet-stream', 'Cache-Control': cache, 'Content-Length': bytes.length })
  response.end(request.method === 'HEAD' ? undefined : bytes)
}

await stat(resolve(dist, 'index.html'))
const server = createServer((request, response) => {
  void serve(request, response).catch(() => {
    if (!response.headersSent) error(response, 400, 'invalid_request')
    else response.destroy()
  })
})
server.requestTimeout = 15_000
server.listen(Number(process.env.PORT || 8080), process.env.HOST || '127.0.0.1', () => console.log('NABI Web ready'))
