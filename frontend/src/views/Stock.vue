<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import api, { errorText, taka } from '../api'
import { useAuth } from '../stores/auth'
import { useLive } from '../stores/live'

const auth = useAuth()
const live = useLive()
const tab = ref('stock') // stock | expiring
const branches = ref([])
const branch = ref(auth.user.branch?.id || '')
const q = ref('')
const lowOnly = ref(false)
const rows = ref([])
const page = ref(1)
const count = ref(0)
const expiring = ref([])
const days = ref(90)
const flashed = ref(new Set())
const batches = ref(null) // {product, rows}
const adjust = ref(null) // {stock row, change, reason, note}
const error = ref('')

const canAdjust = auth.can('OWNER', 'MANAGER_HO', 'WAREHOUSE', 'BRANCH_MANAGER')

async function load() {
  if (!branch.value) return
  const params = { branch: branch.value, q: q.value || undefined, low: lowOnly.value ? 1 : undefined, page: page.value }
  const { data } = await api.get('/inventory/stock/', { params })
  rows.value = data.results
  count.value = data.count
}

async function loadExpiring() {
  const params = { days: days.value, branch: branch.value || undefined, page_size: 200 }
  expiring.value = (await api.get('/inventory/expiring/', { params })).data.results
}

async function openBatches(r) {
  const { data } = await api.get('/inventory/batches/', { params: { branch: branch.value, product: r.product_id } })
  batches.value = { product: r, rows: data.results }
}

async function saveAdjust() {
  error.value = ''
  try {
    await api.post('/inventory/adjustments/', {
      branch: branch.value, batch: adjust.value.row.batch,
      change: adjust.value.change, reason: adjust.value.reason, note: adjust.value.note,
    })
    adjust.value = null
    if (batches.value) openBatches(batches.value.product)
  } catch (e) {
    error.value = errorText(e)
  }
}

function expiryClass(d) {
  if (!d) return ''
  const left = (new Date(d) - new Date()) / 864e5
  return left <= 30 ? 'bad' : left <= 90 ? 'warn' : 'ok'
}

// Live: update the quantity in place and flash the row.
const off = live.on('stock.changed', (d) => {
  for (const item of d.items) {
    if (String(item.branch_id) !== String(branch.value)) continue
    const row = rows.value.find((r) => r.product_id === item.product_id)
    if (row) {
      row.quantity = item.quantity
      row.is_low = item.quantity <= row.reorder_level
      flashed.value = new Set([...flashed.value, row.product_id])
      setTimeout(() => { flashed.value.delete(row.product_id); flashed.value = new Set(flashed.value) }, 1300)
    }
  }
})
const offR = live.on('reconnected', load)
onUnmounted(() => { off(); offR() })

let t = null
watch(q, () => { clearTimeout(t); t = setTimeout(() => { page.value = 1; load() }, 250) })
watch([branch, lowOnly], () => { page.value = 1; load(); if (tab.value === 'expiring') loadExpiring() })
watch(page, load)
watch([tab, days], () => tab.value === 'expiring' && loadExpiring())

onMounted(async () => {
  if (auth.isHeadOffice) {
    branches.value = (await api.get('/branches/')).data
    if (!branch.value && branches.value.length) branch.value = branches.value[0].id
  }
  load()
})
</script>

