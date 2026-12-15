import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import type { TopicIndustryResponse } from '../src/generated/topic-api.ts'
import * as layout from '../src/topic-graph-layout.ts'

const { topicIndustryLayout } = layout

type Graph = TopicIndustryResponse['data']
type Trade = Graph['edges'][number]
type Path = Graph['paths'][number]
const examples = JSON.parse(readFileSync(new URL('../../contracts/api/topic_examples/http.json', import.meta.url), 'utf8'))
const published = examples.industries.response.json.data as Graph
const workbook = published.provenance.source_sha256

function trade(source: string, target: string, cell: string, amount_million_krw: number): Trade {
  return { source_sha256: workbook, id: `${workbook}:${cell}`, cell, source, target,
    supplier_code: source, using_code: target, amount_million_krw }
}

function route(route_id: string, anchor_industry_code: string, direction: Path['direction'], first: Trade, second: Trade): Path {
  return { route_id, anchor_industry_code, direction, hop_count: 2,
    path_codes: [first.source, first.target, second.target], edge_ids: [first.id, second.id] }
}

function fixture(): Graph {
  const ab = trade('A', 'B', 'B2', -30)
  const ba = trade('B', 'A', 'A3', 20)
  const bc = trade('B', 'C', 'C3', 500)
  const db = trade('D', 'B', 'B4', 100)
  const bcWrongWorkbook = { ...bc, source_sha256: 'x'.repeat(64), id: `${'x'.repeat(64)}:${bc.cell}` }
  return {
    ...structuredClone(published),
    nodes: ['A', 'B', 'C', 'D', 'E', 'F'].map(id => ({ id, industry_code: id, industry_name: id, is_mapped: id === 'A' || id === 'E' })),
    mappings: [{ ...published.mappings[1], industry_code: 'E', rank: 3 },
      { ...published.mappings[0], industry_code: 'G', rank: 1 }, { ...published.mappings[0], rank: 2 }],
    edges: [ab, ba, bc, db, trade('A', 'A', 'A2', 17), trade('A', 'F', 'F2', 4)],
    paths: [route('through-B', 'A', 'supply_downstream', ab, bc), route('to-A', 'A', 'demand_upstream', db, ba),
      route('other-anchor', 'C', 'demand_upstream', ab, bc), route('wrong-workbook', 'A', 'supply_downstream', ab, bcWrongWorkbook)],
    max_hops: 2, total_nodes: 9, total_edges: 8, total_paths: 6, truncated: true,
  }
}

test('only returned ranked mapped nodes can become a center', () => {
  const graph = fixture()
  const view = topicIndustryLayout(graph, { center: 'G', hops: 1, direction: 'both', innerLimit: 12, outerLimit: 12 })
  assert.deepEqual(view.centers.map(node => node.id), ['A', 'E'])
  assert.deepEqual(view.nodes.map(({ node, hop }) => [node.id, hop]), [['A', 0], ['B', 1], ['F', 1]])
  assert.deepEqual(view.nodes[0]?.position, { x: 0, y: 0 })
  const rerooted = topicIndustryLayout(graph, { center: 'E', hops: 1, direction: 'both', innerLimit: 12, outerLimit: 12 })
  assert.deepEqual(rerooted.nodes.map(({ node }) => node.id), ['E'])
})

test('the supply filter follows the published upstream edge order and preserves self trade', () => {
  const view = topicIndustryLayout(fixture(), { center: 'A', hops: 2, direction: 'supply', innerLimit: 12, outerLimit: 12 })
  assert.deepEqual(view.nodes.map(({ node, hop, role }) => [node.id, hop, role]), [
    ['A', 0, 'anchor'], ['B', 1, 'supplier'], ['D', 2, 'supplier'],
  ])
  assert.deepEqual(view.edges.map(edge => edge.cell).sort(), ['A2', 'A3', 'B4'])
  assert.deepEqual(view.paths.map(path => [path.route_id, path.edge_ids]), [['to-A', [`${workbook}:B4`, `${workbook}:A3`]]])
})

test('2-hop paths require the selected anchor and the exact ordered edge IDs', () => {
  const graph = fixture()
  const options = { center: 'A', hops: 2 as const, direction: 'use' as const, innerLimit: 12, outerLimit: 12 }
  const full = topicIndustryLayout(graph, options)
  assert.deepEqual(full.paths.map(path => path.route_id), ['through-B'])
  assert.equal(full.edges.find(edge => edge.cell === 'B2')?.amount_million_krw, -30)
  assert.deepEqual(full.nodes.find(({ node }) => node.id === 'C')?.hop, 2)
  const withoutSecondSegment = topicIndustryLayout({ ...graph, edges: graph.edges.filter(edge => edge.cell !== 'C3') }, options)
  assert.equal(withoutSecondSegment.nodes.some(({ node }) => node.id === 'C'), false)
  assert.deepEqual(withoutSecondSegment.paths, [])
})

test('display caps keep ranked direct nodes and leave paths closed and stable', () => {
  const graph = fixture()
  const options = { center: 'A', hops: 2 as const, direction: 'both' as const, innerLimit: 1, outerLimit: 1 }
  const view = topicIndustryLayout(graph, options)
  assert.deepEqual(view.nodes.map(({ node, hop }) => [node.id, hop]), [['A', 0], ['B', 1], ['C', 2]])
  assert.deepEqual(view.paths.map(path => path.route_id), ['through-B'])
  assert.deepEqual(view.relatedNodes.map(node => node.id).sort(), ['A', 'B', 'C', 'D', 'F'])
  assert.deepEqual(view.relatedEdges.map(edge => edge.cell).sort(), ['A2', 'A3', 'B2', 'B4', 'C3', 'F2'])
  const shuffled = topicIndustryLayout({ ...graph, nodes: [...graph.nodes].reverse(),
    edges: [...graph.edges].reverse(), paths: [...graph.paths].reverse() }, options)
  assert.deepEqual(shuffled.nodes, view.nodes)
})

test('the A01 example retains official trade IDs and distinguishes reciprocal directions', () => {
  const view = topicIndustryLayout(published, { hops: 1, direction: 'both', innerLimit: 6, outerLimit: 0 })
  assert.deepEqual(view.nodes.map(({ node, role }) => [node.id, role]), [['A', 'anchor'], ['C01', 'both']])
  assert.deepEqual(view.edges.map(edge => [edge.source, edge.target, edge.amount_million_krw, edge.id]).sort(), [
    ['A', 'A', 3577731, `${workbook}:C7`], ['A', 'C01', 38265702, `${workbook}:E7`],
    ['C01', 'A', 9532713, `${workbook}:C9`],
  ])
})

test('Topic mapping spokes use published rank without moving the trade center', () => {
  const graph = fixture()
  assert.ok('topicMappingLayout' in layout, 'the published mappings have their own radial view')
  const view = layout.topicMappingLayout(graph.mappings, 2)
  assert.deepEqual(view.items.map(mapping => mapping.industry_code), ['G', 'A', 'E'])
  assert.deepEqual(view.spokes.map(spoke => [spoke.mapping.industry_code, spoke.position]), [
    ['G', { x: 82, y: 50 }], ['A', { x: 18, y: 50 }],
  ])
  assert.equal(topicIndustryLayout(graph, { hops: 1, direction: 'both', innerLimit: 6, outerLimit: 0 }).center?.id, 'A')
})
