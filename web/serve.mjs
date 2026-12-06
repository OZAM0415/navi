import { createServer } from 'node:http'
import { readFile, stat } from 'node:fs/promises'
import { extname, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

const dist = fileURLToPath(new URL('./dist', import.meta.url))
const backend = new URL(process.env.NABI_WEB_BACKEND_ORIGIN || 'http://127.0.0.1:18092')
if (!['http:', 'https:'].includes(backend.protocol) || backend.pathname !== '/' || backend.search || backend.hash
    || backend.username || backend.password) throw new Error('NABI_WEB_BACKEND_ORIGIN must be an HTTP origin')

const mime = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.ico': 'image/x-icon', '.svg': 'image/svg+xml' }
const allowedApi = /^\/api\/v1\/(?:status|events(?:\/[a-zA-Z0-9_%.-]+(?:\/(?:timeline|industries|documents))?)?|trends|industries|sources|search)$/

function error(response, status, code) {
  response.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' })
  response.end(JSON.stringify({ error: { code } }))
}

async function proxy(request, response, url) {
  const method = request.method
  if (method !== (url.pathname === '/api/v1/search' ? 'POST' : 'GET')) return error(response, 405, 'method_not_allowed')
  let body
  if (method === 'POST') {
    const chunks = []
    let bytes = 0
    for await (const part of request) {
      bytes += part.length
      if (bytes > 32 * 1024) return error(response, 413, 'search_body_too_large')
      chunks.push(part)
    }
    body = Buffer.concat(chunks)
  }
  const timeout = AbortSignal.timeout(13_000)
  try {
    const upstream = await fetch(new URL(`${url.pathname}${url.search}`, backend), {
      method, signal: timeout, body, redirect: 'error',
      headers: body ? { 'Content-Type': 'application/json', Accept: 'application/json' } : { Accept: 'application/json' },
    })
    const data = await upstream.arrayBuffer()
    const headers = { 'Cache-Control': 'no-store', 'Content-Type': upstream.headers.get('content-type') || 'application/json' }
    const generation = upstream.headers.get('x-nabi-serving-generation')
    if (generation) headers['X-NABI-Serving-Generation'] = generation
    response.writeHead(upstream.status, headers)
    response.end(Buffer.from(data))
  } catch {
    error(response, timeout.aborted ? 504 : 503, timeout.aborted ? 'request_timeout' : 'backend_connection_failed')
  }
}

async function serve(request, response) {
  response.setHeader('X-Content-Type-Options', 'nosniff')
  const url = new URL(request.url, 'http://localhost')
  if (url.pathname === '/healthz' && request.method === 'GET') {
    response.writeHead(200, { 'Content-Type': 'text/plain', 'Cache-Control': 'no-store' })
    return response.end('ok')
  }
  if (allowedApi.test(url.pathname) || url.pathname === '/health' || url.pathname === '/ready') return proxy(request, response, url)
  if (url.pathname.startsWith('/api/')) return error(response, 404, 'not_found')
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
