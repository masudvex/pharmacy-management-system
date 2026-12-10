<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import api, { errorText, taka } from '../api'
import { useLive } from '../stores/live'

const live = useLive()
const tab = ref('shop') // shop | orders | account
const q = ref('')
const products = ref([])
const cart = ref([]) // {product, quantity}
const note = ref('')
const orders = ref([])
const open = ref(null)
const account = ref(null)
const error = ref('')
const ok = ref('')
const busy = ref(false)

let t = null
async function search() {
  products.value = (await api.get('/portal/products/', { params: { q: q.value || undefined, page_size: 30 } })).data.results
}
watch(q, () => { clearTimeout(t); t = setTimeout(search, 250) })

function add(p) {
  const line = cart.value.find((l) => l.product.id === p.id)
  if (line) line.quantity++
  else cart.value.push({ product: p, quantity: 1 })
}
const total = computed(() => cart.value.reduce((s, l) => s + Number(l.product.wholesale_price) * l.quantity, 0))
const overLimit = computed(() => account.value && Number(account.value.balance) + total.value > Number(account.value.credit_limit))

async function place() {
  error.value = ok.value = ''
  busy.value = true
  try {
    const { data } = await api.post('/portal/orders/', {
      note: note.value, lines: cart.value.map((l) => ({ product: l.product.id, quantity: l.quantity })),
    })
    ok.value = `Order ${data.code} sent. We will confirm it shortly.`
    cart.value = []
    note.value = ''
    loadOrders(); loadAccount()
  } catch (e) { error.value = errorText(e) } finally { busy.value = false }
}

async function loadOrders() { orders.value = (await api.get('/portal/orders/', { params: { page_size: 50 } })).data.results }
async function loadAccount() { account.value = (await api.get('/portal/account/')).data }
async function cancel(o) {
  if (!confirm(`Cancel ${o.code}?`)) return
  try { await api.post(`/portal/orders/${o.id}/cancel/`); loadOrders(); open.value = null } catch (e) { error.value = errorText(e) }
}

const offs = []
onMounted(() => {
  search(); loadOrders(); loadAccount()
  offs.push(live.on('vendor_order.updated', loadOrders), live.on('vendor.payment', loadAccount), live.on('reconnected', () => { loadOrders(); loadAccount() }))
})
onUnmounted(() => offs.forEach((o) => o()))
const day = (d) => (d ? new Date(d).toLocaleDateString() : '')
</script>

