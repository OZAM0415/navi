import assert from 'node:assert/strict'
import test from 'node:test'
import type { IndustryEdge, IndustryGraph, IndustryPath } from '../src/generated/api.ts'
import { combineIndustryRanges, graphCenters, radialIndustry, tradePath } from '../src/industry-layout.ts'

const evidence = { publisher: '한국은행', distributor: '배포처', source_url: 'https://example.org/', source_sha256: '0'.repeat(64),
  reference_year: 2020, price_basis: 'producer', unit: 'million_KRW', sheet: '통합대분류', classification: '상품', limitations: [], event_id: 'demo' }
const node = (id: string, is_mapped = false) => ({ ...evidence, id, is_mapped, industry_code: id, industry_name: `산업 ${id}` })
function trade(source: string, target: string, amount_million_krw: number, cell: string): IndustryEdge {
  return { ...evidence, id: cell, source, target, amount_million_krw, cell, supplier_code: source, using_code: target }
}
function route(anchor_industry_code: string, path_codes: string[], links: IndustryEdge[], direction: IndustryPath['direction']): IndustryPath {
  return { ...evidence, route_id: links.map(link => link.cell).join('-'), anchor_industry_code, path_codes, links, direction, hop_count: 2 }
}
function graph(): IndustryGraph {
  const ab = trade('A', 'B', -30, 'B2')
  const ba = trade('B', 'A', 20, 'A3')
  const bc = trade('B', 'C', 500, 'C3')
  const db = trade('D', 'B', 100, 'B4')
  const zz = trade('A', 'A', 17, 'A2')
  return {
    nodes: [node('A', true), node('B'), node('C'), node('D'), node('E', true)], edges: [ab, ba, bc, db, zz],
    paths: [route('A', ['A', 'B', 'C'], [ab, bc], 'supply_downstream'), route('A', ['D', 'B', 'A'], [db, ba], 'demand_upstream'),
      route('A', ['A', 'B', 'A'], [ab, ba], 'supply_downstream')],
    mappings: [{ ...evidence, industry_code: 'E', rank: 2, mapping_status: 'mapped', mapping_algorithm_version: 'mock',
      doc_id: 'demo', revision_id: 'rev', official_product_count: 33, profile_count: 5 }],
    max_hops: 2, node_limit: 5, edge_limit: 6, path_limit: 4,
    total_edges: 10, total_nodes: 8, total_paths: 6, truncated: true,
  }
}

test('the active mapped center is at the origin and a different mapped center is independently selectable', () => {
  const source = graph()
  assert.deepEqual(graphCenters(source).map(item => item.id), ['E', 'A'])
  assert.deepEqual(radialIndustry(source, 'E', 1, 'both', false).nodes.map(item => item.node.id), ['E'])
  const result = radialIndustry(source, 'A', 1, 'both', false)
  assert.deepEqual(result.nodes.map(item => [item.node.id, item.hop, item.role]), [['A', 0, 'anchor'], ['B', 1, 'both']])
  assert.deepEqual(result.nodes[0].position, { x: 0, y: 0 })
  assert.equal(result.edges.find(item => item.id === 'B2')?.amount_million_krw, -30)
  assert.deepEqual(result.edges.map(item => item.id), ['B2', 'A3', 'A2'])
})

test('a second ring requires a published 2-hop path and a visible parent; cycles do not duplicate the center', () => {
  const source = graph()
  const result = radialIndustry(source, 'A', 2, 'both', false)
  assert.deepEqual(result.nodes.map(item => [item.node.id, item.hop]), [['A', 0], ['B', 1], ['C', 2], ['D', 2]])
  assert.ok(Math.hypot(result.nodes[2].position.x, result.nodes[2].position.y)
    > Math.hypot(result.nodes[1].position.x, result.nodes[1].position.y))
  assert.equal(new Set(result.edges.map(item => item.id)).size, 5)
  assert.ok(result.edges.every(item => source.edges.includes(item)))
  const incomplete = { ...source, edges: source.edges.filter(item => item.id !== 'C3') }
  assert.equal(radialIndustry(incomplete, 'A', 2, 'both', false).nodes.some(item => item.node.id === 'C'), false)
})

test('supply and use filters follow the official arrows without altering signed values', () => {
  const source = graph()
  const supply = radialIndustry(source, 'A', 2, 'supply', false)
  assert.deepEqual(supply.nodes.map(item => item.node.id), ['A', 'B', 'D'])
  assert.deepEqual(supply.edges.map(item => item.id), ['A3', 'A2', 'B4'])
  const use = radialIndustry(source, 'A', 2, 'use', false)
  assert.deepEqual(use.nodes.map(item => item.node.id), ['A', 'B', 'C'])
  assert.equal(use.edges[0].supplier_code, 'A')
  assert.equal(use.edges[0].using_code, 'B')
  assert.equal(use.edges[0].amount_million_krw, -30)
})

test('dense data has a repeatable ranked preview and preserves response limits and metadata', () => {
  const source = graph()
  for (let index = 0; index < 25; index++) {
    const id = `F${index}`
    source.nodes.push(node(id))
    source.edges.push(trade('A', id, index, `Z${index}`))
  }
  source.total_nodes = 38
  source.total_edges = 45
  const preview = radialIndustry(source, 'A', 2, 'both', true)
  assert.equal(preview.nodes.length, 7)
  assert.ok(preview.nodes.every(item => item.hop < 2))
  assert.ok(preview.nodes.some(item => item.node.id === 'F24'))
  assert.ok(preview.edges.some(item => item.cell === 'B2' && item.unit === 'million_KRW'))
  const detail = radialIndustry(source, 'A', 1, 'both', false)
  assert.equal(detail.nodes.length, 13)
  assert.equal(source.total_nodes, 38)
  assert.deepEqual(radialIndustry(source, 'A', 1, 'both', false), detail)
})

test('reciprocal directions separate and self-trades remain selectable as a loop', () => {
  const a = { x: 0, y: 0 }
  const b = { x: 100, y: 0 }
  assert.match(tradePath(a, b, 29, 21, true), /Q 50 13 /)
  assert.match(tradePath(b, a, 21, 29, true), /Q 50 -13 /)
  assert.match(tradePath(a, a, 29, 29, true), / C /)
})

test('the extended query keeps direct trades omitted by the API’s 2-hop limit', () => {
  const source = graph()
  const direct = { ...source, max_hops: 1, edges: source.edges.slice(0, 2), paths: [] }
  const extended = { ...source, edges: source.edges.slice(1) }
  const combined = combineIndustryRanges(direct, extended)
  assert.equal(combined.edges.length, source.edges.length)
  assert.equal(combined.total_edges, source.total_edges)
  assert.equal(combined.truncated, true)
  assert.ok(radialIndustry(combined, 'A', 2, 'both', false).edges.some(edge => edge.cell === 'B2'))
  assert.equal(extended.edges.some(edge => edge.cell === 'B2'), false)
})
