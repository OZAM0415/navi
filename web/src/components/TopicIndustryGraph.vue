<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, useId, watch } from 'vue'
import { Handle, MarkerType, Position, VueFlow, useVueFlow, type Edge, type EdgeMouseEvent, type Node } from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import type { TopicIndustryResponse } from '../generated/topic-api.ts'
import { externalLink, number, ratio } from '../format.ts'
import { roleLabels, tradePath, type Direction } from '../industry-layout.ts'
import { topicIndustryLayout, topicMappingLayout } from '../topic-graph-layout.ts'
import { topicSourceLabel } from '../topic-display.ts'
import DataState from './DataState.vue'
import Icon from './Icon.vue'
import TopicStaleNotice from './TopicStaleNotice.vue'

type Hop = 1 | 2
type Trade = TopicIndustryResponse['data']['edges'][number]
type Path = TopicIndustryResponse['data']['paths'][number]
type Selection = { kind: 'mapping' | 'industry' | 'trade' | 'path'; id: string }

const props = defineProps<{ graph?: TopicIndustryResponse; hops: Hop; compact?: boolean; loading?: boolean; error?: string | null; stale?: boolean }>()
const emit = defineEmits<{ changeHops: [hops: Hop]; focusIndustry: [code: string]; retry: [] }>()
const instance = useId()
const dialogId = instance + '-topic-graph'
const flow = useVueFlow({ id: instance })
const shell = ref<HTMLElement | null>(null)
const canvas = ref<HTMLElement | null>(null)
const dialog = ref<HTMLDialogElement | null>(null)
const fullscreenButton = ref<HTMLButtonElement | null>(null)
const hopControls = ref<HTMLElement | null>(null)
const full = ref(false)
const narrow = ref(false)
const reduceMotion = ref(false)
const centerChoice = ref('')
const centerFallback = ref('')
const direction = ref<Direction>('both')
const selection = ref<Selection | null>(null)

const response = computed(() => props.graph?.data)
const topicMap = computed(() => topicMappingLayout(response.value?.mappings ?? [], 6))
const activeHops = computed(() => props.compact || response.value?.max_hops === 1 || props.hops === 1 ? 1 : 2)
const view = computed(() => response.value && topicIndustryLayout(response.value, {
  center: centerChoice.value, direction: direction.value, hops: activeHops.value,
  innerLimit: narrow.value || props.compact ? 6 : 12, outerLimit: props.compact ? 0 : narrow.value ? 6 : 12,
}))
const vertices = computed(() => new Map(view.value?.nodes.map(vertex => [vertex.node.id, vertex])))
const industryNames = computed(() => new Map(response.value?.nodes.map(node => [node.id, node.industry_name])))
const selectedMapping = computed(() => selection.value?.kind === 'mapping'
  ? topicMap.value.items.find(item => item.industry_code === selection.value?.id) : undefined)
const selectedIndustry = computed(() => {
  const item = selectedMapping.value
  if (item) return { id: item.industry_code, industry_code: item.industry_code, industry_name: item.industry_name }
  if (selection.value?.kind === 'industry') return view.value?.relatedNodes.find(node => node.id === selection.value?.id)
  return selection.value ? undefined : view.value?.center
})
const selectedTrade = computed(() => selection.value?.kind === 'trade'
  ? view.value?.relatedEdges.find(edge => edge.id === selection.value?.id) : undefined)
const selectedPath = computed(() => selection.value?.kind === 'path'
  ? view.value?.relatedPaths.find(path => path.route_id === selection.value?.id) : undefined)
const tradesById = computed(() => new Map(response.value?.edges.map(edge => [edge.id, edge])))
const visibleTradeIds = computed(() => new Set(view.value?.edges.map(edge => edge.id)))
const visiblePathIds = computed(() => new Set(view.value?.paths.map(path => path.route_id)))
const pathTrades = computed(() => (selectedPath.value?.edge_ids ?? []).flatMap(id => {
  const trade = tradesById.value.get(id)
  return trade ? [trade] : []
}))
const mapping = computed(() => response.value?.mappings.find(item => item.industry_code === selectedIndustry.value?.id))
const highlightEdges = computed(() => {
  if (selectedTrade.value) return new Set([selectedTrade.value.id])
  if (selectedPath.value) return new Set(selectedPath.value.edge_ids)
  if (selection.value?.kind === 'industry' && selectedIndustry.value) {
    const code = selectedIndustry.value.id
    return new Set(view.value?.edges.filter(edge => edge.source === code || edge.target === code).map(edge => edge.id))
  }
  return new Set<string>()
})
const highlightNodes = computed(() => {
  const ids = new Set<string>()
  if (selection.value?.kind === 'industry') ids.add(selection.value.id)
  for (const id of highlightEdges.value) {
    const edge = tradesById.value.get(id)
    if (edge) { ids.add(edge.source); ids.add(edge.target) }
  }
  return ids
})
const outsideCanvas = computed(() => selectedIndustry.value ? !vertices.value.has(selectedIndustry.value.id)
  : selectedTrade.value ? !visibleTradeIds.value.has(selectedTrade.value.id)
    : selectedPath.value ? !visiblePathIds.value.has(selectedPath.value.route_id) : false)
