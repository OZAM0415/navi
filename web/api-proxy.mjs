const eventApi = /^\/api\/v1\/(?:status|events(?:\/[a-zA-Z0-9_%.-]+(?:\/(?:timeline|industries|documents))?)?|trends|industries|sources)$/
const topicRoot = '/api/v1/topics'
const topicDetail = /^\/api\/v1\/topics\/([^/]+)(?:\/(?:timeline|documents|events|industries))?$/
const singletonApi = /^\/api\/v2\/topics(?:\/topic-v2-[a-f0-9]{64})?$/
const maxSearchBytes = 32 * 1024

function expectedMethod(path) {
  if (path === '/api/v1/search' || path === `${topicRoot}/search`) return 'POST'
  if (path === '/health' || path === '/ready' || path === '/api/v1/operations/status'
      || path === topicRoot || path === `${topicRoot}/candidates` || path === `${topicRoot}/documents`
      || eventApi.test(path) || singletonApi.test(path)) return 'GET'
  const segment = topicDetail.exec(path)?.[1]
  if (!segment) return undefined
  try {
    const id = decodeURIComponent(segment)
    if (id === id.trim() && [...id].length <= 128 && !/[/\\\x00-\x1F\x7F]/u.test(id)
        && !['.', '..', 'search', 'candidates', 'documents'].includes(id)) return 'GET'
  } catch { return undefined }
}

export function writeError(response, status, code, extraHeaders = {}) {
  response.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', ...extraHeaders })
  response.end(JSON.stringify({ error: { code } }))
}

async function searchBody(request) {
  if (Number(request.headers['content-length']) > maxSearchBytes) return null
  const chunks = []
  let bytes = 0
  for await (const part of request.iterator({ destroyOnReturn: false })) {
    bytes += part.length
    if (bytes > maxSearchBytes) return null
    chunks.push(part)
  }
  return Buffer.concat(chunks)
}

export function createApiProxy(origin, { topicOnly = false } = {}) {
  const backend = new URL(origin)
  if (!['http:', 'https:'].includes(backend.protocol) || backend.pathname !== '/' || backend.search || backend.hash
      || backend.username || backend.password) throw new Error('NABI_WEB_BACKEND_ORIGIN must be an HTTP origin')

  return async function proxy(request, response) {
    const target = request.url ?? '/'
    const path = target.split('?', 1)[0]
    if (!(path === '/api' || path.startsWith('/api/') || path === '/health' || path === '/ready')) return false
    response.setHeader('X-Content-Type-Options', 'nosniff')
    const url = new URL(target, backend)
    const allowed = !topicOnly || path === '/health' || path === topicRoot || path.startsWith(`${topicRoot}/`)
    const method = allowed && url.pathname === path ? expectedMethod(path) : undefined
    if (!method) {
      writeError(response, 404, 'not_found')
      return true
    }
    if (request.method !== method) {
      writeError(response, 405, 'method_not_allowed', { Allow: method })
      return true
    }
    const client = new AbortController()
    const disconnect = () => { if (!response.writableEnded) client.abort() }
    response.once('close', disconnect)
    const timeout = AbortSignal.timeout(13_000)
    try {
      const body = method === 'POST' ? await searchBody(request) : undefined
      if (body === null) {
        writeError(response, 413, 'search_body_too_large', { Connection: 'close' })
        return true
      }
      const headers = { Accept: 'application/json' }
      if (method === 'POST') {
        headers['Content-Type'] = path === `${topicRoot}/search`
          ? request.headers['content-type'] ?? 'application/json' : 'application/json'
      }
      const upstream = await fetch(url, {
        method, signal: AbortSignal.any([timeout, client.signal]), body, redirect: 'error', headers,
      })
      const data = await upstream.arrayBuffer()
      if (client.signal.aborted) return true
      const outgoing = { 'Cache-Control': 'no-store', 'Content-Type': upstream.headers.get('content-type') || 'application/json' }
      const generation = upstream.headers.get('x-nabi-serving-generation')
      if (generation) outgoing['X-NABI-Serving-Generation'] = generation
      response.writeHead(upstream.status, outgoing)
      response.end(Buffer.from(data))
    } catch {
      if (!client.signal.aborted && !response.destroyed) {
        writeError(response, timeout.aborted ? 504 : 503, timeout.aborted ? 'request_timeout' : 'backend_connection_failed')
      }
    } finally {
      response.off('close', disconnect)
    }
    return true
  }
}
