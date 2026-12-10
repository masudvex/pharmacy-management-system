<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import api, { errorText, taka } from '../api'
import { useAuth } from '../stores/auth'
import { useLive } from '../stores/live'
import Receipt from '../components/Receipt.vue'
import { offline, startOffline, refreshCatalogue, searchCatalogue, queueSale, syncQueue, discard, retry, setDiscount } from '../offline'

const auth = useAuth()
const live = useLive()
const branchId = auth.user.branch?.id

const query = ref('')
const results = ref([])
const active = ref(0)
const searchBox = ref(null)
const cart = ref([]) // {product, quantity, rx_checked}
const discount = ref(0)
const method = ref('CASH')
const paid = ref('')
const paymentRef = ref('')
const customerPhone = ref('')
const error = ref('')
const busy = ref(false)
const lastSale = ref(null)
const otherBranches = ref(null)

// --- search (debounced; Enter on a barcode adds straight to the cart) ---
let timer = null
watch(query, (q) => {
  clearTimeout(timer)
  if (!q.trim()) { results.value = []; return }
  timer = setTimeout(async () => {
    try {
      if (!offline.online) throw new Error('offline')
      const { data } = await api.get('/products/', { params: { q, branch: branchId, is_active: true } })
      results.value = data.results
    } catch (e) {
      if (e.response) throw e
      results.value = await searchCatalogue(q) // no internet: search the copy kept in this browser
    }
    active.value = 0
  }, 200)
})

function onKey(e) {
  if (e.key === 'ArrowDown') { active.value = Math.min(active.value + 1, results.value.length - 1); e.preventDefault() }
  if (e.key === 'ArrowUp') { active.value = Math.max(active.value - 1, 0); e.preventDefault() }
  if (e.key === 'Enter' && results.value[active.value]) { add(results.value[active.value]); e.preventDefault() }
}

function add(p) {
  error.value = ''
  if (p.stock <= 0) { error.value = `${p.name} is out of stock here.`; checkOthers(p); return }
  const line = cart.value.find((l) => l.product.id === p.id)
  if (line) {
    if (line.quantity < p.stock) line.quantity++
  } else {
    cart.value.push({ product: p, quantity: 1, rx_checked: false })
  }
  query.value = ''
  results.value = []
  nextTick(() => searchBox.value?.focus())
}

async function checkOthers(p) {
  const { data } = await api.get(`/products/${p.id}/stock/`)
  otherBranches.value = { product: p, rows: data.filter((r) => r.branch_id !== branchId) }
}

function remove(i) { cart.value.splice(i, 1) }

// --- totals ---
const subtotal = computed(() => cart.value.reduce((s, l) => s + Number(l.product.mrp) * l.quantity, 0))
const total = computed(() => Math.max(0, subtotal.value - Number(discount.value || 0)))
const change = computed(() => (method.value === 'CASH' && paid.value !== '' ? Number(paid.value) - total.value : 0))

// --- live stock: another till or a transfer changed our stock ---
const off = live.on('stock.changed', (d) => {
  for (const item of d.items) {
    if (item.branch_id !== branchId) continue
    for (const line of cart.value) {
      if (line.product.id === item.product_id) {
        line.product.stock = item.quantity
        if (line.quantity > item.quantity) line.quantity = item.quantity
      }
    }
    for (const r of results.value) if (r.id === item.product_id) r.stock = item.quantity
  }
})
onUnmounted(off)
let stopOffline = () => {}
let catalogueTimer = null
onMounted(() => {
  searchBox.value?.focus()
  if (!branchId) return
  stopOffline = startOffline(branchId)
  const load = () => offline.online && refreshCatalogue().catch(() => {})
  load()
  catalogueTimer = setInterval(load, 10 * 60 * 1000)
})
onUnmounted(() => { stopOffline(); clearInterval(catalogueTimer) })

const conflicts = computed(() => offline.queue.filter((q) => q.status === 'conflict'))
const waiting = computed(() => offline.queue.filter((q) => q.status === 'waiting'))
const isManager = computed(() => auth.can('BRANCH_MANAGER', 'OWNER', 'MANAGER_HO'))
const fixDiscount = ref({})
const when = (iso) => new Date(iso).toLocaleString()