const matchingPaths = computed(() => view.value?.relatedPaths.filter(path => selectedTrade.value
  ? path.edge_ids.includes(selectedTrade.value.id) : selectedIndustry.value && path.path_codes.includes(selectedIndustry.value.id)) ?? [])
const sourceUrl = computed(() => externalLink(response.value?.provenance.source_url))
const unit = computed(() => response.value?.provenance.unit === 'million_KRW' ? '백만원' : response.value?.provenance.unit)
const priceBasis = computed(() => response.value?.provenance.price_basis === 'producer_price' ? '생산자가격' : response.value?.provenance.price_basis)
const emptyMessage = computed(() => response.value && ({
  inactive: '비활성 주제의 산업 관계는 제공되지 않습니다.',
  no_match: '비교한 산업 프로필 범위에서 연결된 산업이 없습니다.',
  insufficient_evidence: '산업을 연결할 근거가 충분하지 않습니다.',
  mapped: '현재 응답에 표시할 중심 산업이 없습니다.',
})[response.value.status.mapping_status])

const nodes = computed<Node[]>(() => view.value?.nodes.map(({ node, position, radius, role, hop }) => ({
  id: node.id, type: 'industry', position: { x: position.x - 52, y: position.y - radius },
  data: {
    node, radius, role, hop,
    dim: highlightNodes.value.size > 0 && !outsideCanvas.value && !highlightNodes.value.has(node.id) && role !== 'anchor',
  },
  selected: selection.value?.kind === 'industry' && selection.value.id === node.id,
})) ?? [])
const edges = computed<Edge[]>(() => {
  const trades = view.value?.edges ?? []
  const pairs = new Set(trades.map(edge => edge.source + ':' + edge.target))
  const maxAmount = Math.max(1, ...trades.map(edge => Math.abs(edge.amount_million_krw)))
  return trades.map(trade => {
    const source = vertices.value.get(trade.source)!
    const target = vertices.value.get(trade.target)!
    const marked = highlightEdges.value.has(trade.id)
    const indirect = source.hop !== 0 && target.hop !== 0
    const negative = trade.amount_million_krw < 0
    const color = marked ? 'var(--color-primary-hover)' : negative ? 'var(--color-warning)'
      : indirect ? 'var(--topic-orbit-indirect)' : 'var(--topic-orbit-line)'
    const width = 1.15 + 2.4 * Math.sqrt(Math.abs(trade.amount_million_krw) / maxAmount)
    return {
      id: trade.id, source: trade.source, target: trade.target, type: 'trade',
      selected: selectedTrade.value?.id === trade.id, zIndex: marked ? 2 : 0,
      markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14, markerUnits: 'userSpaceOnUse' },
      data: { color, negative, indirect, width: marked ? width + .9 : width,
        dim: !!selection.value && selection.value.kind !== 'mapping' && !outsideCanvas.value && !marked,
        path: tradePath(source.position, target.position, source.radius, target.radius, pairs.has(trade.target + ':' + trade.source)) },
    }
  })
})

function tradeName(trade: Trade) {
  return (industryNames.value.get(trade.source) ?? trade.source) + ' → ' + (industryNames.value.get(trade.target) ?? trade.target)
}

function pathName(path: Path) { return path.path_codes.join(' → ') + ' · ' + path.hop_count + '홉' }

function pathDirection(path: Path) {
  return path.direction === 'demand_upstream' ? '중심 산업에 공급'
    : path.direction === 'supply_downstream' ? '중심 산업의 생산물 사용' : '산업 내 거래'
}

function select(kind: Selection['kind'], id: string) { selection.value = id ? { kind, id } : null }
function selectOption(kind: Selection['kind'], event: Event) { select(kind, (event.target as HTMLSelectElement).value) }
function selectEdge(event: EdgeMouseEvent) { select('trade', event.edge.id) }
function changeCenter(code: string) {
  if (!view.value?.centers.some(node => node.id === code)) return
  centerChoice.value = code
  centerFallback.value = ''
  selection.value = null
  emit('focusIndustry', code)
}

