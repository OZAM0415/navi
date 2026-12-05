<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import { Handle, MarkerType, Position, VueFlow, useVueFlow, type Edge, type EdgeMouseEvent, type Node, type NodeMouseEvent } from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import type { IndustryGraph, IndustryNode } from '../generated/api.ts'
import { externalLink, label, number, ratio } from '../format.ts'
import Icon from './Icon.vue'

const props = defineProps<{ graph: IndustryGraph; compact?: boolean }>()
const instance = useId()
const flow = useVueFlow({ id: instance })
const selectedNode = ref<string | null>(null)
const selectedEdge = ref<string | null>(null)
const names = computed(() => new Map(props.graph.nodes.map(node => [node.id, node.industry_name])))
const primary = computed(() => props.graph.mappings.find(item => item.industry_code && names.value.has(item.industry_code))?.industry_code
  ?? props.graph.nodes.find(node => node.is_mapped)?.id ?? props.graph.nodes[0]?.id ?? null)
const incoming = computed(() => new Set(props.graph.edges.filter(edge => edge.target === primary.value).map(edge => edge.source)))
const outgoing = computed(() => new Set(props.graph.edges.filter(edge => edge.source === primary.value).map(edge => edge.target)))
type Role = 'anchor' | 'supplier' | 'consumer' | 'both' | 'linked'
const roles: Record<Role, string> = { anchor: '중심 산업', supplier: '공급', consumer: '사용', both: '공급·사용', linked: '연결 산업' }
function role(node: IndustryNode): Role {
  if (node.id === primary.value) return 'anchor'
  if (incoming.value.has(node.id) && outgoing.value.has(node.id)) return 'both'
  if (incoming.value.has(node.id)) return 'supplier'
  if (outgoing.value.has(node.id)) return 'consumer'
  return 'linked'
}

const nodes = computed<Node[]>(() => {
  const columns: IndustryNode[][] = [[], [], []]
  for (const node of props.graph.nodes) {
    const assigned = role(node)
    columns[assigned === 'anchor' ? 1 : assigned === 'supplier' || assigned === 'both' ? 0 : 2].push(node)
  }
  const maxRows = props.compact ? 3 : 4
  const spacing = 165
  const anchorX = Math.max(1, Math.ceil(columns[0].length / maxRows)) * spacing + 22
  return columns.flatMap((column, lane) => column.map((node, index) => {
    const kind = role(node)
    const group = Math.floor(index / maxRows)
    const rows = Math.min(maxRows, column.length - group * maxRows)
    const x = lane === 0 ? group * spacing : lane === 1 ? anchorX : anchorX + spacing + 22 + group * spacing
    return { id: node.id, type: 'industry', position: { x, y: (index % maxRows - (rows - 1) / 2) * 71 },
      data: { name: node.industry_name, kind, label: roles[kind], code: node.industry_code }, selected: selectedNode.value === node.id }
  }))
})

const edges = computed<Edge[]>(() => props.graph.edges.map(trade => {
  const highlighted = selectedEdge.value === trade.id
    || !!selectedNode.value && (trade.source === selectedNode.value || trade.target === selectedNode.value)
  const color = highlighted ? '#F97316' : '#556980'
  return { id: trade.id, source: trade.source, target: trade.target, type: 'smoothstep',
    selected: selectedEdge.value === trade.id, markerEnd: { type: MarkerType.ArrowClosed, color, width: 19, height: 19 },
    style: { stroke: color, strokeWidth: highlighted ? 2.1 : 1.25 }, interactionWidth: 22 }
}))

const node = computed(() => props.graph.nodes.find(item => item.id === selectedNode.value))
const edge = computed(() => props.graph.edges.find(item => item.id === selectedEdge.value))
const matching = computed(() => node.value && props.graph.mappings.find(item => item.industry_code === node.value?.industry_code))
const evidence = computed(() => edge.value ?? node.value ?? props.graph.mappings[0])
const paths = computed(() => props.graph.paths.filter(path => edge.value ? path.links.some(link => link.cell === edge.value?.cell)
  : node.value ? path.path_codes.includes(node.value.id) : false))
function showNode(id: string) { selectedNode.value = id; selectedEdge.value = null }
function showEdge(id: string) { selectedEdge.value = id; selectedNode.value = null }
function nodeClick(event: NodeMouseEvent) { showNode(event.node.id) }
function edgeClick(event: EdgeMouseEvent) { showEdge(event.edge.id) }
function fit() { void flow.fitView({ padding: 0.22, maxZoom: 1.22 }) }
watch(() => props.graph, async () => {
  selectedNode.value = primary.value
  selectedEdge.value = null
  await nextTick()
  requestAnimationFrame(fit)
}, { immediate: true })
</script>

