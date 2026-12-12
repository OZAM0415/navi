import spec from '../../contracts/api/openapi.topic.v1.json' with { type: 'json' }
import { ApiError, type Query } from './api.ts'
import type { TopicEnvelope, TopicResponses, TopicSearchRequest } from './generated/topic-api.ts'
import { topicRuntimeDataset } from './topic-mode.ts'

export { ApiError as TopicApiError }
export type TopicRoute = Exclude<keyof TopicResponses, '/api/v1/topics/candidates' | '/api/v1/operations/status'>
export type TopicCandidatesResponse = TopicResponses['/api/v1/topics/candidates']
export type TopicSnapshotRef = Pick<TopicEnvelope, 'dataset' | 'serving_generation' | 'serving_publication'>

type Schema = {
  $ref?: string
  type?: string
  const?: unknown
  enum?: unknown[]
  anyOf?: Schema[]
  oneOf?: Schema[]
  format?: string
  pattern?: string
  minimum?: number
  maximum?: number
  minLength?: number
  maxLength?: number
  minItems?: number
  maxItems?: number
  items?: Schema
  properties?: Record<string, Schema>
  required?: string[]
  additionalProperties?: Schema | boolean
}
type Operation = { responses: Record<string, { content?: { 'application/json'?: { schema: Schema } } }> }
const definitions = spec.components.schemas as Record<string, Schema>
const operations: Record<keyof TopicResponses, { get?: Operation; post?: Operation }> = spec.paths
const candidatesRoute = '/api/v1/topics/candidates'
const operationsRoute = '/api/v1/operations/status'
const generationPattern = /^[0-9a-f]{64}$/
const publicationPattern = /^[0-9a-f]{64}-[0-9a-f]{32}$/
const dateTimePattern = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function accepts(schema: Schema, value: unknown): boolean {
  if (schema.$ref) {
    const key = schema.$ref.slice('#/components/schemas/'.length)
    if (!schema.$ref.startsWith('#/components/schemas/') || !Object.hasOwn(definitions, key)
        || !accepts(definitions[key], value)) return false
  }
  if (schema.anyOf && !schema.anyOf.some(option => accepts(option, value))) return false
  if (schema.oneOf && schema.oneOf.filter(option => accepts(option, value)).length !== 1) return false
  if (schema.enum && !schema.enum.includes(value)) return false
  if ('const' in schema && value !== schema.const) return false
  switch (schema.type) {
    case 'null': return value === null
    case 'boolean': return typeof value === 'boolean'
    case 'integer':
    case 'number': return typeof value === 'number' && Number.isFinite(value)
      && (schema.type !== 'integer' || Number.isInteger(value))
      && (schema.minimum === undefined || value >= schema.minimum)
      && (schema.maximum === undefined || value <= schema.maximum)
    case 'string': return typeof value === 'string'
      && (schema.pattern === undefined || new RegExp(schema.pattern, 'u').test(value))
      && (schema.format !== 'date-time' || dateTimePattern.test(value) && Number.isFinite(Date.parse(value)))
      && (schema.minLength === undefined || [...value].length >= schema.minLength)
      && (schema.maxLength === undefined || [...value].length <= schema.maxLength)
    case 'array': return Array.isArray(value)
      && (schema.minItems === undefined || value.length >= schema.minItems)
      && (schema.maxItems === undefined || value.length <= schema.maxItems)
      && (schema.items === undefined || value.every(item => accepts(schema.items!, item)))
    case 'object': {
      if (!isObject(value) || schema.required?.some(key => !Object.hasOwn(value, key))) return false
      const properties = schema.properties ?? {}
      return Object.entries(value).every(([key, field]) => {
        if (Object.hasOwn(properties, key)) return accepts(properties[key], field)
        if (isObject(schema.additionalProperties)) return accepts(schema.additionalProperties, field)
        return schema.additionalProperties !== false
      })
    }
    case undefined: return true
    default: return false
  }
}

function validReference(value: TopicSnapshotRef): boolean {
  const { dataset, serving_generation: generation, serving_publication: publication } = value
  return (dataset === 'mock' || dataset === 'real') && generationPattern.test(generation)
    && (publication === null || publicationPattern.test(publication) && publication.startsWith(`${generation}-`))
}

export function topicReference(ref: TopicSnapshotRef): { serving_generation: string; serving_publication?: string } {
  if (!validReference(ref)) throw new ApiError('invalid_request', 422)
  const { serving_generation, serving_publication } = ref
  return serving_publication === null ? { serving_generation } : { serving_generation, serving_publication }
}

export function sameTopicSnapshot(left: TopicSnapshotRef, right: TopicSnapshotRef): boolean {
  return left.dataset === right.dataset && left.serving_generation === right.serving_generation
    && left.serving_publication === right.serving_publication
}