function fit() {
  const vertices = view.value?.nodes
  if (!canvas.value || !vertices?.length || !flow.viewportHelper.value.viewportInitialized) return
  const width = Math.max(52, ...vertices.map(vertex => Math.abs(vertex.position.x) + 55))
  const height = Math.max(67, ...vertices.map(vertex => Math.abs(vertex.position.y) + 67))
  const zoom = Math.max(.27, Math.min(1.12, (canvas.value.clientWidth - 24) / (2 * width), (canvas.value.clientHeight - 22) / (2 * height)))
  void flow.setCenter(0, 0, { zoom, duration: 0 })
}

function zoom(change: 'in' | 'out') {
  const options = { duration: reduceMotion.value ? 0 : 130 }
  if (change === 'in') void flow.zoomIn(options)
  else void flow.zoomOut(options)
}

async function toggleFullscreen() {
  if (full.value) { dialog.value?.close(); return }
  dialog.value?.showModal()
  full.value = true
  await nextTick()
  fullscreenButton.value?.focus()
  fit()
}

async function closeFullscreen() {
  full.value = false
  await nextTick()
  fullscreenButton.value?.focus()
  fit()
}

const canvasSize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(fit)
const narrowMedia = typeof window === 'undefined' ? null : window.matchMedia('(max-width: 768px)')
const motionMedia = typeof window === 'undefined' ? null : window.matchMedia('(prefers-reduced-motion: reduce)')
function updateMedia() {
  narrow.value = narrowMedia?.matches ?? false
  reduceMotion.value = motionMedia?.matches ?? false
}

onMounted(() => {
  updateMedia()
  narrowMedia?.addEventListener('change', updateMedia)
  motionMedia?.addEventListener('change', updateMedia)
})
onUnmounted(() => {
  canvasSize?.disconnect()
  narrowMedia?.removeEventListener('change', updateMedia)
  motionMedia?.removeEventListener('change', updateMedia)
})
watch(canvas, (current, previous) => {
  if (previous) canvasSize?.unobserve(previous)
  if (current) { canvasSize?.observe(current); fit() }
}, { flush: 'post' })
watch(() => props.graph, async graph => {
  const focusWasInside = shell.value?.contains(document.activeElement)
  selection.value = null
  centerFallback.value = ''
  if (graph) {
    const center = view.value?.center
    if (centerChoice.value && centerChoice.value !== center?.id) {
      centerFallback.value = center
        ? `${centerChoice.value} 산업을 현재 응답에서 중심으로 표시할 수 없어 ${center.industry_name} (${center.id})을 중심으로 표시합니다.`
        : `${centerChoice.value} 산업을 현재 응답에서 중심으로 표시할 수 없습니다.`
    }
    centerChoice.value = center?.id ?? ''
    return
  }

  flow.setEdges([])
  flow.setNodes([])
  if (focusWasInside) {
    await nextTick()
    if (document.activeElement === document.body || document.activeElement === dialog.value) {
      hopControls.value?.querySelector<HTMLButtonElement>('button[aria-pressed="true"]')?.focus()
    }
  }
}, { immediate: true })
watch(view, () => {
  if (selection.value && !selectedIndustry.value && !selectedTrade.value && !selectedPath.value) selection.value = null
  fit()
}, { flush: 'post' })
</script>

