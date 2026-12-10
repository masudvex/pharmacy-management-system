// Offline billing support.
//  - the product list (with this branch's stock) is copied into the browser (IndexedDB) so the cashier can still search
//  - sales made without internet wait in a queue (localStorage) and are sent when the connection is back
//  - every queued sale has a client_uuid, so sending it twice can never bill it twice
import { reactive } from 'vue'
import api, { errorText } from './api'

const DB = 'pharmacy-offline'
const queueKey = (branchId) => `offline-queue-${branchId}`

export const offline = reactive({
  online: navigator.onLine,
  queue: [], // {uuid, ref, sold_at, payload, display, status: 'waiting'|'conflict', error}
  syncing: false,
  catalogueAt: null,
  catalogueCount: 0,
})

let branch = null

function openDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1)
    req.onupgradeneeded = () => req.result.createObjectStore('kv')
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}
async function kv(mode, fn) {
  const db = await openDb()
  return new Promise((resolve, reject) => {
    const tx = db.transaction('kv', mode)
    const out = fn(tx.objectStore('kv'))
    tx.oncomplete = () => resolve(out.result)
    tx.onerror = () => reject(tx.error)
  })
}

function saveQueue() {
  try { localStorage.setItem(queueKey(branch), JSON.stringify(offline.queue)) } catch { /* storage full */ }
}

export function startOffline(branchId) {
  branch = branchId
  try { offline.queue = JSON.parse(localStorage.getItem(queueKey(branch)) || '[]') } catch { offline.queue = [] }
  window.addEventListener('online', () => { offline.online = true; syncQueue() })
  window.addEventListener('offline', () => { offline.online = false })
  kv('readonly', (s) => s.get(`meta-${branch}`)).then((m) => {
    if (m) { offline.catalogueAt = m.at; offline.catalogueCount = m.count }
  }).catch(() => {})
  if (offline.online) syncQueue()
  // a flaky connection may not fire the 'online' event, so also retry every minute
  const t = setInterval(() => offline.online && offline.queue.some((q) => q.status === 'waiting') && syncQueue(), 60000)
  return () => clearInterval(t)
}

// Copy all active products + this branch's stock into the browser. Takes a few seconds for 10k products.
export async function refreshCatalogue() {
  const all = []
  let page = 1
  for (;;) {
    const { data } = await api.get('/products/', { params: { branch: branch, is_active: true, page_size: 500, page } })
    all.push(...data.results)
    if (!data.next) break
    page++
  }
  await kv('readwrite', (s) => { s.put(all, `products-${branch}`); return s.put({ at: new Date().toISOString(), count: all.length }, `meta-${branch}`) })
  offline.catalogueAt = new Date().toISOString()
  offline.catalogueCount = all.length
}

let cache = null
export async function searchCatalogue(q) {
  if (!cache) cache = (await kv('readonly', (s) => s.get(`products-${branch}`))) || []
  const t = q.trim().toLowerCase()
  if (!t) return []
  const hit = cache.filter((p) => p.barcode === q || (p.sku || '').toLowerCase() === t)
  if (hit.length) return hit
  return cache.filter((p) => `${p.name} ${p.generic_name || ''} ${p.sku || ''}`.toLowerCase().includes(t)).slice(0, 25)
}
export function dropCatalogueCache() { cache = null }

// Put a finished sale in the queue. Returns the temporary receipt (what the customer gets on paper).
export function queueSale(payload, display) {
  const stamp = new Date()
  const n = offline.queue.length + 1
  const ref = `OFFLINE-${stamp.toISOString().slice(2, 10).replace(/-/g, '')}-${String(n).padStart(3, '0')}`
  const uuid = crypto.randomUUID()
  const sold_at = stamp.toISOString()
  offline.queue.push({ uuid, ref, sold_at, payload: { ...payload, client_uuid: uuid, sold_at, offline_ref: ref }, display, status: 'waiting', error: '' })
  saveQueue()
  // keep the local stock numbers honest so the same last strip is not sold twice
  if (cache) for (const l of display.items) { const p = cache.find((x) => x.id === l.product.id); if (p) p.stock = Math.max(0, p.stock - l.quantity) }
  return { ref, sold_at }
}

// Send waiting sales one by one, oldest first.
export async function syncQueue() {
  if (offline.syncing) return
  offline.syncing = true
  try {
    for (const item of offline.queue.filter((q) => q.status === 'waiting')) {
      try {
        await api.post('/sales/', item.payload)
        offline.queue = offline.queue.filter((q) => q.uuid !== item.uuid)
      } catch (e) {
        if (!e.response) break // still no connection; try again later
        if (e.response.status >= 500) break // server trouble: it is safe to retry later
        // The server said no (stock gone, discount too high...). A manager has to decide.
        item.status = 'conflict'
        item.error = errorText(e)
      }
      saveQueue()
    }
  } finally {
    saveQueue()
    offline.syncing = false
  }
}

export function discard(uuid) {
  offline.queue = offline.queue.filter((q) => q.uuid !== uuid)
  saveQueue()
}
// A manager can retry after fixing the cause (for example after stock was received).
export function retry(uuid) {
  const q = offline.queue.find((x) => x.uuid === uuid)
  if (q) { q.status = 'waiting'; q.error = ''; saveQueue(); syncQueue() }
}
// Manager lowers the discount to the allowed amount and re-sends.
export function setDiscount(uuid, amount) {
  const q = offline.queue.find((x) => x.uuid === uuid)
  if (q) { q.payload.discount_amount = Number(amount).toFixed(2); retry(uuid) }
}
