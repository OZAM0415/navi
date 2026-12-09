import type { TopicIndustryResponse } from './generated/topic-api.ts'
import type { Direction } from './industry-layout.ts'

type Graph = TopicIndustryResponse['data']
type Industry = Graph['nodes'][number]
type Trade = Graph['edges'][number]
type Path = Graph['paths'][number]
type Side = Exclude<Direction, 'both'>
type Role = 'anchor' | 'supplier' | 'consumer' | 'both'
type Point = { x: number; y: number }
type Neighbor = { sides: Set<Side>; weight: number }
type LinkedPath = { path: Path; trades: Trade[]; side: Side | null; parent?: string; terminal?: string }
type Options = { center?: string; hops: 1 | 2; direction: Direction; innerLimit: number; outerLimit: number }
type Vertex = { node: Industry; position: Point; role: Role; hop: 0 | 1 | 2; radius: number }

export function topicMappingLayout(mappings: Graph['mappings'], limit: number) {
  const items = [...mappings].sort((a, b) => a.rank - b.rank || a.industry_code.localeCompare(b.industry_code))
  const visible = items.slice(0, limit)
  const spokes = visible.map((mapping, index) => {
    const angle = visible.length === 1 ? 0 : -Math.PI / 2 + (index + 0.5) * 2 * Math.PI / visible.length
    return { mapping, position: { x: Math.round(50 + Math.cos(angle) * 32), y: Math.round(50 + Math.sin(angle) * 33) } }
  })
  return { items, spokes }
}

function noteNeighbor(neighbors: Map<string, Neighbor>, id: string, side: Side, amount: number) {
  const neighbor = neighbors.get(id) ?? { sides: new Set<Side>(), weight: 0 }
  neighbor.sides.add(side)
  neighbor.weight = Math.max(neighbor.weight, Math.abs(amount))
  neighbors.set(id, neighbor)
}

function strongest(neighbors: Map<string, Neighbor>, limit: number) {
  return [...neighbors].sort(([codeA, a], [codeB, b]) => b.weight - a.weight || codeA.localeCompare(codeB))
    .slice(0, limit).map(([code]) => code)
}

function ringRole(neighbor: Neighbor): Exclude<Role, 'anchor'> {
  return neighbor.sides.size > 1 ? 'both' : neighbor.sides.has('supply') ? 'supplier' : 'consumer'
}

function linkedPaths(graph: Graph, center: string, options: Options, nodes: Map<string, Industry>, trades: Map<string, Trade>) {
  const result: LinkedPath[] = []
  for (const path of graph.paths) {
    if (path.anchor_industry_code !== center || path.hop_count > options.hops) continue
    const side = path.direction === 'demand_upstream' ? 'supply' : path.direction === 'supply_downstream' ? 'use' : null
    if (side && options.direction !== 'both' && options.direction !== side) continue
    const codes = path.path_codes
    if (codes.length !== path.hop_count + 1 || path.edge_ids.length !== path.hop_count
        || !codes.every(code => nodes.has(code))) continue
    const segments = path.edge_ids.map(id => trades.get(id))
    if (!segments.every((edge, index): edge is Trade => !!edge && edge.source === codes[index] && edge.target === codes[index + 1])) continue
    const traversal = side === 'supply' ? [...codes].reverse() : codes
    if (traversal[0] !== center) continue
    if (path.hop_count === 1) {
      if (side || traversal[1] === center) result.push({ path, trades: segments, side })
    } else if (side && new Set(traversal).size === 3) {
      result.push({ path, trades: segments, side, parent: traversal[1], terminal: traversal[2] })
    }
  }
  return result.sort((a, b) => a.path.hop_count - b.path.hop_count
    || a.path.path_codes.join(' ').localeCompare(b.path.path_codes.join(' ')) || a.path.route_id.localeCompare(b.path.route_id))
}