<template>
  <div v-if="graph.nodes.length" :class="['industry-view', { 'industry-compact': compact }]">
    <div class="industry-canvas" data-testid="industry-graph">
      <div class="graph-tools" aria-label="그래프 보기 설정">
        <button class="button icon-only" type="button" aria-label="확대" @click="flow.zoomIn()"><Icon name="plus" :size="15" /></button>
        <button class="button icon-only" type="button" aria-label="축소" @click="flow.zoomOut()"><Icon name="minus" :size="15" /></button>
        <button class="button icon-only" type="button" aria-label="화면 맞춤" @click="fit"><Icon name="fit" :size="15" /></button>
      </div>
      <VueFlow :id="instance" :nodes="nodes" :edges="edges" :min-zoom="0.35" :max-zoom="3"
               :nodes-draggable="false" :nodes-connectable="false" :zoom-on-double-click="false" :zoom-on-scroll="false" :fit-view-on-init="true"
               @node-click="nodeClick" @edge-click="edgeClick">
        <template #node-industry="{ data }">
          <button type="button" :class="['industry-node', data.kind]" :aria-label="`${data.code} ${data.name} ${data.label}`" @click.stop="showNode(data.code)">
            <Handle type="target" :position="Position.Left" />
            <span>{{ data.label }} · {{ data.code }}</span><strong>{{ data.name }}</strong>
            <Handle type="source" :position="Position.Right" />
          </button>
        </template>
      </VueFlow>
    </div>
    <aside v-if="!compact" class="graph-detail" aria-label="선택한 산업 또는 거래 근거" aria-live="polite">
      <span class="eyebrow">{{ edge ? '공식 거래 근거' : '산업 상세' }}</span>
      <h3>{{ edge ? `${names.get(edge.source) ?? edge.source} → ${names.get(edge.target) ?? edge.target}` : node?.industry_name }}</h3>
      <dl class="definition-grid">
        <div><dt>{{ edge ? '공급 → 사용' : '산업 코드' }}</dt><dd>{{ edge ? `${edge.supplier_code} → ${edge.using_code}` : node?.industry_code ?? '—' }}</dd></div>
        <div><dt>기준 연도</dt><dd>{{ evidence?.reference_year ?? '—' }}</dd></div>
        <div v-if="edge"><dt>실제 거래 금액</dt><dd class="mono">{{ number(edge.amount_million_krw) }} {{ edge.unit === 'million_KRW' ? '백만원' : edge.unit }}</dd></div>
        <div v-if="edge"><dt>원본 셀</dt><dd class="mono">{{ edge.cell }}</dd></div>
        <div v-if="!edge"><dt>사건 산업 관련성</dt><dd>{{ ratio(matching?.relevance_score) }}</dd></div>
        <div v-if="!edge"><dt>매핑 근거</dt><dd class="wrap">{{ matching?.description_ref ?? '—' }}</dd></div>
      </dl>
      <p v-if="matching?.description && !edge" class="panel-note">{{ matching.description }}</p>
      <h4 v-if="paths.length">게시된 연결 경로</h4>
      <ul class="path-list" v-if="paths.length"><li v-for="path in paths.slice(0, 4)" :key="path.route_id">{{ path.path_codes.join(' → ') }} <small>{{ path.hop_count }}홉 · {{ label(path.direction) }}</small></li></ul>
      <p v-if="paths.length > 4" class="panel-note">{{ paths.length }}개 중 4개 경로 표시</p>
      <p v-if="evidence" class="source-link"><a v-if="externalLink(evidence.source_url)" :href="externalLink(evidence.source_url)" target="_blank" rel="noopener noreferrer">{{ evidence.publisher }} · {{ evidence.sheet }} <Icon name="link" :size="13" /></a></p>
      <label class="select-edge"><span>거래 간선 선택</span><select :value="selectedEdge ?? ''" @change="($event.target as HTMLSelectElement).value && showEdge(($event.target as HTMLSelectElement).value)"><option value="">선택하세요</option><option v-for="trade in graph.edges" :value="trade.id" :key="trade.id">{{ trade.source }} → {{ trade.target }} · {{ trade.cell }}</option></select></label>
    </aside>
  </div>
  <div v-else class="data-state compact">현재 사건에 게시된 산업 관계가 없습니다.</div>
  <div class="graph-footer">
    <div class="graph-legend"><span><i class="anchor" /> 중심 산업</span><span><i class="supplier" /> 공급 산업</span><span><i class="consumer" /> 사용 산업</span><span><i class="both" /> 복수 역할</span></div>
    <p>공급 → 사용 · 노드 {{ graph.nodes.length }}/{{ graph.total_nodes }} · 간선 {{ graph.edges.length }}/{{ graph.total_edges }} · 경로 {{ graph.paths.length }}/{{ graph.total_paths }}<span v-if="graph.truncated" class="warning-text"> · 조회 한도 적용</span></p>
    <p v-if="!compact">표시된 금액은 {{ evidence?.reference_year ?? '기준 연도' }} 산업연관표의 거래 기록입니다. 사건에 따른 경제 영향은 별도 근거가 필요합니다.</p>
  </div>
</template>