<template>
  <dialog :id="dialogId" ref="dialog" class="graph-dialog topic-graph-dialog" aria-label="주제 산업 관계 전체 화면" @close="closeFullscreen" />
  <Teleport :to="'#' + dialogId" :disabled="!full" defer>
    <section ref="shell" class="topic-graph" :class="{ 'topic-graph--compact': compact }" aria-label="산업 거래 네트워크">
      <p v-if="full" class="demo-banner"><strong>DEMO DATA</strong> 합성 주제 검증 세대</p>
      <TopicStaleNotice v-if="full && stale" />
      <div v-if="!compact && view?.center && topicMap.items.length" class="topic-map" data-testid="topic-industry-mapping">
        <div class="topic-map-controls">
          <h3>Topic 산업 매핑</h3>
          <label>산업 매핑 근거<select :value="selectedMapping?.industry_code ?? ''" @change="selectOption('mapping', $event)">
            <option value="">매핑 산업을 선택하세요</option>
            <option v-for="item in topicMap.items" :key="item.industry_code" :value="item.industry_code">
              {{ item.industry_name }} · {{ item.industry_code }} · 관련성 {{ ratio(item.relevance_score) }}
            </option>
          </select></label>
          <p v-if="topicMap.spokes.length < topicMap.items.length" class="topic-graph-note">
            매핑 {{ topicMap.items.length }}개 중 {{ topicMap.spokes.length }}개 시각화
          </p>
        </div>
        <div class="topic-map-canvas">
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            <line v-for="{ mapping: item, position } in topicMap.spokes" :key="item.industry_code"
                  x1="50" y1="50" :x2="position.x" :y2="position.y" vector-effect="non-scaling-stroke"
                  :class="{ 'is-marked': selectedMapping?.industry_code === item.industry_code }" />
          </svg>
          <span class="topic-map-center">Topic</span>
          <button v-for="{ mapping: item, position } in topicMap.spokes" :key="item.industry_code"
                  class="topic-map-industry" type="button" :style="{ left: position.x + '%', top: position.y + '%' }"
                  :aria-pressed="selectedMapping?.industry_code === item.industry_code"
                  :aria-label="item.industry_name + ' ' + item.industry_code + ', Topic 관련성 ' + ratio(item.relevance_score)"
                  @click="select('mapping', item.industry_code)">
            {{ item.industry_code }}
            <span>{{ item.industry_name }}</span>
          </button>
        </div>
      </div>
      <div v-if="!compact" class="topic-graph-controls">
        <div ref="hopControls" class="topic-graph-hops" role="group" aria-label="연결 범위">
          <button v-for="hop in ([1, 2] as const)" :key="hop" type="button" class="button" :aria-pressed="hops === hop"
                  @click="emit('changeHops', hop)">{{ hop }}홉</button>
        </div>
        <label>거래 방향<select v-model="direction">
          <option value="both">공급·사용 모두</option>
          <option value="supply">중심 산업에 공급</option>
          <option value="use">중심 산업의 생산물 사용</option>
        </select></label>
        <label v-if="view?.center && view.centers.length > 1">중심 산업<select :value="view.center.id" @change="changeCenter(($event.target as HTMLSelectElement).value)">
          <option v-for="option in view.centers" :key="option.id" :value="option.id">{{ option.industry_name }} · {{ option.id }}</option>
        </select></label>
        <button type="button" class="button" :disabled="!selection" @click="selection = null">선택 초기화</button>
        <button ref="fullscreenButton" type="button" class="button topic-graph-fullscreen" @click="toggleFullscreen">
          {{ full ? '전체 화면 닫기' : '전체 화면' }}
        </button>
      </div>
      <p :class="{ 'topic-graph-note': centerFallback }" :data-testid="centerFallback ? 'topic-industry-center-fallback' : undefined"
         role="status">{{ centerFallback }}</p>
      <p v-if="loading" class="topic-graph-note" data-testid="topic-industry-pending" role="status">{{ hops }}홉 산업 거래를 불러오는 중입니다.</p>
      <DataState v-else-if="error" :error="error" @retry="emit('retry')" />
      <p v-else-if="response && !view?.center" class="data-state compact" data-testid="topic-industry-empty" role="status">{{ emptyMessage }}</p>
      <div v-if="response && view?.center" class="topic-graph-body">
        <div ref="canvas" class="topic-graph-canvas" data-testid="topic-industry-graph" :data-hops="activeHops" :aria-busy="loading || undefined">
          <div class="topic-graph-tools" role="group" aria-label="그래프 보기 설정">
            <button class="button icon-only" type="button" aria-label="그래프 확대" @click="zoom('in')"><Icon name="plus" :size="16" /></button>
            <button class="button icon-only" type="button" aria-label="그래프 축소" @click="zoom('out')"><Icon name="minus" :size="16" /></button>
            <button class="button icon-only" type="button" aria-label="그래프 화면 맞춤" @click="fit"><Icon name="fit" :size="16" /></button>
          </div>
          <p v-if="!view.edges.length" class="topic-graph-no-trades">이 범위에 표시할 거래가 없습니다.</p>
          <VueFlow :id="instance" :nodes="nodes" :edges="edges" :min-zoom=".27" :max-zoom="3"
                   :nodes-draggable="false" :nodes-connectable="false" :zoom-on-double-click="false" :zoom-on-scroll="false"
                   :delete-key-code="null" @init="fit" @edge-click="selectEdge" @pane-click="selection = null">
            <template #node-industry="{ data }">
              <button type="button" :class="['topic-graph-node', data.role, { 'is-dimmed': data.dim }]"
                      :style="{ '--topic-orb-size': data.radius * 2 + 'px' }"
                      :data-code="data.node.id" :data-hop="data.hop" :title="data.node.industry_name"
                      :aria-label="data.node.industry_name + ' ' + data.node.id + ' ' + roleLabels[data.role as keyof typeof roleLabels]"
                      :aria-pressed="selection?.kind === 'industry' && selection.id === data.node.id" @click.stop="select('industry', data.node.id)">
                <template v-if="data.hop === 0">
                  <span v-for="orbit in [view.innerRadius, view.outerRadius].filter(Boolean)" :key="orbit"
                        class="topic-graph-orbit" :style="{ '--topic-orbit-size': orbit * 2 + 'px' }" aria-hidden="true" />
                </template>
                <span class="topic-graph-orb">{{ data.node.id }}</span>
                <span class="topic-graph-industry-name">{{ data.node.industry_name }}</span>
                <Handle type="target" :position="Position.Left" />
                <Handle type="source" :position="Position.Right" />
              </button>
            </template>
            <template #edge-trade="{ data, markerEnd }">
              <path :d="data.path" :marker-end="markerEnd" fill="none"
                    :class="['topic-graph-trade', { 'is-negative': data.negative, 'is-indirect': data.indirect, 'is-dimmed': data.dim }]"
                    :stroke="data.color" :stroke-width="data.width" />
              <path class="vue-flow__edge-interaction" :d="data.path" fill="none" stroke="transparent" stroke-width="14" />
            </template>
          </VueFlow>
        </div>
        <aside v-if="!compact" class="topic-graph-details" aria-label="산업 및 거래 근거" data-testid="topic-industry-evidence">
          <div class="topic-graph-selection" aria-live="polite">
            <template v-if="selectedTrade">
              <p class="eyebrow">공식 거래 근거</p>
              <h3>{{ tradeName(selectedTrade) }}</h3>
              <dl class="definition-grid">
                <div><dt>공급 → 사용</dt><dd>{{ selectedTrade.supplier_code }} → {{ selectedTrade.using_code }}</dd></div>
                <div><dt>원본 셀</dt><dd class="mono">{{ selectedTrade.cell }}</dd></div>
                <div><dt>공식 거래액</dt><dd class="mono">{{ number(selectedTrade.amount_million_krw) }} {{ unit }}</dd></div>
              </dl>
            </template>
            <template v-else-if="selectedPath">
              <p class="eyebrow">게시된 거래 경로</p>
              <h3>{{ pathName(selectedPath) }}</h3>
              <p class="topic-graph-note">{{ pathDirection(selectedPath) }}</p>
              <ol class="topic-graph-path-trades">
                <li v-for="trade in pathTrades" :key="trade.id">
                  <strong>{{ tradeName(trade) }}</strong>
                  <span>{{ trade.cell }} · {{ number(trade.amount_million_krw) }} {{ unit }}</span>
                </li>
              </ol>
            </template>
            <template v-else-if="selectedIndustry">
              <p class="eyebrow">{{ selectedMapping ? 'Topic 산업 매핑' : selection ? '선택 산업' : '중심 산업' }}</p>
              <h3>{{ selectedIndustry.industry_name }}</h3>
              <dl class="definition-grid">
                <div><dt>산업 코드</dt><dd>{{ selectedIndustry.industry_code }}</dd></div>
                <div v-if="mapping"><dt>주제 산업 관련성</dt><dd>{{ ratio(mapping.relevance_score) }}</dd></div>
              </dl>
              <template v-if="mapping">
                <h4>의미 매핑 근거</h4>
                <ul v-if="mapping.evidence.length" class="topic-graph-evidence-list">
                  <li v-for="evidence in mapping.evidence" :key="evidence.source + ':' + evidence.doc_id + ':' + evidence.revision_id">
                    <strong>{{ topicSourceLabel(evidence.source) }} · 관련성 {{ ratio(evidence.document_relevance_score) }}</strong>
                    <span class="mono">문서 {{ evidence.doc_id }}</span>
                    <span class="mono">리비전 {{ evidence.revision_id }}</span>
                  </li>
                </ul>
                <p v-else class="topic-graph-note">표시 가능한 매핑 근거 문서가 없습니다.</p>
              </template>
            </template>
            <p v-if="outsideCanvas" class="topic-graph-note">이 항목은 현재 거래 그래프의 표시 범위에 포함되지 않습니다.</p>
          </div>
          <button v-if="mapping && selectedIndustry && selectedIndustry.id !== view.center.id && view.centers.some(node => node.id === selectedIndustry?.id)"
                  type="button" class="button topic-graph-reroot" @click="changeCenter(selectedIndustry.id)">중심으로 보기</button>
          <p class="topic-graph-provenance">
            <a v-if="sourceUrl" :href="sourceUrl" target="_blank" rel="noopener noreferrer">{{ response.provenance.publisher }} · {{ response.provenance.sheet }} <Icon name="link" :size="13" /></a>
            <span v-else>{{ response.provenance.publisher }} · {{ response.provenance.sheet }}</span>
            <span>{{ response.provenance.reference_year }}년 · {{ priceBasis }} · {{ unit }}</span>
          </p>
          <div v-if="matchingPaths.length" class="topic-graph-matching-paths">
            <h4>연결 경로</h4>
            <button v-for="path in matchingPaths.slice(0, 3)" :key="path.route_id" class="button" type="button" @click="select('path', path.route_id)">
              {{ pathName(path) }}
            </button>
          </div>
          <details class="topic-graph-choices">
            <summary>산업·거래·경로 목록</summary>
            <label>산업 선택<select :value="selection?.kind === 'industry' ? selection.id : ''" @change="selectOption('industry', $event)">
              <option value="">산업을 선택하세요</option>
              <option v-for="item in view.relatedNodes" :key="item.id" :value="item.id">{{ item.industry_name }} · {{ item.id }}</option>
            </select></label>
            <label>거래 선택<select :disabled="!view.relatedEdges.length" :value="selection?.kind === 'trade' ? selection.id : ''" @change="selectOption('trade', $event)">
              <option value="">거래를 선택하세요</option>
              <option v-for="trade in view.relatedEdges" :key="trade.id" :value="trade.id">
                {{ trade.source }} → {{ trade.target }} · {{ trade.cell }} · {{ number(trade.amount_million_krw) }} {{ unit }}
              </option>
            </select></label>
            <label>경로 선택<select :disabled="!view.relatedPaths.length" :value="selection?.kind === 'path' ? selection.id : ''" @change="selectOption('path', $event)">
              <option value="">경로를 선택하세요</option>
              <option v-for="path in view.relatedPaths" :key="path.route_id" :value="path.route_id">{{ pathName(path) }} · {{ pathDirection(path) }}</option>
            </select></label>
          </details>
        </aside>
      </div>
      <footer v-if="response && view?.center" class="topic-graph-footer">
        <ul class="topic-graph-legend" aria-label="그래프 범례">
          <li><i class="anchor" /> 중심 산업</li><li><i class="supplier" /> 공급 산업</li>
          <li><i class="consumer" /> 사용 산업</li><li><i class="both" /> 공급·사용 산업</li>
          <li v-if="activeHops === 2"><i class="indirect" /> 2홉 거래</li><li><i class="negative" /> 음수 거래</li>
        </ul>
        <p>그래프 표시 · 산업 {{ number(view.nodes.length) }}개 · 거래 {{ number(view.edges.length) }}개 · 경로 {{ number(view.paths.length) }}개</p>
        <p v-if="response.truncated" class="warning-text">조회 한도 적용 · 응답에서 산업 {{ number(response.total_nodes - response.nodes.length) }}개,
          거래 {{ number(response.total_edges - response.edges.length) }}개, 경로 {{ number(response.total_paths - response.paths.length) }}개 제외</p>
        <p v-if="view.nodes.length < response.nodes.length || view.edges.length < response.edges.length || view.paths.length < response.paths.length">
          현재 중심·방향·표시 한도에서 응답 내 산업 {{ number(response.nodes.length - view.nodes.length) }}개,
          거래 {{ number(response.edges.length - view.edges.length) }}개, 경로 {{ number(response.paths.length - view.paths.length) }}개 제외
        </p>
        <p v-if="activeHops === 2 && !view.relatedPaths.some(path => path.hop_count === 2)">현재 중심·방향에 반환된 2홉 경로가 없습니다.</p>
        <p>화살표는 공급 → 사용을, 선 굵기는 표시된 공식 거래액의 절댓값을 나타냅니다.</p>
      </footer>
    </section>
  </Teleport>
