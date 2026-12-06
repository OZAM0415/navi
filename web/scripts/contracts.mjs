import { mkdir, readFile, writeFile } from 'node:fs/promises'

const spec = JSON.parse(await readFile(new URL('../../contracts/api/openapi.v1.json', import.meta.url)))

function toType(schema) {
  if (schema.$ref) return schema.$ref.split('/').at(-1)
  if ('const' in schema) return JSON.stringify(schema.const)
  if (schema.enum) return schema.enum.map(value => JSON.stringify(value)).join(' | ')
  if (schema.anyOf) return schema.anyOf.map(toType).join(' | ')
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

const schemas = Object.entries(spec.components.schemas).map(([key, schema]) => `export type ${key} = ${toType(schema)}`)
const paths = Object.entries(spec.paths).map(([key, methods]) => {
  const method = methods.get ?? methods.post
  return `  '${key}': ${toType(method.responses['200'].content['application/json'].schema)}`
})
const out = new URL('../src/generated/', import.meta.url)
await mkdir(out, { recursive: true })
await writeFile(new URL('api.ts', out), [
  '// Generated from contracts/api/openapi.v1.json by npm run contracts.',
  ...schemas, `export type Responses = {\n${paths.join('\n')}\n}`,
].join('\n\n') + '\n')
