import assert from 'node:assert/strict'
import { readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

const [origin, output] = process.argv.slice(2)
const debug = process.env.NABI_CHROME_DEBUG_URL
const before = JSON.parse(await readFile(join(output, 'one-http.json'), 'utf8'))
const detail = `${origin}/events/${before.event_id}`
const tab = await fetch(`${debug}/json/new?about:blank`, { method: 'PUT' }).then(response => response.json())
const socket = new WebSocket(tab.webSocketDebuggerUrl)
const requests = new Map()
const errors = []
let serial = 0
await new Promise((resolve, reject) => {
  socket.addEventListener('open', resolve, { once: true })
  socket.addEventListener('error', reject, { once: true })
})
socket.addEventListener('message', ({ data }) => {
  const message = JSON.parse(data)
  if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails.text)
  const request = requests.get(message.id)
  if (!request) return
  requests.delete(message.id)
  if (message.error) request.reject(Error(message.error.message))
  else request.resolve(message.result)
})
function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    requests.set(++serial, { resolve, reject })
    socket.send(JSON.stringify({ id: serial, method, params }))
  })
}
async function evaluate(expression) {
  const result = await send('Runtime.evaluate', { expression, returnByValue: true })
  if (result.exceptionDetails) throw Error(result.exceptionDetails.text)
  return result.result.value
}
async function observe() {
  return evaluate(`({
    origin: performance.timeOrigin,
    pathname: location.pathname,
    demo: Boolean(document.querySelector('.demo-banner')),
    chart: Boolean(document.querySelector('canvas')),
    graph: Boolean(document.querySelector('.vue-flow__node')),
    generation: document.querySelector('.generation-field strong')?.title,
    evidenceCount: document.querySelectorAll('.evidence-list li').length,
    noOverflow: document.documentElement.scrollWidth <= innerWidth,
  })`)
}
async function until(predicate, seconds) {
  const deadline = Date.now() + seconds * 1000
  let state
  while (Date.now() < deadline) {
    state = await observe()
    if (predicate(state)) return state
    await delay(250)
  }
  throw Error(`Vue state did not converge: ${JSON.stringify(state)}`)
}
async function capture(name) {
  const snapshot = await send('Page.captureScreenshot', { fromSurface: true, format: 'png' })
  await writeFile(join(output, name + '.png'), Buffer.from(snapshot.data, 'base64'))
}
try {
  await send('Page.enable')
  await send('Runtime.enable')
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
  await send('Page.navigate', { url: detail })
  const ready = state => state.demo && state.chart && state.graph && state.noOverflow
  const initial = await until(state => ready(state) && state.generation === before.serving_generation && state.evidenceCount === 2, 20)
  await capture('vue-initial')
  const changed = await until(state => ready(state) && state.generation !== initial.generation && state.evidenceCount === 3, 360)
  assert.equal(initial.origin, changed.origin, 'The same Vue page updates without navigation')
  assert.equal(initial.pathname, changed.pathname)
  let state
  for (let attempt = 0; attempt < 20; attempt++) {
    try { state = JSON.parse(await readFile(join(output, 'two-http.json'), 'utf8')); break }
    catch (error) {
      if (error.code !== 'ENOENT') throw error
      await delay(250)
    }
  }
  assert.ok(state, 'The new browser generation must also have a checked API response')
  assert.equal(changed.generation, state.serving_generation)
  await capture('vue-incremental')
  assert.deepEqual(errors, [])
  const evidence = { initial, changed }
  await writeFile(join(output, 'vue-generations.json'), JSON.stringify(evidence, null, 2) + '\n')
  console.log(JSON.stringify({ browser: 'same-page-refresh', ...evidence }))
} finally {
  socket.close()
  await fetch(`${debug}/json/close/${tab.id}`).catch(() => {})
}
