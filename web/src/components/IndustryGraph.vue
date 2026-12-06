<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, useId, watch } from 'vue'
import { Handle, MarkerType, Position, VueFlow, useVueFlow, type Edge, type EdgeMouseEvent, type Node, type NodeMouseEvent } from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import type { IndustryGraph } from '../generated/api.ts'
import { externalLink, label, number, ratio } from '../format.ts'
import { combineIndustryRanges, graphCenters, radialIndustry, roleLabels, tradePath, type Direction } from '../industry-layout.ts'
import Icon from './Icon.vue'
import { session } from '../data.ts'

const props = defineProps<{ graph: IndustryGraph; extendedGraph?: IndustryGraph | null; compact?: boolean; expanded?: boolean }>()
const instance = useId()
const flow = useVueFlow({ id: instance })
const fullscreenDialog = ref<HTMLDialogElement | null>(null)
const fullscreenButton = ref<HTMLButtonElement | null>(null)
const canvas = ref<HTMLElement | null>(null)
const selectedNode = ref<string | null>(null)
const selectedEdge = ref<string | null>(null)
const centerChoice = ref('')
const hops = ref<1 | 2>(1)
const direction = ref<Direction>('both')
const full = ref(false)

const names = computed(() => new Map(props.graph.nodes.map(node => [node.id, node.industry_name])))
const centers = computed(() => graphCenters(props.graph))
const center = computed(() => centers.value.find(node => node.id === centerChoice.value)?.id
  ?? centers.value[0]?.id ?? props.graph.nodes[0]?.id ?? '')
const extended = computed(() => props.extendedGraph && combineIndustryRanges(props.graph, props.extendedGraph))
const response = computed(() => hops.value === 2 && extended.value ? extended.value : props.graph)
const view = computed(() => radialIndustry(response.value, center.value, hops.value, direction.value, !!props.compact))
const vertices = computed(() => new Map(view.value.nodes.map(item => [item.node.id, item])))
const selection = computed(() => selectedEdge.value ?? selectedNode.value)
const adjacent = computed(() => new Set(view.value.edges.filter(edge => selectedEdge.value
  ? edge.id === selectedEdge.value : edge.source === selectedNode.value || edge.target === selectedNode.value).flatMap(edge => [edge.source, edge.target])))
const nodes = computed<Node[]>(() => view.value.nodes.map(({ node, role, position, radius, hop }) => ({
  id: node.id,
  type: 'industry',
  position: { x: position.x - 52, y: position.y - radius },
  data: {
    id: node.id, name: node.industry_name, kind: role, label: roleLabels[role], code: node.industry_code, radius, hop,
    dim: !!selection.value && node.id !== selectedNode.value && !adjacent.value.has(node.id),
  },
  selected: selectedNode.value === node.id,
})))
const edges = computed<Edge[]>(() => {
  const pairs = new Set(view.value.edges.map(edge => `${edge.source}:${edge.target}`))
  const maxAmount = Math.max(1, ...view.value.edges.map(edge => Math.abs(edge.amount_million_krw)))
  return view.value.edges.map(trade => {
    const source = vertices.value.get(trade.source)!
    const target = vertices.value.get(trade.target)!
    const highlighted = selectedEdge.value ? trade.id === selectedEdge.value
      : trade.source === selectedNode.value || trade.target === selectedNode.value
    const indirect = trade.source !== center.value && trade.target !== center.value
    const negative = trade.amount_million_krw < 0
    const color = highlighted ? 'var(--color-primary-hover)' : negative ? 'var(--color-warning)'
      : indirect ? 'var(--color-graph-indirect)' : 'var(--color-graph-line)'
    const width = 1.2 + 2 * Math.sqrt(Math.abs(trade.amount_million_krw) / maxAmount)
    return {
      id: trade.id, source: trade.source, target: trade.target, type: 'trade',
      selected: selectedEdge.value === trade.id,
      zIndex: highlighted ? 1 : 0,
      markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14, markerUnits: 'userSpaceOnUse' },
      data: { color, width: highlighted ? width + .7 : width, negative, indirect, dim: !!selection.value && !highlighted,
        path: tradePath(source.position, target.position, source.radius, target.radius, pairs.has(`${trade.target}:${trade.source}`)) },
    }
  })
})

const node = computed(() => vertices.value.get(selectedNode.value ?? '')?.node ?? view.value.center)
const edge = computed(() => view.value.edges.find(item => item.id === selectedEdge.value))
const matching = computed(() => props.graph.mappings.find(item => item.industry_code === node.value?.industry_code))
const evidence = computed(() => edge.value ?? node.value)
const paths = computed(() => response.value.paths.filter(path => path.anchor_industry_code === center.value
  && path.hop_count <= hops.value
  && (direction.value === 'both' || path.direction === 'within_industry'
    || path.direction === (direction.value === 'supply' ? 'demand_upstream' : 'supply_downstream'))
  && (edge.value ? path.links.some(link => link.cell === edge.value?.cell)
    : node.value ? path.path_codes.includes(node.value.id) : false)))
