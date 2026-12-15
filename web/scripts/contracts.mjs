import { mkdir, readFile, writeFile } from 'node:fs/promises'

const spec = JSON.parse(await readFile(new URL('../../contracts/api/openapi.v1.json', import.meta.url)))
const topicSpec = JSON.parse(await readFile(new URL('../../contracts/api/openapi.topic.v1.json', import.meta.url)))

function toType(schema) {
  if (schema.$ref) return schema.$ref.split('/').at(-1)
  if ('const' in schema) return JSON.stringify(schema.const)
  if (schema.enum) return schema.enum.map(value => JSON.stringify(value)).join(' | ')
  if (schema.anyOf) return schema.anyOf.map(toType).join(' | ')
  if (schema.oneOf) return schema.oneOf.map(toType).join(' | ')
  if (schema.type === 'array') return `Array<${toType(schema.items)}>`
  if (schema.type === 'object' || schema.properties) {
    if (schema.additionalProperties && typeof schema.additionalProperties === 'object') {
      return `Record<string, ${toType(schema.additionalProperties)}>`
    }
    return `{\n${Object.entries(schema.properties ?? {}).map(([key, value]) =>
      `  ${key}${schema.required?.includes(key) ? '' : '?'}: ${toType(value)}`).join('\n')}\n}`
  }
  if (schema.type === 'integer') return 'number'
  return schema.type ?? 'unknown'
}

const out = new URL('../src/generated/', import.meta.url)
await mkdir(out, { recursive: true })

function generate(filename, source, schemaEntries, pathEntries, responseType, aliases = []) {
  const schemas = schemaEntries.map(([key, schema]) => `export type ${key} = ${toType(schema)}`)
  const paths = pathEntries.map(([key, methods]) => {
    const method = methods.get ?? methods.post
    return `  '${key}': ${toType(method.responses['200'].content['application/json'].schema)}`
  })
  return writeFile(new URL(filename, out), [
    `// Generated from contracts/api/${source} by npm run contracts.`,
    ...schemas, `export type ${responseType} = {\n${paths.join('\n')}\n}`, ...aliases,
  ].join('\n\n') + '\n')
}

const topicPaths = Object.entries(topicSpec.paths).filter(([path]) => !Object.hasOwn(spec.paths, path))
const topicSchemas = Object.entries(topicSpec.components.schemas).filter(([key]) => !Object.hasOwn(spec.components.schemas, key))

await Promise.all([
  generate('api.ts', 'openapi.v1.json', Object.entries(spec.components.schemas), Object.entries(spec.paths), 'Responses'),
  generate('topic-api.ts', 'openapi.topic.v1.json', topicSchemas, topicPaths, 'TopicResponses', [
    "export type TopicEnvelope = TopicResponses[Exclude<keyof TopicResponses, '/api/v1/topics/candidates' | '/api/v1/operations/status'>]",
    "export type TopicIndustryResponse = TopicResponses['/api/v1/topics/{topic_id}/industries']",
    "export type TopicSearchResult = TopicResponses['/api/v1/topics/search']['data']",
  ]),
])
