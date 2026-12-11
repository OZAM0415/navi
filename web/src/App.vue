<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import Icon from './components/Icon.vue'
import { session } from './data.ts'
import { operations } from './operations-state.ts'
import { colors, generation, label, time } from './format.ts'
import { realTopicOperations, realTopicPreview } from './topic-mode.ts'

const route = useRoute()
const router = useRouter()
const term = ref('')
const preview = realTopicPreview()
const operational = realTopicOperations()
const isTopic = computed(() => preview || route.meta.topic === true)
const showOperations = computed(() => operational && (isTopic.value || route.name === 'status'))
const showEvent = computed(() => Boolean(route.name) && !isTopic.value && !showOperations.value)
const searchTopic = computed(() => {
  const topic = route.query.topic
  return typeof topic === 'string' ? topic.trim() : ''
})
const refreshMs = Math.max(1_000, Number(import.meta.env.VITE_REFRESH_MS) || 30_000)
let timer: number | undefined
function refreshEvent() { if (showEvent.value) void session.refresh() }
function refresh() {
  refreshEvent()
  if (showOperations.value && !operations.loading.value) void operations.refresh()
}
onMounted(() => { refresh(); timer = window.setInterval(refresh, refreshMs) })
watch(showEvent, refreshEvent)
watch(showOperations, active => { if (active) void operations.refresh(); else operations.dispose() })
onUnmounted(() => { window.clearInterval(timer); operations.dispose() })

const eventLinks = [
  { name: 'dashboard', to: operational ? '/event-dashboard' : '/', icon: 'dashboard', text: operational ? 'Event 대시보드' : '종합 대시보드' },
  { name: 'events', to: '/events', icon: 'events', text: '사건 탐색' },
  { name: 'industry', to: '/industry', icon: 'industry', text: '산업 관계 분석' },
  { name: 'search', to: '/search', icon: 'search', text: '의미 검색' },
  { name: 'sources', to: '/sources', icon: 'sources', text: '데이터 출처' },
]
const topicLink = { name: 'topics', to: '/topics', icon: 'dashboard', text: 'Topic 탐색' }
const documentLink = { name: 'pipeline-documents', to: '/pipeline/documents', icon: 'sources', text: '수집 문서 탐색' }
const statusLink = { name: 'status', to: '/status', icon: 'status', text: '시스템 상태' }
const links = preview ? [topicLink, documentLink] : operational
  ? [topicLink, documentLink, { name: 'topic-candidates', to: '/topics/candidates', icon: 'events', text: 'Topic 후보' }, statusLink, ...eventLinks]
  : [...eventLinks, statusLink, topicLink, documentLink]
const activeLink = (name: string) => route.name === name || name === 'events' && route.name === 'event'
  || name === 'topics' && isTopic.value && route.name !== 'pipeline-documents'
    && (!operational || route.name !== 'topic-candidates')
const active = session.active
const stateText = computed(() => session.blockedDemo.value ? '실제 데이터 없음' : session.statusError.value
  ? '연결 지연' : session.status.value ? label(session.status.value.data_state) : '상태 확인 중')
function search() {
  const q = term.value.trim()
  if (!q) return
  void router.push({ name: 'search', query: { q } })
}
</script>

<template>
  <a class="skip-link" href="#main-content">본문으로 이동</a>
  <div class="app-shell">
    <aside class="sidebar" aria-label="메인 탐색">
      <RouterLink to="/" class="brand" aria-label="불나방 NABI 홈">
        <span class="brand-emblem" aria-hidden="true"><i /><b /><i /></span>
        <span class="brand-type"><strong>NABI<span class="brand-period">.</span></strong><small>불나방</small></span>
      </RouterLink>
      <nav class="navigation" aria-label="페이지">
        <RouterLink v-for="link in links" :key="link.name" :to="link.to" :title="link.text"
                    :aria-current="activeLink(link.name) ? 'page' : undefined" :class="{ 'nav-selected': activeLink(link.name) }">
          <Icon :name="link.icon" :size="19" /><span>{{ link.text }}</span>
        </RouterLink>
      </nav>
      <div class="sidebar-foot">
        <div class="foot-mark"><Icon name="status" :size="17" /></div>
        <span>Industry Intelligence<br /><small>산업 정보 분석</small></span>
      </div>
    </aside>
    <header class="topbar">
      <div v-if="isTopic || showOperations" class="topic-header">
        <RouterLink to="/topics">Topic 탐색</RouterLink>
        <RouterLink to="/topics/candidates">Topic 후보</RouterLink>
        <RouterLink to="/topics/search">Topic 의미 검색</RouterLink>
      </div>
      <form v-else-if="showEvent" class="global-search" role="search" aria-label="통합 의미 검색" @submit.prevent="search">
        <button type="submit" aria-label="검색 실행"><Icon name="search" :size="18" /></button>
        <input v-model="term" maxlength="2000" aria-label="사건 또는 문서 검색" placeholder="사건·문서 의미 검색" />
      </form>
      <div v-if="showEvent" class="header-meta">
        <div class="header-field"><small>분석 기준 · UTC</small><strong>{{ time(active?.analysis_as_of) }}</strong></div>
        <div class="header-field generation-field"><small>Serving 세대</small><strong class="mono" :title="active?.serving_generation">{{ generation(active?.serving_generation) }}</strong></div>
        <RouterLink class="header-state" to="/status" :class="session.statusError.value ? 'warning' : colors(session.status.value?.data_state)"><i class="dot" />{{ stateText }}</RouterLink>
        <button class="button icon-only header-refresh" type="button" aria-label="데이터 갱신" @click="session.refresh()"><Icon name="refresh" :size="16" /></button>
      </div>
    </header>
    <main id="main-content" class="content" tabindex="-1">
      <div v-if="showEvent && active?.dataset === 'mock'" class="demo-banner" role="status"><b>DEMO DATA</b><span>합성 사건 검증 세대입니다. 산업 거래 금액은 게시된 원본 자료의 값을 표시합니다.</span></div>
      <div v-if="showEvent && session.status.value?.data_state === 'previous'" class="generation-warning" role="status"><Icon name="warning" /> 새 세대를 기다리는 동안 이전 정상 데이터를 표시합니다.</div>
      <RouterView v-slot="{ Component }">
        <component :is="Component" v-if="route.name === 'topic-search'" :key="searchTopic" :initial-topic="searchTopic" />
        <component :is="Component" v-else-if="isTopic" :key="route.path" />
        <component :is="Component" v-else />
      </RouterView>
    </main>
  </div>
</template>