</template>

<style scoped>
.topic-graph {
  --topic-orbit-line: #839bb8;
  --topic-orbit-indirect: #69a9a7;
  --topic-orbit-both: #54d8c5;
  min-width: 0;
}
.topic-map {
  display: grid;
  grid-template-columns: minmax(190px, 1fr) minmax(235px, 1.65fr);
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: 9px 12px;
  background: #101a2a;
}
.topic-map-controls { display: grid; gap: 7px; min-width: 0; }
.topic-map-controls select { min-height: 44px; margin-top: 4px; }
.topic-map-canvas { position: relative; height: 152px; }
.topic-map-canvas svg { position: absolute; width: 100%; height: 100%; pointer-events: none; }
.topic-map-canvas line { stroke: #6885a7; stroke-width: 1.5; }
.topic-map-canvas line.is-marked { stroke: var(--color-primary-hover); stroke-width: 2.5; }
.topic-map-center, .topic-map-industry {
  position: absolute;
  transform: translate(-50%, -50%);
  display: grid;
  place-items: center;
  aspect-ratio: 1;
  border-radius: 50%;
  font-weight: 700;
}
.topic-map-center {
  top: 50%;
  left: 50%;
  width: 56px;
  border: 1.5px solid var(--color-primary-hover);
  background: #392419;
  box-shadow: 0 0 18px #f973162c;
}
.topic-map-industry {
  width: 44px;
  border: 1.5px solid #7ca3cc;
  padding: 0;
  background: #182842;
  font-size: 12px;
}
.topic-map-industry:is(:hover, [aria-pressed="true"]) {
  border-color: var(--color-primary-hover);
  box-shadow: 0 0 0 3px #f9731659;
}
.topic-map-industry span {
  position: absolute;
  top: calc(100% + 3px);
  left: 50%;
  width: max-content;
  max-width: 104px;
  transform: translateX(-50%);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
}
.topic-graph-controls { display: flex; align-items: end; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
.topic-graph-controls label { min-width: 0; }
.topic-graph-controls select { width: auto; max-width: 100%; }
.topic-graph-controls .button, .topic-graph-controls select, .topic-graph-choices select { min-height: 44px; }
.topic-graph-fullscreen { margin-inline-start: auto; }
.topic-graph-hops { display: flex; gap: 4px; }
.topic-graph-hops .button { min-width: 44px; }
.topic-graph-hops .button[aria-pressed="true"] {
  color: var(--color-primary-hover);
  border-color: var(--color-primary);
  background: #f9731617;
}
.topic-graph-body { display: grid; grid-template-columns: minmax(0, 2.65fr) minmax(238px, 1fr); gap: 14px; }
.topic-graph--compact .topic-graph-body { grid-template-columns: minmax(0, 1fr); }
.topic-graph-canvas {
  position: relative;
  height: clamp(440px, 53vh, 560px);
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background:
    radial-gradient(ellipse at 50% 48%, #1b2538 0, #101a2a 43%, #0b1321 82%);
}
.topic-graph--compact .topic-graph-canvas { height: 245px; }
.topic-graph-dialog .topic-graph-canvas { height: max(440px, calc(100dvh - 205px)); }
.topic-graph-canvas :deep(.vue-flow) { width: 100%; height: 100%; }
.topic-graph-canvas :deep(.vue-flow__edge) { cursor: pointer; }
.topic-graph-tools { display: grid; gap: 4px; position: absolute; z-index: 5; inset: 8px auto auto 8px; }
.topic-graph-tools .icon-only { min-width: 44px; min-height: 44px; }
.topic-graph-no-trades {
  position: absolute;
  z-index: 2;
  inset: 12px 12px auto 58px;
  color: var(--color-text-secondary);
  text-align: center;
  pointer-events: none;
}
.topic-graph-node {
  --topic-orb-color: var(--color-info);
  display: grid;
  position: relative;
  width: 104px;
  justify-items: center;
  gap: 5px;
  border: 0;
  padding: 0;
  background: transparent;
  color: var(--color-text);
  line-height: 1.25;
}
.topic-graph-node.anchor { --topic-orb-color: var(--color-primary-hover); }
.topic-graph-node.consumer { --topic-orb-color: var(--color-purple); }
.topic-graph-node.both { --topic-orb-color: var(--topic-orbit-both); }
.topic-graph-orb {
  display: grid;
  position: relative;
  place-items: center;
  width: var(--topic-orb-size);
  aspect-ratio: 1;
  border: 1.5px solid var(--topic-orb-color);
  border-radius: 50%;
  background: radial-gradient(circle at 35% 27%, color-mix(in srgb, var(--topic-orb-color) 29%, #14243a), #101a2a 88%);
  font-size: 13px;
  font-weight: 700;
  transition: box-shadow 130ms ease;
}
.topic-graph-node.anchor .topic-graph-orb {
  border-width: 2px;
  box-shadow: 0 0 0 5px #f9731628, 0 0 26px #f9731652;
  font-size: 17px;
}
.topic-graph-node[data-hop="2"] .topic-graph-orb { border-style: dashed; }
.topic-graph-node:is(:hover, :focus-visible, [aria-pressed="true"]) .topic-graph-orb {
  box-shadow: 0 0 0 4px #fb923c65, 0 0 19px #f9731658;
}
.topic-graph-node.is-dimmed:focus-visible { opacity: 1; }
.topic-graph-orbit {
  position: absolute;
  top: calc(var(--topic-orb-size) / 2);
  left: 50%;
  width: var(--topic-orbit-size);
  aspect-ratio: 1;
  transform: translate(-50%, -50%);
  border: 1px solid #607a9630;
  border-radius: 50%;
  pointer-events: none;
}
.topic-graph-orbit + .topic-graph-orbit { border-style: dashed; }
.topic-graph-industry-name {
  display: -webkit-box;
  position: relative;
  max-width: 96px;
  overflow: hidden;
  padding-inline: 2px;
  border-radius: 3px;
  background: #101827ed;
  color: var(--color-text);
  font-size: 12px;
  font-weight: 650;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.topic-graph-node.anchor .topic-graph-industry-name { font-size: 13px; font-weight: 750; }
.topic-graph-node :deep(.vue-flow__handle) { opacity: 0; pointer-events: none; top: calc(var(--topic-orb-size) / 2); }
.topic-graph-node.is-dimmed, .topic-graph-trade.is-dimmed { opacity: .27; }
.topic-graph-trade.is-indirect { stroke-dasharray: 5 4; }
.topic-graph-trade.is-negative { stroke-dasharray: 8 4 2 4; }
.topic-graph-details {
  display: grid;
  align-content: start;
  gap: 12px;
  min-width: 0;
  padding: 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: #121d2d;
}
.topic-graph-selection h3 { margin: 4px 0 8px; }
.topic-graph-selection h4 { margin: 10px 0 4px; }
.topic-graph-details h4 { font-size: 12px; }
.topic-graph-note, .topic-graph-provenance, .topic-graph-footer { color: var(--color-text-secondary); font-size: 12px; }
.topic-graph-note { margin-block: 4px; }
.topic-graph-provenance { display: grid; gap: 4px; overflow-wrap: anywhere; }
.topic-graph-provenance svg { vertical-align: middle; }
.topic-graph-evidence-list, .topic-graph-path-trades {
  display: grid;
  gap: 5px;
  padding: 0;
  list-style: none;
}
.topic-graph-evidence-list li, .topic-graph-path-trades li {
  display: grid;
  min-width: 0;
  gap: 3px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  padding: 7px;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.topic-graph-evidence-list span, .topic-graph-path-trades span { color: var(--color-text-secondary); }
.topic-graph-reroot { justify-self: start; min-height: 44px; }
.topic-graph-matching-paths { display: grid; gap: 4px; justify-items: start; }
.topic-graph-matching-paths .button { min-height: 44px; text-align: left; white-space: normal; }
.topic-graph-choices { border-top: 1px solid var(--color-border); padding-top: 5px; }
.topic-graph-choices summary { display: list-item; padding: 12px 0; cursor: pointer; font-weight: 650; }
.topic-graph-choices label { margin: 0 0 8px; }
.topic-graph-choices select { margin-top: 4px; }
.topic-graph-footer { display: grid; gap: 4px; margin-top: 10px; }
.topic-graph-legend { display: flex; flex-wrap: wrap; gap: 6px 12px; padding: 0; list-style: none; }
.topic-graph-legend li { display: inline-flex; align-items: center; gap: 5px; }
.topic-graph-legend i { width: 8px; height: 8px; border-radius: 50%; background: var(--topic-orbit-both); }
.topic-graph-legend .anchor { background: var(--color-primary); }
.topic-graph-legend .supplier { background: var(--color-info); }
.topic-graph-legend .consumer { background: var(--color-purple); }
.topic-graph-legend :is(.indirect, .negative) {
  border-top: 2px dashed var(--topic-orbit-indirect);
  border-radius: 0;
  width: 15px;
  height: 0;
  background: transparent;
}
.topic-graph-legend .negative { border-color: var(--color-warning); }
@media (max-width: 768px) {
  .topic-map { grid-template-columns: minmax(0, 1fr); gap: 3px; }
  .topic-map-industry span { max-width: 74px; }
  .topic-graph-body { grid-template-columns: minmax(0, 1fr); }
  .topic-graph-canvas { height: 370px; }
  .topic-graph--compact .topic-graph-canvas { height: 230px; }
  .topic-graph-dialog .topic-graph-canvas { height: max(350px, calc(100dvh - 245px)); }
  .topic-graph-fullscreen { margin-inline-start: 0; }
  .topic-graph-canvas[data-hops="2"] .topic-graph-node:not(.anchor, [aria-pressed="true"], :focus-visible) .topic-graph-industry-name { visibility: hidden; }
}
@media (prefers-reduced-motion: reduce) {
  .topic-graph-orb { transition: none; }
}
</style>