<template>
  <div class="row"><h1>{{ account?.vendor.name || 'Vendor portal' }}</h1><span class="spacer" /><span v-if="account" class="badge ok">{{ account.vendor.group }} price list</span></div>
  <div v-if="account" class="grid cols-4" style="margin-bottom: 16px">
    <div class="stat"><div class="label">You owe</div><div class="value">{{ taka(account.balance) }}</div></div>
    <div class="stat"><div class="label">Credit limit</div><div class="value">{{ taka(account.credit_limit) }}</div></div>
    <div class="stat"><div class="label">Available credit</div><div class="value">{{ taka(account.available_credit) }}</div></div>
    <div class="stat"><div class="label">Overdue</div><div class="value" :style="{ color: Number(account.ageing.d1_30) + Number(account.ageing.d31_60) + Number(account.ageing.d60_plus) ? 'var(--bad)' : '' }">{{ taka(Number(account.ageing.d1_30) + Number(account.ageing.d31_60) + Number(account.ageing.d60_plus)) }}</div></div>
  </div>

  <div class="row" style="margin-bottom: 12px">
    <button class="btn" :class="{ light: tab !== 'shop' }" @click="tab = 'shop'">New order</button>
    <button class="btn" :class="{ light: tab !== 'orders' }" @click="tab = 'orders'">My orders</button>
    <button class="btn" :class="{ light: tab !== 'account' }" @click="tab = 'account'">Statement</button>
  </div>
  <div v-if="error" class="error">{{ error }}</div>
  <div v-if="ok" class="success">{{ ok }}</div>

  <div v-if="tab === 'shop'" class="grid pos">
    <div class="panel">
      <input v-model="q" placeholder="Search medicine…" style="width: 100%" />
      <table style="margin-top: 8px">
        <thead><tr><th>Product</th><th class="num">MRP</th><th class="num">Your price</th><th class="num">Available</th><th></th></tr></thead>
        <tbody>
          <tr v-for="p in products" :key="p.id">
            <td><strong>{{ p.name }}</strong> {{ p.strength }}<div class="muted small">{{ p.generic_name }} · {{ p.manufacturer_name }}</div></td>
            <td class="num muted">{{ taka(p.mrp) }}</td>
            <td class="num"><strong>{{ taka(p.wholesale_price) }}</strong></td>
            <td class="num"><span class="badge" :class="p.stock > 0 ? 'ok' : 'bad'">{{ p.stock > 0 ? p.stock : 'Out' }}</span></td>
            <td><button class="btn light small" @click="add(p)">Add</button></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="panel">
      <h2>Your order</h2>
      <p v-if="!cart.length" class="muted">Add products from the list.</p>
      <table v-else>
        <tr v-for="(l, i) in cart" :key="l.product.id">
          <td>{{ l.product.name }} {{ l.product.strength }}</td>
          <td class="num"><input v-model.number="l.quantity" type="number" min="1" class="qty" /></td>
          <td class="num">{{ taka(l.product.wholesale_price * l.quantity) }}</td>
          <td><button class="btn ghost small" @click="cart.splice(i, 1)">✕</button></td>
        </tr>
      </table>
      <div class="totals"><div class="grand"><span>Estimated total</span><span>{{ taka(total) }}</span></div></div>
      <div v-if="overLimit" class="error small">This order is above your credit limit. It will wait for manager approval.</div>
      <label>Note <input v-model="note" placeholder="Delivery instructions" /></label>
      <button class="btn big" style="margin-top: 12px" :disabled="busy || !cart.length" @click="place">Send order</button>
      <p class="muted small">Final invoice is based on what is packed and may differ if an item is short.</p>
    </div>
  </div>

  <div v-if="tab === 'orders'" class="panel">
    <table>
      <thead><tr><th>Order</th><th>Date</th><th>Status</th><th class="num">Amount</th></tr></thead>
      <tbody>
        <tr v-for="o in orders" :key="o.id" class="clickable" @click="open = o">
          <td>{{ o.code }}</td><td>{{ day(o.created_at) }}</td>
          <td><span class="badge" :class="o.status">{{ o.status_label }}</span></td>
          <td class="num">{{ taka(Number(o.total) || o.estimate) }}</td>
        </tr>
        <tr v-if="!orders.length"><td colspan="4" class="muted">No orders yet.</td></tr>
      </tbody>
    </table>
  </div>

  <div v-if="tab === 'account' && account" class="panel">
    <h2>Statement</h2>
    <div class="row small" style="margin-bottom: 8px">
      <span class="badge">Not yet due {{ taka(account.ageing.current) }}</span><span class="badge warn">1–30 days late {{ taka(account.ageing.d1_30) }}</span>
      <span class="badge warn">31–60 {{ taka(account.ageing.d31_60) }}</span><span class="badge bad">60+ {{ taka(account.ageing.d60_plus) }}</span>
    </div>
    <table>
      <thead><tr><th>Date</th><th>Type</th><th>Ref</th><th class="num">Amount</th><th class="num">Balance</th></tr></thead>
      <tbody>
        <tr v-for="e in account.ledger" :key="e.id">
          <td>{{ day(e.created_at) }}</td><td>{{ e.entry_label }}</td><td>{{ e.ref }}</td>
          <td class="num" :style="{ color: Number(e.amount) < 0 ? 'var(--brand)' : '' }">{{ taka(e.amount) }}</td>
          <td class="num">{{ taka(e.balance_after) }}</td>
        </tr>
      </tbody>
    </table>
  </div>

  <div v-if="open" class="modal-bg" @click.self="open = null">
    <div class="modal">
      <div class="row"><h2>{{ open.code }}</h2><span class="badge" :class="open.status">{{ open.status_label }}</span><span class="spacer" />
        <button v-if="open.status === 'PLACED'" class="btn danger small" @click="cancel(open)">Cancel order</button>
        <button class="btn ghost small" @click="open = null">Close</button></div>
      <table>
        <thead><tr><th>Product</th><th class="num">Ordered</th><th class="num">Approved</th><th class="num">Price</th></tr></thead>
        <tr v-for="l in open.lines" :key="l.id">
          <td>{{ l.product_name }}<div v-for="i in l.items" :key="i.id" class="muted small">Batch {{ i.batch_no }} · exp {{ i.expiry_date }} · {{ i.quantity }}</div></td>
          <td class="num">{{ l.qty_requested }}</td><td class="num">{{ l.qty_approved ?? '—' }}</td><td class="num">{{ taka(l.unit_price) }}</td>
        </tr>
      </table>
    </div>
  </div>
</template>