const omissions = computed(() => ({
  serverNodes: response.value.total_nodes - response.value.nodes.length,
  serverEdges: response.value.total_edges - response.value.edges.length,
  viewNodes: response.value.nodes.length - view.value.nodes.length,
  viewEdges: response.value.edges.length - view.value.edges.length,
}))

function clear() { selectedNode.value = null; selectedEdge.value = null }
function showNode(id: string) { selectedNode.value = id; selectedEdge.value = null }
function showEdge(id: string) {
  if (!id) { clear(); return }
  selectedEdge.value = id
  selectedNode.value = null
}
function nodeClick(event: NodeMouseEvent) { showNode(event.node.id) }
function edgeClick(event: EdgeMouseEvent) { showEdge(event.edge.id) }
function fit() {
  if (!canvas.value || !view.value.nodes.length) return
  const x = Math.max(52, ...view.value.nodes.map(item => Math.abs(item.position.x) + 52))
  const y = Math.max(64, ...view.value.nodes.map(item => Math.abs(item.position.y) + 62))
  const zoom = Math.max(.27, Math.min(1.14, (canvas.value.clientWidth - 28) / (2 * x), (canvas.value.clientHeight - 18) / (2 * y)))
  void flow.setCenter(0, 0, { zoom })
}
async function toggleFullscreen() {
  if (full.value) { fullscreenDialog.value?.close(); return }
  fullscreenDialog.value?.showModal()
  full.value = true
  await nextTick()
  fullscreenButton.value?.focus()
}
async function closeFullscreen() {
  full.value = false
  await nextTick()
  fullscreenButton.value?.focus()
}
const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(fit) : null
watch(canvas, (current, previous) => {
  if (previous) observer?.unobserve(previous)
  if (current) observer?.observe(current)
})
watch([center, () => props.graph], clear)
watch(view, () => {
  if (selectedNode.value && !vertices.value.has(selectedNode.value)
      || selectedEdge.value && !view.value.edges.some(trade => trade.id === selectedEdge.value)) clear()
  fit()
}, { flush: 'post' })
onUnmounted(() => observer?.disconnect())
</script>

