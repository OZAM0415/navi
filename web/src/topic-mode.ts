export function realTopicPreview(): boolean {
  return typeof document !== 'undefined'
    && document.querySelector('meta[name="nabi-topic-preview"][content="real"]') !== null
}

export function topicRuntimeDataset(): 'mock' | 'real' {
  if (realTopicPreview()) return 'real'
  const configured = typeof document !== 'undefined'
    && document.querySelector('meta[name="nabi-topic-dataset"][content="real"]') !== null
  return configured ? 'real' : 'mock'
}

export function topicQueryEnabled(): boolean {
  if (realTopicPreview()) return false
  return topicRuntimeDataset() === 'mock'
    || document.querySelector('meta[name="nabi-topic-query"][content="enabled"]') !== null
}

export function realTopicOperations(): boolean {
  return topicRuntimeDataset() === 'real' && !realTopicPreview()
}

export function singletonTopicCatalog(): boolean {
  return typeof document !== 'undefined' && !realTopicPreview()
    && document.querySelector('meta[name="nabi-topic-catalog"][content="2"]') !== null
}