function offlineReceipt(ref, soldAt, display) {
  return {
    branch_name: auth.user.branch.name, invoice_no: `${ref} (OFFLINE)`, created_at: soldAt, cashier_name: auth.user.full_name || auth.user.username,
    lines: display.items.map((l, i) => ({ id: i, product_name: `${l.product.name} ${l.product.strength || ''}`, batch_no: '-', expiry_date: '-', quantity: l.quantity, unit_price: l.product.mrp, line_total: l.product.mrp * l.quantity })),
    subtotal: display.subtotal, discount_amount: display.discount, total: display.total, paid_amount: display.paid, change_amount: display.change,
    payment_method_label: display.method,
    note: 'Temporary receipt (internet was down). The final invoice number is created when the sale is synced.',
  }
}

async function checkout() {
  error.value = ''
  busy.value = true
  const payload = {
    items: cart.value.filter((l) => l.quantity > 0).map((l) => ({ product: l.product.id, quantity: l.quantity, rx_checked: l.rx_checked })),
    discount_amount: Number(discount.value || 0).toFixed(2),
    payment_method: method.value,
    paid_amount: (method.value === 'CASH' && paid.value !== '' ? Number(paid.value) : total.value).toFixed(2),
    payment_ref: paymentRef.value,
    customer_phone: customerPhone.value,
  }
  const display = {
    items: cart.value.filter((l) => l.quantity > 0).map((l) => ({ product: l.product, quantity: l.quantity })),
    subtotal: subtotal.value, discount: Number(discount.value || 0), total: total.value, paid: Number(payload.paid_amount),
    change: Math.max(0, change.value), method: method.value,
  }
  try {
    let data
    if (!offline.online) {
      const q = queueSale(payload, display)
      data = offlineReceipt(q.ref, q.sold_at, display)
    } else {
      try {
        ;({ data } = await api.post('/sales/', payload))
      } catch (e) {
        if (e.response) throw e // the server answered with a real error: show it
        // The connection dropped during checkout. The sale may or may not have reached the server.
        // Queue it with an id: if it did arrive, syncing returns the same bill instead of making a second one.
        const q = queueSale(payload, display)
        data = offlineReceipt(q.ref, q.sold_at, display)
        syncQueue()
      }
    }
    lastSale.value = data
    cart.value = []
    discount.value = 0
    paid.value = ''
    paymentRef.value = ''
    customerPhone.value = ''
  } catch (e) {
    error.value = errorText(e)
  } finally {
    busy.value = false
    nextTick(() => searchBox.value?.focus())
  }
}
</script>