export function topicIndustryLayout(graph: Graph, options: Options) {
  const ranks = new Map(graph.mappings.map(mapping => [mapping.industry_code, mapping.rank]))
  const centers = graph.nodes.filter(node => node.is_mapped && ranks.has(node.id))
    .sort((a, b) => (ranks.get(a.id) ?? Infinity) - (ranks.get(b.id) ?? Infinity) || a.id.localeCompare(b.id))
  const center = centers.find(node => node.id === options.center) ?? centers[0]
  const vertices: Vertex[] = []
  const view = { centers, center, nodes: vertices, edges: [] as Trade[], paths: [] as Path[],
    relatedNodes: [] as Industry[], relatedEdges: [] as Trade[], relatedPaths: [] as Path[], innerRadius: 0, outerRadius: 0 }
  if (!center) return view

  const nodes = new Map(graph.nodes.map(node => [node.id, node]))
  const trades = new Map(graph.edges.filter(edge => nodes.has(edge.source) && nodes.has(edge.target)).map(edge => [edge.id, edge]))
  const direct = new Map<string, Neighbor>()
  const relatedTrades = new Map<string, Trade>()
  const directTrades: Trade[] = []
  for (const edge of trades.values()) {
    if (edge.source !== center.id && edge.target !== center.id) continue
    const side = edge.target === center.id ? 'supply' : 'use'
    const neighbor = side === 'supply' ? edge.source : edge.target
    if (neighbor !== center.id && options.direction !== 'both' && options.direction !== side) continue
    directTrades.push(edge)
    relatedTrades.set(edge.id, edge)
    if (neighbor !== center.id) noteNeighbor(direct, neighbor, side, edge.amount_million_krw)
  }

  const inner = strongest(direct, options.innerLimit)
  const innerSet = new Set(inner)
  const indirect = new Map<string, Neighbor>()
  const outerCandidates = new Map<string, Neighbor>()
  const preferredParents = new Map<string, { code: string; weight: number }>()
  const published = linkedPaths(graph, center.id, options, nodes, trades)
  for (const { side, parent, terminal, trades: segments } of published) {
    if (!side || !parent || !terminal) continue
    for (const edge of segments) relatedTrades.set(edge.id, edge)
    const amount = segments[side === 'supply' ? 0 : 1].amount_million_krw
    noteNeighbor(indirect, terminal, side, amount)
    if (!innerSet.has(parent) || direct.has(terminal)) continue
    noteNeighbor(outerCandidates, terminal, side, amount)
    const previous = preferredParents.get(terminal)
    const weight = Math.abs(amount)
    if (!previous || weight > previous.weight || (weight === previous.weight && parent < previous.code)) {
      preferredParents.set(terminal, { code: parent, weight })
    }
  }

  const outer = strongest(outerCandidates, options.outerLimit)
  const kept = new Set([center.id, ...inner, ...outer])
  const visibleTrades = new Map(directTrades.filter(edge => kept.has(edge.source) && kept.has(edge.target)).map(edge => [edge.id, edge]))
  for (const { path, trades: segments } of published) {
    if (!path.path_codes.every(code => kept.has(code))) continue
    for (const edge of segments) visibleTrades.set(edge.id, edge)
    view.paths.push(path)
  }
  const compareTrades = (a: Trade, b: Trade) => a.source.localeCompare(b.source) || a.target.localeCompare(b.target) || a.id.localeCompare(b.id)
  view.edges = [...visibleTrades.values()].sort(compareTrades)
  view.relatedEdges = [...relatedTrades.values()].sort(compareTrades)
  view.relatedNodes = [...nodes.values()].filter(node => node.id === center.id || direct.has(node.id) || indirect.has(node.id))
    .sort((a, b) => a.id.localeCompare(b.id))
  view.relatedPaths = published.map(({ path }) => path)

  vertices.push({ node: center, position: { x: 0, y: 0 }, role: 'anchor', hop: 0, radius: 32 })
  const innerAngles = new Map<string, number>()
  view.innerRadius = inner.length ? Math.max(102, inner.length * 16) : 0
  view.outerRadius = outer.length ? Math.max(view.innerRadius + 96, outer.length * 18) : 0
  const roleOrder = { supplier: 0, both: 1, consumer: 2 }
  inner.sort((a, b) => roleOrder[ringRole(direct.get(a)!)] - roleOrder[ringRole(direct.get(b)!)] || a.localeCompare(b))
  inner.forEach((code, index) => {
    const angle = -Math.PI / 2 + (index + 0.5) * 2 * Math.PI / inner.length
    innerAngles.set(code, angle)
    place(code, angle, view.innerRadius, 1, 24, ringRole(direct.get(code)!))
  })
  if (outer.length) {
    const aroundParents = outer.map(code => ({ code, angle: innerAngles.get(preferredParents.get(code)!.code)! }))
      .sort((a, b) => a.angle - b.angle || a.code.localeCompare(b.code))
    const step = 2 * Math.PI / outer.length
    const offsets = aroundParents.map(({ angle }, index) => angle - index * step)
    // Circular mean rotates uniformly spaced nodes towards their published intermediaries.
    const rotation = Math.atan2(offsets.reduce((sum, angle) => sum + Math.sin(angle), 0),
      offsets.reduce((sum, angle) => sum + Math.cos(angle), 0))
    aroundParents.forEach(({ code }, index) => place(code, rotation + index * step, view.outerRadius, 2, 21, ringRole(outerCandidates.get(code)!)))
  }
  return view

  function place(code: string, angle: number, orbit: number, hop: 1 | 2, radius: number, role: Role) {
    const position = { x: Math.round(Math.cos(angle) * orbit), y: Math.round(Math.sin(angle) * orbit) }
    vertices.push({ node: nodes.get(code)!, position, role, hop, radius })
  }
}
