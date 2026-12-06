import spec from '../../contracts/api/openapi.v1.json' with { type: 'json' }
import type { Generation, Responses, SearchRequest } from './generated/api.ts'

type Route = keyof Responses
export type Query = Record<string, string | number | null | undefined>
type Schema = {
  $ref?: string; enum?: unknown[]; const?: unknown; anyOf?: Schema[]; type?: string
  format?: string
  items?: Schema; properties?: Record<string, Schema>; required?: string[]; additionalProperties?: Schema | boolean
}
type Operation = { responses: Record<string, { content: { 'application/json': { schema: Schema } } }> }
const definitions = spec.components.schemas as Record<string, Schema>
const operations = spec.paths as Record<string, { get?: Operation; post?: Operation }>

export class ApiError extends Error {
  readonly code: string
  readonly status: number
  constructor(code: string, status = 0) { super(code); this.code = code; this.status = status }
}

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function accepts(schema: Schema, value: unknown): boolean {
  if (schema.$ref) {
    const definition = definitions[schema.$ref.split('/').at(-1) ?? '']
    return Boolean(definition && accepts(definition, value))
  }
  if (schema.anyOf) return schema.anyOf.some(option => accepts(option, value))
  if (schema.enum) return schema.enum.includes(value)
  if ('const' in schema) return value === schema.const
  switch (schema.type) {
    case 'null': return value === null
    case 'integer': return Number.isInteger(value)
    case 'number': return typeof value === 'number' && Number.isFinite(value)
    case 'boolean': return typeof value === 'boolean'
    case 'string': return typeof value === 'string' && (schema.format !== 'date-time' || Number.isFinite(Date.parse(value)))
    case 'array': return Array.isArray(value) && !!schema.items && value.every(item => accepts(schema.items!, item))
    case 'object': {
      if (!object(value) || schema.required?.some(key => !Object.hasOwn(value, key))) return false
      const props = schema.properties ?? {}
      return Object.entries(value).every(([key, field]) => {
        if (Object.hasOwn(props, key)) return accepts(props[key], field)
        if (object(schema.additionalProperties)) return accepts(schema.additionalProperties as Schema, field)
        return schema.additionalProperties !== false
      })
    }
    default: return true
  }
}

export function requestUrl(base: string, route: Route, params: { event_id?: string } = {}, query: Query = {}): string {
  const path = route.replace('{event_id}', () => {
    if (!params.event_id || params.event_id.length > 128 || /[/\\]/.test(params.event_id) || ['.', '..'].includes(params.event_id)) {
      throw new ApiError('invalid_event_id', 422)
    }
    return encodeURIComponent(params.event_id)
  })
  const keys = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) if (value != null && value !== '') keys.set(key, String(value))
  return `${base.replace(/\/$/, '')}${path}${keys.size ? `?${keys}` : ''}`
}

export async function call<R extends Route>(route: R, options: {
  eventId?: string; query?: Query; signal?: AbortSignal; expected?: Generation; body?: SearchRequest; base?: string
} = {}): Promise<Responses[R]> {
  const method = route === '/api/v1/search' ? 'post' : 'get'
  const operation = operations[route][method]
  const timeout = AbortSignal.timeout(12_000)
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout
  const url = requestUrl(options.base ?? import.meta.env?.VITE_API_BASE_URL ?? '', route, { event_id: options.eventId }, options.query)
  let response: Response
  let result: unknown
  try {
    response = await fetch(url, {
      method, signal, cache: 'no-store',
      headers: options.body ? { 'Content-Type': 'application/json', Accept: 'application/json' } : { Accept: 'application/json' },
      body: options.body ? JSON.stringify(options.body) : undefined,
    })
    result = await response.json().catch(error => { if (signal.aborted) throw error; return null })
  } catch (error) {
    if (options.signal?.aborted) throw error
    throw new ApiError(timeout.aborted ? 'request_timeout' : 'backend_connection_failed')
  }
  const readyUnavailable = route === '/ready' && response.status === 503
  if (!response.ok && !readyUnavailable) {
    const code = object(result) && object(result.error) && typeof result.error.code === 'string' ? result.error.code : 'backend_connection_failed'
    throw new ApiError(code, response.status)
  }
  const schema = operation?.responses[response.status]?.content['application/json'].schema
  if (!schema || !accepts(schema, result)) throw new ApiError('invalid_response', response.status)
  if (options.expected && object(result)) {
    const generation = response.headers.get('X-NABI-Serving-Generation')
    if (result.serving_generation !== options.expected.serving_generation || result.dataset !== options.expected.dataset
        || !!generation && generation !== result.serving_generation) throw new ApiError('generation_changed')
  }
  return result as Responses[R]
}
