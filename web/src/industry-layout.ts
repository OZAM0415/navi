import type { IndustryEdge, IndustryGraph, IndustryNode } from './generated/api.ts'

export type Direction = 'both' | 'supply' | 'use'
type Side = Exclude<Direction, 'both'>
type Role = 'anchor' | 'supplier' | 'consumer' | 'both'
type Point = { x: number; y: number }
type Relation = { sides: Set<Side>; parents: Set<string>; weight: number; hop: 1 | 2 }

export const roleLabels: Record<Role, string> = {
  anchor: '중심 산업', supplier: '공급 산업', consumer: '사용 산업', both: '공급·사용 산업',
}

export function graphCenters(graph: IndustryGraph) {
  return graph.nodes.filter(node => node.is_mapped || graph.mappings.some(mapping => mapping.industry_code === node.id))
    .sort((a, b) => rank(a) - rank(b) || a.id.localeCompare(b.id))

  function rank(node: IndustryNode) {
    return graph.mappings.find(mapping => mapping.industry_code === node.id)?.rank ?? Number.MAX_SAFE_INTEGER
  }
}

export function combineIndustryRanges(direct: IndustryGraph, extended: IndustryGraph): IndustryGraph {
  function merge<T>(first: T[], second: T[], key: (item: T) => string) {
    return [...new Map([...second, ...first].map(item => [key(item), item])).values()]
  }
  const nodes = merge(direct.nodes, extended.nodes, node => node.id)
  const edges = merge(direct.edges, extended.edges, edge => edge.id)
  const paths = merge(direct.paths, extended.paths, path => path.route_id)
  return { ...extended, nodes, edges, paths, truncated: nodes.length < extended.total_nodes
    || edges.length < extended.total_edges || paths.length < extended.total_paths }
}