<template>
  <h1>Stock</h1>
  <div class="row" style="margin-bottom: 12px">
    <button class="btn" :class="{ light: tab !== 'stock' }" @click="tab = 'stock'">Stock by product</button>
    <button class="btn" :class="{ light: tab !== 'expiring' }" @click="tab = 'expiring'">Expiring / expired</button>
    <span class="spacer" />
    <select v-if="auth.isHeadOffice" v-model="branch">
      <option v-for="b in branches" :key="b.id" :value="b.id">{{ b.name }}</option>
    </select>
  </div>

  <div v-if="tab === 'stock'" class="panel">
    <div class="row" style="margin-bottom: 12px">
      <input v-model="q" placeholder="Search product…" style="width: 280px" />
      <label class="row"><input v-model="lowOnly" type="checkbox" /> Low stock only</label>
      <span class="spacer" /><span class="muted small">{{ count }} products</span>
    </div>
    <table>
      <thead><tr><th>Product</th><th>Generic</th><th class="num">MRP</th><th class="num">In stock</th><th class="num">Reorder at</th><th>Nearest expiry</th></tr></thead>
      <tbody>
        <tr v-for="r in rows" :key="r.product_id" class="clickable" :class="{ flash: flashed.has(r.product_id) }" @click="openBatches(r)">
          <td><strong>{{ r.name }}</strong> {{ r.strength }} <div class="muted small">{{ r.sku }}</div></td>
          <td class="small">{{ r.generic_name }}</td>
          <td class="num">{{ taka(r.mrp) }}</td>
          <td class="num"><span class="badge" :class="r.is_low ? 'bad' : 'ok'">{{ r.quantity }}</span></td>
          <td class="num muted">{{ r.reorder_level }}</td>
          <td><span v-if="r.nearest_expiry" class="badge" :class="expiryClass(r.nearest_expiry)">{{ r.nearest_expiry }}</span></td>
        </tr>
      </tbody>
    </table>
    <div class="row" style="margin-top: 12px">
      <button class="btn ghost small" :disabled="page === 1" @click="page--">‹ Prev</button>
      <span class="small muted">Page {{ page }} of {{ Math.max(1, Math.ceil(count / 25)) }}</span>
      <button class="btn ghost small" :disabled="page * 25 >= count" @click="page++">Next ›</button>
    </div>
  </div>

  <div v-else class="panel">
    <div class="row" style="margin-bottom: 12px">
      <label class="row">Expiring within
        <select v-model.number="days"><option :value="30">30 days</option><option :value="60">60 days</option><option :value="90">90 days</option><option :value="180">180 days</option></select>
      </label>
    </div>
    <table>
      <thead><tr><th>Branch</th><th>Product</th><th>Batch</th><th>Expiry</th><th class="num">Qty</th><th class="num">Value (MRP)</th></tr></thead>
      <tbody>
        <tr v-for="s in expiring" :key="s.id">
          <td>{{ s.branch_code }}</td><td>{{ s.product_name }}</td><td>{{ s.batch_no }}</td>
          <td><span class="badge" :class="expiryClass(s.expiry_date)">{{ s.expiry_date }}</span></td>
          <td class="num">{{ s.quantity }}</td><td class="num">{{ taka(s.quantity * s.mrp) }}</td>
        </tr>
        <tr v-if="!expiring.length"><td colspan="6" class="muted">Nothing expiring in this window.</td></tr>
      </tbody>
    </table>
  </div>

  <div v-if="batches" class="modal-bg" @click.self="batches = null">
    <div class="modal">
      <div class="row"><h2>{{ batches.product.name }} {{ batches.product.strength }} — batches</h2><span class="spacer" /><button class="btn ghost small" @click="batches = null">Close</button></div>
      <p class="muted small">Sales and transfers always take the batch that expires first.</p>
      <table>
        <thead><tr><th>Batch</th><th>Expiry</th><th class="num">MRP</th><th class="num">Qty</th><th></th></tr></thead>
        <tbody>
          <tr v-for="b in batches.rows" :key="b.id">
            <td>{{ b.batch_no }}</td>
            <td><span class="badge" :class="expiryClass(b.expiry_date)">{{ b.expiry_date }}</span></td>
            <td class="num">{{ taka(b.mrp) }}</td><td class="num">{{ b.quantity }}</td>
            <td><button v-if="canAdjust" class="btn ghost small" @click="adjust = { row: b, change: -1, reason: 'DAMAGED', note: '' }">Adjust</button></td>
          </tr>
        </tbody>
      </table>

      <div v-if="adjust" class="panel" style="margin-top: 12px">
        <h2>Adjust batch {{ adjust.row.batch_no }}</h2>
        <div v-if="error" class="error">{{ error }}</div>
        <div class="row">
          <label>Change (+/−)<input v-model.number="adjust.change" type="number" class="qty" /></label>
          <label>Reason
            <select v-model="adjust.reason">
              <option value="ADJUST_PLUS">Adjustment (+)</option><option value="ADJUST_MINUS">Adjustment (−)</option>
              <option value="DAMAGED">Damaged</option><option value="EXPIRED">Expired write-off</option>
            </select>
          </label>
          <label style="flex: 1">Note (required)<input v-model="adjust.note" /></label>
        </div>
        <div class="row" style="margin-top: 12px"><button class="btn" @click="saveAdjust">Save adjustment</button><button class="btn ghost" @click="adjust = null">Cancel</button></div>
      </div>
    </div>
  </div>
</template>
