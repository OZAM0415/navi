import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import { realTopicOperations, realTopicPreview, singletonTopicCatalog } from './topic-mode.ts'
import './style.css'
import './topic.css'

const operational = realTopicOperations()
const revised = singletonTopicCatalog()
const eventRoutes = [
  { path: operational ? '/event-dashboard' : '/', name: 'dashboard', component: () => import('./pages/Dashboard.vue') },
  { path: '/events', name: 'events', component: () => import('./pages/Events.vue') },
  { path: '/events/:eventId', name: 'event', component: () => import('./pages/EventDetail.vue') },
  { path: '/industry', name: 'industry', component: () => import('./pages/Industry.vue') },
  { path: '/search', name: 'search', component: () => import('./pages/Search.vue') },
  { path: '/sources', name: 'sources', component: () => import('./pages/Status.vue'), props: { sourcesPage: true } },
  { path: '/status', name: 'status', component: operational
    ? () => import('./pages/OperationsStatus.vue') : () => import('./pages/Status.vue') },
]

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior(to, from, saved) { return saved ?? (to.path !== from.path ? { top: 0 } : undefined) },
  routes: [
    ...(operational || realTopicPreview() ? [{ path: '/', redirect: '/topics' }] : []),
    ...(realTopicPreview() ? [] : eventRoutes),
    { path: '/topics', name: 'topics', component: revised
      ? () => import('./pages/SingletonTopics.vue') : () => import('./pages/Topics.vue'), meta: { topic: true } },
    ...(revised ? [
      { path: '/topics/confirmed', name: 'confirmed-topics', component: () => import('./pages/Topics.vue'), meta: { topic: true } },
      { path: '/topics/revision/:topicId', name: 'singleton-topic', component: () => import('./pages/SingletonTopicDetail.vue'),
        props: true, meta: { topic: true } },
    ] : []),
    { path: '/topics/candidates', name: 'topic-candidates', component: () => import('./pages/TopicCandidates.vue'), meta: { topic: true } },
    { path: '/topics/search', name: 'topic-search', component: () => import('./pages/TopicSearch.vue'), meta: { topic: true } },
    { path: '/topics/:topicId', name: 'topic-detail', component: () => import('./pages/TopicDetail.vue'), meta: { topic: true } },
    { path: '/pipeline/documents', name: 'pipeline-documents', component: () => import('./pages/PipelineDocuments.vue'), meta: { topic: true } },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: () => import('./pages/NotFound.vue') },
  ],
})

createApp(App).use(router).mount('#app')
