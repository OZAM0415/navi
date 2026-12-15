import { ApiError } from './api.ts'
import type { TopicFeatures } from './generated/topic-api.ts'
import { topicRuntimeDataset } from './topic-mode.ts'
import type { TopicReference } from './topic-view.ts'

export type TopicMetadata = TopicReference & { analysis_as_of: string; stale: boolean; features: TopicFeatures }

export function topicMetadata(core: TopicMetadata | null, part: Pick<TopicMetadata, 'stale' | 'features'> | null): TopicMetadata | null {
  if (!core) return null
  return {
    ...core,
    stale: core.stale || part?.stale === true,
    features: { ...core.features, ...part?.features },
  }
}

export const topicDemoAllowed = Boolean(import.meta.env?.DEV || import.meta.env?.VITE_ALLOW_DEMO === 'true')

export function requireTopicAccess() {
  if (topicRuntimeDataset() === 'mock' && !topicDemoAllowed) throw new ApiError('demo_disabled')
}

export function topicSourceLabel(source: string) {
  return source === 'policy-news' ? '정책브리핑 정책뉴스 (policy-news)' : source
}

export function topicFeature(feature: TopicFeatures[keyof TopicFeatures]) {
  if (!feature) return { tone: 'muted', text: '미평가' }
  if (feature.state === 'ready') return { tone: 'success', text: '준비 완료' }
  return { tone: 'warning', text: '사용 불가' }
}

export function matchesLinkedEvent(expectedId: string, expectedCatalog: string,
  response: { catalog_generation: string; data: { event_id: string } },
) {
  return response.data.event_id === expectedId && response.catalog_generation === expectedCatalog
}