function topicPath(route: TopicRoute, topicId?: string) {
  return route.replace('{topic_id}', () => {
    if (!topicId || topicId !== topicId.trim() || [...topicId].length > 128 || /[/\\\x00-\x1F\x7F]/u.test(topicId)
        || ['.', '..', 'search', 'candidates', 'documents'].includes(topicId)) throw new ApiError('invalid_topic_id', 422)
    try { return encodeURIComponent(topicId) }
    catch { throw new ApiError('invalid_topic_id', 422) }
  })
}

export async function topicCall<R extends TopicRoute>(route: R, options: {
  topicId?: string; query?: Query; body?: TopicSearchRequest; expected?: TopicSnapshotRef; signal?: AbortSignal; base?: string
} = {}): Promise<TopicResponses[R]> {
  const { topicId, query, expected, base = '' } = options
  const dataset = topicRuntimeDataset()
  if (expected && expected.dataset !== dataset) throw new ApiError('invalid_request', 422)
  const method = route === '/api/v1/topics/search' ? 'post' : 'get'
  const reference = expected && { serving_publication: undefined, ...topicReference(expected) }
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries({ ...query, ...(method === 'get' ? reference : undefined) })) {
    if (value != null && value !== '') params.set(key, String(value))
  }
  const body = method === 'post' && options.body ? { ...options.body, ...reference } : undefined
  const url = `${base.replace(/\/$/, '')}${topicPath(route, topicId)}${params.size ? `?${params}` : ''}`
  const envelope = await requestTopic(route, url, { method, dataset, signal: options.signal, body })
  if (!validReference(envelope)) throw new ApiError('invalid_response', 200)
  if (expected && !sameTopicSnapshot(envelope, expected)) throw new ApiError('topic_snapshot_changed', 409)
  if (route === '/api/v1/topics/{topic_id}' && (envelope as TopicResponses['/api/v1/topics/{topic_id}']).data.topic_id !== topicId
      || route === '/api/v2/topics/{topic_id}' && (envelope as TopicResponses['/api/v2/topics/{topic_id}']).data.topic_id !== topicId
      || route === '/api/v1/topics/{topic_id}/timeline'
        && (envelope as TopicResponses['/api/v1/topics/{topic_id}/timeline']).data.items.some(row => row.topic_id !== topicId)
      || route === '/api/v1/topics/search'
        && (envelope as TopicResponses['/api/v1/topics/search']).data.target !== (body?.target ?? 'documents')) {
    throw new ApiError('invalid_response', 200)
  }
  return envelope
}

export async function topicCandidatesCall({ limit, offset, generation, signal, base = '' }: {
  limit: number; offset: number; generation?: string; signal?: AbortSignal; base?: string
}): Promise<TopicCandidatesResponse> {
  if ((generation !== undefined && !generationPattern.test(generation)) || (offset > 0 && !generation)) {
    throw new ApiError('invalid_request', 422)
  }
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) })
  if (generation) params.set('candidate_generation', generation)
  const url = `${base.replace(/\/$/, '')}${candidatesRoute}?${params}`
  const result = await requestTopic(candidatesRoute, url, { method: 'get', dataset: topicRuntimeDataset(), signal })
  if (result.data.limit !== limit || result.data.offset !== offset || result.data.items.some(item => (
    item.document_count < 2 || item.min_similarity > item.max_similarity
  ))) throw new ApiError('invalid_response', 200)
  if (generation && result.candidate_generation !== generation) throw new ApiError('topic_candidate_snapshot_changed', 409)
  return result
}

export function operationsStatusCall(signal: AbortSignal) {
  return requestTopic(operationsRoute, operationsRoute, { method: 'get', dataset: 'real', signal })
}

async function requestTopic<R extends keyof TopicResponses>(route: R, url: string, options: {
  method: 'get' | 'post'; dataset: 'mock' | 'real'; signal?: AbortSignal; body?: TopicSearchRequest
}): Promise<TopicResponses[R]> {
  const { method, dataset, body } = options
  const operation = operations[route][method]
  const timeout = AbortSignal.timeout(12_000)
  const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout
  let response: Response
  let result: unknown
  try {
    signal.throwIfAborted()
    response = await fetch(url, {
      method: method.toUpperCase(), signal, cache: 'no-store', redirect: 'error',
      headers: body ? { 'Content-Type': 'application/json', Accept: 'application/json' } : { Accept: 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    })
    result = await response.json().catch(error => { if (signal.aborted) throw error; return null })
    signal.throwIfAborted()
  } catch (error) {
    if (options.signal?.aborted) throw error
    throw new ApiError(timeout.aborted ? 'request_timeout' : 'backend_connection_failed')
  }

  const schema = operation?.responses[response.status]?.content?.['application/json']?.schema
  if (!response.ok) {
    if (accepts(schema ?? definitions.ErrorBody, result) && isObject(result) && isObject(result.error)
        && typeof result.error.code === 'string') throw new ApiError(result.error.code, response.status)
    throw new ApiError('invalid_response', response.status)
  }
  if (!schema || !accepts(schema, result)) throw new ApiError('invalid_response', response.status)
  const envelope = result as TopicResponses[R]
  if (envelope.dataset !== dataset) throw new ApiError('invalid_response', response.status)
  return envelope
}