<template>
  <div v-if="!branchId" class="error">Your login is not linked to a branch, so you cannot bill.</div>
  <template v-else>
  <div v-if="!offline.online" class="error" style="margin-bottom: 10px">
    <strong>No internet.</strong> You can keep billing. Sales are saved on this computer and sent automatically when the internet is back.
    <span v-if="!offline.catalogueCount"> (Product list was never saved on this computer. Open POS once while online.)</span>
    <span v-else class="small"> Product list saved {{ when(offline.catalogueAt) }}, {{ offline.catalogueCount }} products. Stock and prices may be slightly old.</span>
  </div>
  <div v-if="waiting.length" class="panel" style="margin-bottom: 10px">
    <strong>{{ waiting.length }} sale(s) waiting to be sent</strong>
    <span v-if="offline.syncing" class="muted small"> sending…</span>
    <button v-if="offline.online && !offline.syncing" class="btn ghost small" style="margin-left: 10px" @click="syncQueue">Send now</button>
  </div>
  <div v-if="conflicts.length" class="panel" style="margin-bottom: 10px; border-color: var(--bad)">
    <strong style="color: var(--bad)">{{ conflicts.length }} offline sale(s) could not be saved</strong>
    <p class="muted small">The customer already took these goods. A manager must decide: fix and retry, or discard and record the loss.</p>
    <table>
      <tr v-for="q in conflicts" :key="q.uuid">
        <td>{{ q.ref }}<div class="muted small">{{ when(q.sold_at) }}</div></td>
        <td>{{ q.display.items.map((l) => `${l.quantity} × ${l.product.name}`).join(', ') }}<div class="small" style="color: var(--bad)">{{ q.error }}</div></td>
        <td class="num">{{ taka(q.display.total) }}</td>
        <td v-if="isManager" style="white-space: nowrap">
          <input v-model.number="fixDiscount[q.uuid]" type="number" min="0" placeholder="new discount" style="width: 100px" />
          <button class="btn small" @click="fixDiscount[q.uuid] !== undefined ? setDiscount(q.uuid, fixDiscount[q.uuid]) : retry(q.uuid)">Retry</button>
          <button class="btn ghost small" @click="discard(q.uuid)">Discard</button>
        </td>
        <td v-else class="muted small">Ask your manager</td>
      </tr>
    </table>
  </div>
  <div class="grid pos">
    <div class="panel">
      <h2>Find product <span class="muted small">— name, generic, SKU or scan barcode</span></h2>
      <input ref="searchBox" v-model="query" placeholder="Type or scan…" style="width: 100%" @keydown="onKey" />
      <div v-if="results.length" class="search-results">
        <div v-for="(p, i) in results" :key="p.id" class="result" :class="{ active: i === active }" @click="add(p)">
          <div style="flex: 1">
            <strong>{{ p.name }}</strong> {{ p.strength }} <span class="muted small">{{ p.form_label }}</span>
            <div class="muted small">{{ p.generic_name }} · {{ p.manufacturer_name }}</div>
          </div>
          <span v-if="p.is_rx" class="badge warn">Rx</span>
          <div class="num" style="min-width: 90px; text-align: right">
            <div>{{ taka(p.mrp) }}</div>
            <div class="small" :style="{ color: p.stock > 0 ? 'var(--brand)' : 'var(--bad)' }">{{ p.stock }} in stock</div>
          </div>
        </div>
      </div>

      <div v-if="otherBranches" class="panel" style="margin-top: 12px">
        <div class="row"><strong>{{ otherBranches.product.name }} in other branches</strong><span class="spacer" /><button class="btn ghost small" @click="otherBranches = null">Close</button></div>
        <p v-if="!otherBranches.rows.length" class="muted small">Not available in any other branch.</p>
        <table v-else>
          <tr v-for="r in otherBranches.rows" :key="r.branch_id"><td>{{ r.branch__name }}</td><td class="num">{{ r.quantity }}</td></tr>
        </table>
      </div>

      <h2 style="margin-top: 20px">Cart</h2>
      <p v-if="!cart.length" class="muted">Cart is empty.</p>
      <table v-else>
        <thead><tr><th>Item</th><th class="num">Qty</th><th class="num">Price</th><th class="num">Amount</th><th></th></tr></thead>
        <tbody>
          <tr v-for="(l, i) in cart" :key="l.product.id">
            <td>
              {{ l.product.name }} {{ l.product.strength }}
              <div class="muted small">{{ l.product.stock }} available</div>
              <label v-if="l.product.is_rx" class="row small" style="color: var(--warn)"><input v-model="l.rx_checked" type="checkbox" /> Prescription checked</label>
            </td>
            <td class="num"><input v-model.number="l.quantity" class="qty" type="number" min="1" :max="l.product.stock" /></td>
            <td class="num">{{ taka(l.product.mrp) }}</td>
            <td class="num">{{ taka(l.product.mrp * l.quantity) }}</td>
            <td><button class="btn ghost small" @click="remove(i)">✕</button></td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="panel">
      <h2>Payment</h2>
      <div v-if="error" class="error">{{ error }}</div>
      <div class="totals">
        <div><span>Subtotal</span><span>{{ taka(subtotal) }}</span></div>
        <div><span>Discount (৳)</span><input v-model.number="discount" type="number" min="0" style="width: 110px; text-align: right" /></div>
        <div class="grand"><span>Total</span><span>{{ taka(total) }}</span></div>
      </div>
      <div class="grid" style="gap: 10px">
        <label>Payment method
          <select v-model="method">
            <option value="CASH">Cash</option><option value="CARD">Card</option>
            <option value="BKASH">bKash</option><option value="NAGAD">Nagad</option>
          </select>
        </label>
        <label v-if="method === 'CASH'">Cash received <input v-model="paid" type="number" min="0" :placeholder="total.toFixed(2)" /></label>
        <label v-else>Transaction ID <input v-model="paymentRef" required /></label>
        <div v-if="method === 'CASH' && paid !== ''" class="row"><span>Change</span><span class="spacer" /><strong :style="{ color: change < 0 ? 'var(--bad)' : '' }">{{ taka(change) }}</strong></div>
        <label>Customer phone (optional) <input v-model="customerPhone" /></label>
        <button class="btn big" :disabled="busy || !cart.length || change < 0" @click="checkout">{{ busy ? 'Saving…' : `Complete sale · ${taka(total)}` }}</button>
      </div>
    </div>
  </div>

  </template>

  <Receipt v-if="lastSale" :sale="lastSale" @close="lastSale = null" />
</template>