<template>
  <dialog :id="`${instance}-graph-dialog`" ref="fullscreenDialog" class="graph-dialog" aria-label="산업 네트워크 전체 화면" @close="closeFullscreen" />
  <Teleport :to="`#${instance}-graph-dialog`" :disabled="!full">
  <section v-if="view.nodes.length" class="industry-network"
           :class="{ 'industry-compact': compact, 'industry-expanded': expanded }" aria-label="산업 거래 네트워크">
    <p v-if="full && session.active.value?.dataset === 'mock'" class="demo-banner"><strong>DEMO DATA</strong> 합성 사건 검증 세대</p>
    <div v-if="!compact" class="industry-controls">
      <div class="graph-hops" role="group" aria-label="연결 범위">
        <button type="button" class="button" :aria-pressed="hops === 1" @click="hops = 1">1홉</button>
        <button type="button" class="button" :aria-pressed="hops === 2" :disabled="!extended && graph.max_hops < 2" @click="hops = 2">2홉</button>
      </div>
      <label class="graph-direction">거래 방향<select v-model="direction">
        <option value="both">공급·사용 모두</option><option value="supply">중심 산업에 공급</option><option value="use">중심 산업의 생산물 사용</option>
      </select></label>
      <label v-if="centers.length > 1" class="graph-center">중심 산업<select v-model="centerChoice">
        <option value="">기본 · {{ centers[0].industry_name }}</option>
        <option v-for="option in centers" :key="option.id" :value="option.id">{{ option.industry_code }} · {{ option.industry_name }}</option>
      </select></label>
      <button type="button" class="button" :disabled="!selection" @click="clear">선택 초기화</button>
      <button v-if="expanded" ref="fullscreenButton" type="button" class="button graph-fullscreen" @click="toggleFullscreen">{{ full ? '전체 화면 닫기' : '전체 화면' }}</button>
    </div>
    <div class="industry-view">
      <div ref="canvas" class="industry-canvas" data-testid="industry-graph" :data-hops="compact ? 1 : hops">
        <div class="graph-tools" aria-label="그래프 보기 설정">
          <button class="button icon-only" type="button" aria-label="확대" @click="flow.zoomIn()"><Icon name="plus" :size="15" /></button>
          <button class="button icon-only" type="button" aria-label="축소" @click="flow.zoomOut()"><Icon name="minus" :size="15" /></button>
          <button class="button icon-only" type="button" aria-label="화면 맞춤" @click="fit"><Icon name="fit" :size="15" /></button>
        </div>
        <p v-if="!view.edges.length" class="graph-no-trades">이 범위에 표시할 거래가 없습니다.</p>
        <VueFlow :id="instance" :nodes="nodes" :edges="edges" :min-zoom=".27" :max-zoom="3"
                 :nodes-draggable="false" :nodes-connectable="false" :zoom-on-double-click="false" :zoom-on-scroll="false"
                 :delete-key-code="null" @node-click="nodeClick" @edge-click="edgeClick" @pane-click="clear">
          <template #node-industry="{ data }">
            <button type="button" :class="['industry-node', data.kind, { 'is-dimmed': data.dim }]"
                    :data-code="data.code" :data-hop="data.hop" :title="data.name"
                    :aria-label="`${data.code} ${data.name} ${data.label}`" :aria-pressed="selectedNode === data.id" @click.stop="showNode(data.id)">
              <span class="industry-orb" :style="{ '--orb-size': `${data.radius * 2}px` }">{{ data.code }}</span>
              <strong class="industry-name">{{ data.name }}</strong>
              <Handle type="target" :position="Position.Left" />
              <Handle type="source" :position="Position.Right" />
            </button>
          </template>
          <template #edge-trade="{ data, markerEnd }">
            <path :d="data.path" :marker-end="markerEnd" fill="none"
                  :class="['graph-trade', { 'is-negative': data.negative, 'is-indirect': data.indirect, 'is-dimmed': data.dim }]"
                  :stroke="data.color" :stroke-width="data.width" />
            <path class="vue-flow__edge-interaction" :d="data.path" fill="none" stroke="transparent" stroke-width="14" />
          </template>
        </VueFlow>
      </div>
      <aside v-if="!compact" class="graph-detail" aria-label="선택한 산업 또는 거래 근거" aria-live="polite">
        <span class="eyebrow">{{ edge ? '공식 거래 근거' : selectedNode ? '선택 산업' : '중심 산업' }}</span>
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
        <ul v-if="paths.length" class="path-list"><li v-for="path in paths.slice(0, 4)" :key="path.route_id">{{ path.path_codes.join(' → ') }} <small>{{ path.hop_count }}홉 · {{ label(path.direction) }}</small></li></ul>
        <p v-if="paths.length > 4" class="panel-note">{{ paths.length }}개 중 4개 경로 표시</p>
        <p v-if="evidence" class="source-link"><a v-if="externalLink(evidence.source_url)" :href="externalLink(evidence.source_url)" target="_blank" rel="noopener noreferrer">{{ evidence.publisher }} · {{ evidence.sheet }} <Icon name="link" :size="13" /></a></p>
        <label class="select-edge"><span>거래 간선 선택</span><select :value="selectedEdge ?? ''" @change="showEdge(($event.target as HTMLSelectElement).value)">
          <option value="">선택하세요</option><option v-for="trade in view.edges" :value="trade.id" :key="trade.id">{{ trade.source }} → {{ trade.target }} · {{ trade.cell }}</option>
        </select></label>
      </aside>
    </div>
    <div class="graph-footer">
      <div class="graph-legend">
        <span><i class="anchor" /> 중심 산업</span><span><i class="supplier" /> 공급 산업</span>
        <span><i class="consumer" /> 사용 산업</span><span><i class="both" /> 복수 역할</span>
        <span v-if="!compact"><i class="intermediate" /> 2홉 거래</span><span><i class="negative" /> 음수 거래</span>
      </div>
      <p>공급 → 사용 · 산업 {{ view.nodes.length }}/{{ response.total_nodes }}개 · 간선 {{ view.edges.length }}/{{ response.total_edges }}개</p>
      <p v-if="response.truncated" class="warning-text">조회 한도 적용 · 응답에서 산업 {{ omissions.serverNodes }}개, 간선 {{ omissions.serverEdges }}개, 경로 {{ response.total_paths - response.paths.length }}개 제외</p>
      <p v-if="omissions.viewNodes || omissions.viewEdges">현재 {{ compact ? '미리보기' : '중심·범위·방향 또는 표시 한도' }}에서 응답 내 산업 {{ omissions.viewNodes }}개, 간선 {{ omissions.viewEdges }}개 제외</p>
      <p v-if="!compact">선 굵기는 표시 중인 거래 금액의 절댓값을 비교합니다. {{ evidence?.reference_year ?? '기준 연도' }}년 산업연관표의 거래 기록이며 사건의 경제적 영향은 별도 근거가 필요합니다.</p>
    </div>
  </section>
  <div v-else class="data-state compact">현재 사건에 게시된 산업 관계가 없습니다.</div>
  </Teleport>
</template>