export function radialIndustry(graph: IndustryGraph, center: string, hops: 1 | 2, direction: Direction, compact: boolean) {
  const nodesById = new Map(graph.nodes.map(node => [node.id, node]))
  const edgesByCell = new Map(graph.edges.map(edge => [edge.cell, edge]))
  const centerNode = nodesById.get(center)
  const relations = new Map<string, Relation>()
  const eligible = new Set<IndustryEdge>()

  function relate(id: string, side: Side, weight: number, hop: 1 | 2, parent: string) {
    if (id === center || !nodesById.has(id)) return
    const relation = relations.get(id) ?? { sides: new Set<Side>(), parents: new Set<string>(), weight: 0, hop }
    if (hop === relation.hop) {
      relation.sides.add(side)
      relation.weight = Math.max(relation.weight, weight)
    }
    if (hop === 2) relation.parents.add(parent)
    relations.set(id, relation)
  }
  for (const edge of graph.edges) {
    if (edge.source !== center && edge.target !== center) continue
    const side = edge.target === center ? 'supply' : 'use'
    if (direction !== 'both' && direction !== side && edge.source !== edge.target) continue
    eligible.add(edge)
    relate(side === 'supply' ? edge.source : edge.target, side, Math.abs(edge.amount_million_krw), 1, center)
  }
  if (hops === 2 && !compact) {
    for (const path of graph.paths) {
      if (path.anchor_industry_code !== center || path.hop_count !== 2 || path.direction === 'within_industry') continue
      const side = path.direction === 'demand_upstream' ? 'supply' : 'use'
      if (direction !== 'both' && direction !== side) continue
      const codes = side === 'supply' ? [...path.path_codes].reverse() : path.path_codes
      const [anchor, parent, destination] = codes
      const parentRelation = relations.get(parent)
      if (anchor !== center || new Set(codes).size !== 3 || codes.length !== 3
          || parentRelation?.hop !== 1 || !parentRelation.sides.has(side)) continue
      const link = path.links.find(link => link.supplier_code === (side === 'supply' ? destination : parent)
        && link.using_code === (side === 'supply' ? parent : destination))
      const edge = link && edgesByCell.get(link.cell)
      if (!edge || !nodesById.has(destination)) continue
      eligible.add(edge)
      relate(destination, side, Math.abs(edge.amount_million_krw), 2, parent)
    }
  }
  const ranked = Array.from(relations).sort(([idA, a], [idB, b]) => b.weight - a.weight || idA.localeCompare(idB))
  const inner = ranked.filter(([, relation]) => relation.hop === 1).slice(0, compact ? 6 : 12)
  const keptInner = new Set(inner.map(([id]) => id))
  const outer = ranked.filter(([, relation]) => relation.hop === 2 && [...relation.parents].some(id => keptInner.has(id))).slice(0, 12)
  // A stable order keeps the same direction group together. Each outer node follows its closest visible parent.
  const sideOrder = (relation: Relation) => relation.sides.size === 2 ? 1 : relation.sides.has('supply') ? 0 : 2
  inner.sort(([a, left], [b, right]) => sideOrder(left) - sideOrder(right) || a.localeCompare(b))
  const kept = new Set([center, ...inner.map(([id]) => id), ...outer.map(([id]) => id)])
  const edges = [...eligible].filter(edge => kept.has(edge.source) && kept.has(edge.target))
  const points = new Map<string, Point>([[center, { x: 0, y: 0 }]])
  const innerRadius = Math.max(compact ? 105 : 120, inner.length * (compact ? 16 : 17))
  const outerRadius = Math.max(innerRadius + 104, outer.length * 20)
  const ringAngles = new Map<string, number>()

  function place(id: string, angle: number, radius: number) {
    points.set(id, { x: Math.round(Math.cos(angle) * radius), y: Math.round(Math.sin(angle) * radius) })
  }
  inner.forEach(([id], index) => {
    const angle = Math.PI / 2 + (index + 0.5) * 2 * Math.PI / inner.length
    ringAngles.set(id, angle)
    place(id, angle, innerRadius)
  })
  const orderedOuter = outer.map(([id, relation]) => ({
    id,
    angle: Math.min(...[...relation.parents].map(parent => ringAngles.get(parent) ?? Infinity)),
  })).sort((a, b) => a.angle - b.angle || a.id.localeCompare(b.id))
  // Choose the rotation that keeps outer nodes near their parents while keeping uniform label spacing.
  if (orderedOuter.length) {
    const step = 2 * Math.PI / orderedOuter.length
    let best = Infinity
    let rotation = 0
    for (let t = 0; t < 72; t++) {
      const offset = t * Math.PI / 36
      const cost = orderedOuter.reduce((total, item, index) => total + 1 - Math.cos(offset + index * step - item.angle), 0)
      if (cost < best) { best = cost; rotation = offset }
    }
    orderedOuter.forEach(({ id }, index) => place(id, rotation + index * step, outerRadius))
  }
  const nodes = [...points].filter(([id]) => nodesById.has(id)).map(([id, position]) => {
    const relation = relations.get(id)
    const role: Role = !relation ? 'anchor' : relation.sides.size === 2 ? 'both' : relation.sides.has('supply') ? 'supplier' : 'consumer'
    return { node: nodesById.get(id)!, position, role, hop: relation?.hop ?? 0, radius: id === center ? 29 : 21 }
  })
  return { nodes, edges, center: centerNode }
}

export function tradePath(source: Point, target: Point, startRadius: number, endRadius: number, reciprocal: boolean) {
  const dx = target.x - source.x
  const dy = target.y - source.y
  const distance = Math.hypot(dx, dy)
  if (distance < 1) {
    const { x, y } = source
    return `M ${x - startRadius * .63} ${y - startRadius * .8} C ${x - 52} ${y - 72}, ${x + 52} ${y - 72}, ${x + endRadius * .63} ${y - endRadius * .8}`
  }
  const control = { x: (source.x + target.x) / 2 - (reciprocal ? dy * .13 : 0),
    y: (source.y + target.y) / 2 + (reciprocal ? dx * .13 : 0) }
  function rim(origin: Point, radius: number) {
    const length = Math.hypot(control.x - origin.x, control.y - origin.y)
    return `${origin.x + (control.x - origin.x) * radius / length} ${origin.y + (control.y - origin.y) * radius / length}`
  }
  return `M ${rim(source, startRadius + 1)} Q ${control.x} ${control.y} ${rim(target, endRadius + 2)}`
}
