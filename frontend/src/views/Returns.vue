<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import api, { errorText, taka } from '../api'
import { useAuth } from '../stores/auth'
import { useLive } from '../stores/live'

const auth = useAuth()
const live = useLive()
const canHandle = auth.can('OWNER', 'MANAGER_HO', 'BRANCH_MANAGER')
const canRefund = auth.can('OWNER', 'MANAGER_HO', 'ACCOUNTANT')
const tab = ref(canHandle ? 'returns' : 'refunds')
const status = ref('')
const rows = ref([])
const current = ref(null)
const cond = ref({})
const toWallet = ref(false)
const refunds = ref([])
const showDone = ref(false)
const error = ref('')
const busy = ref(false)

// start a return from an invoice / order number
const nu = ref(null) // {source, ref, info, qty, reason}

async function load() {
  rows.value = (await api.get('/returns/', { params: { status: status.value || undefined, page_size: 100 } })).data.results
  if (current.value) current.value = rows.value.find((r) => r.id === current.value.id) || null
}
async function loadRefunds() {
  refunds.value = (await api.get('/refunds/', { params: { done: showDone.value ? undefined : false, page_size: 100 } })).data.results
}
function pick(r) {
  current.value = r
  cond.value = Object.fromEntries(r.lines.map((l) => [l.id, l.condition || 'RESELLABLE']))
  toWallet.value = false
  error.value = ''
}
async function act(action, body = {}) {
  error.value = ''
  busy.value = true
  try { current.value = (await api.post(`/returns/${current.value.id}/${action}/`, body)).data; load(); loadRefunds() }
  catch (e) { error.value = errorText(e) } finally { busy.value = false }
}
const reject = () => { const r = prompt('Why is the return rejected?'); if (r) act('reject', { reason: r }) }

async function lookup() {
  error.value = ''
  try {
    const { data } = await api.get('/returns/lookup/', { params: { source: nu.value.source, ref: nu.value.ref } })
    nu.value.info = data
    nu.value.qty = {}
  } catch (e) { error.value = errorText(e) }
}
async function createReturn() {
  error.value = ''
  const lines = Object.entries(nu.value.qty).filter(([, n]) => n > 0).map(([item, quantity]) => ({ item: Number(item), quantity }))
  try {
    const { data } = await api.post('/returns/', { source: nu.value.source, ref: nu.value.ref, reason: nu.value.reason, lines })
    nu.value = null
    await load(); pick(data)
  } catch (e) { error.value = errorText(e) }
}
async function paid(r) {
  const reference = prompt('Transaction / receipt reference (optional)') ?? null
  if (reference === null) return
  try { await api.post(`/refunds/${r.id}/paid/`, { reference }); loadRefunds() } catch (e) { error.value = errorText(e) }
}

watch(status, load)
watch([tab, showDone], () => tab.value === 'refunds' && loadRefunds())
const offs = []
onMounted(() => {
  if (canHandle) load()
  if (canRefund) loadRefunds()
  offs.push(live.on('return.updated', () => { if (canHandle) load(); if (canRefund) loadRefunds() }), live.on('reconnected', load))
})
onUnmounted(() => offs.forEach((o) => o()))
const day = (d) => (d ? new Date(d).toLocaleString() : '')
</script>

<template>
  <div class="row"><h1>Returns & refunds</h1><span class="spacer" />
    <button v-if="canHandle" class="btn" @click="nu = { source: 'COUNTER', ref: '', info: null, qty: {}, reason: '' }">New return</button></div>
  <div class="row" style="margin-bottom: 12px">
    <button v-if="canHandle" class="btn" :class="{ light: tab !== 'returns' }" @click="tab = 'returns'">Returns</button>
    <button v-if="canRefund" class="btn" :class="{ light: tab !== 'refunds' }" @click="tab = 'refunds'">Refunds to pay</button>
  </div>
  <div v-if="error && !current && !nu" class="error">{{ error }}</div>

  <div v-if="tab === 'returns'" class="grid pos">
    <div class="panel">
      <select v-model="status" style="margin-bottom: 12px"><option value="">All</option><option v-for="s in ['REQUESTED', 'APPROVED', 'COMPLETED', 'REJECTED', 'CANCELLED']" :key="s" :value="s">{{ s }}</option></select>
      <table>
        <thead><tr><th>Return</th><th>From</th><th>Status</th><th class="num">Refund</th></tr></thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id" class="clickable" @click="pick(r)">
            <td>{{ r.code }}<div class="small muted">{{ day(r.created_at) }}</div></td>
            <td>{{ r.source_label }} {{ r.ref }}<div class="small muted">{{ r.who }}</div></td>
            <td><span class="badge" :class="r.status">{{ r.status_label }}</span></td><td class="num">{{ taka(r.refund_amount) }}</td>
          </tr>
          <tr v-if="!rows.length"><td colspan="4" class="muted">No returns.</td></tr>
        </tbody>
      </table>
    </div>

    <div v-if="current" class="panel">
      <div class="row"><h2>{{ current.code }}</h2><span class="badge" :class="current.status">{{ current.status_label }}</span><span class="spacer" /><button class="btn ghost small" @click="current = null">Close</button></div>
      <p class="small muted">{{ current.source_label }} {{ current.ref }} · {{ current.who }}<br />Reason: {{ current.reason }}<span v-if="current.staff_note"><br />Note: {{ current.staff_note }}</span></p>
      <div v-if="error" class="error">{{ error }}</div>
      <table>
        <thead><tr><th>Item</th><th class="num">Qty</th><th class="num">Price</th><th v-if="current.status === 'APPROVED'">Condition</th></tr></thead>
        <tr v-for="l in current.lines" :key="l.id">
          <td>{{ l.product_name }}<div class="small muted">batch {{ l.batch_no }}</div></td><td class="num">{{ l.quantity }}</td><td class="num">{{ taka(l.unit_price) }}</td>
          <td v-if="current.status === 'APPROVED'">
            <select v-model="cond[l.id]"><option value="RESELLABLE">Good → back to stock</option><option value="DAMAGED">Damaged → write off</option><option value="EXPIRED">Expired → write off</option><option value="NOT_ACCEPTED">Not accepted (no refund)</option></select>
          </td>
          <td v-else-if="l.condition" class="small">{{ l.condition }}</td>
        </tr>
      </table>
      <div class="totals">
        <div><span>Items</span><span>{{ taka(current.gross_amount) }}</span></div>
        <div><span>Deduction {{ current.deduction_pct }}%</span><span>−{{ taka(current.deduction_amount) }}</span></div>
        <div class="grand"><span>Refund</span><span>{{ taka(current.refund_amount) }}</span></div>
      </div>
      <p class="small muted">Return period ends {{ day(current.window_ends_at) }}. The final refund is recalculated after inspection.</p>
      <label v-if="current.status === 'APPROVED' && current.source === 'ONLINE'" class="row"><input v-model="toWallet" type="checkbox" /> Refund to customer's store wallet</label>
      <div class="row" style="margin-top: 10px">
        <template v-if="current.status === 'REQUESTED'">
          <button class="btn" :disabled="busy" @click="act('approve')">Approve</button>
          <button class="btn danger" :disabled="busy" @click="reject">Reject</button>
        </template>
        <template v-if="current.status === 'APPROVED'">
          <button class="btn" :disabled="busy" @click="act('complete', { conditions: cond, to_wallet: toWallet })">Goods received — complete & refund</button>
          <button class="btn ghost" :disabled="busy" @click="reject">Reject</button>
        </template>
      </div>
    </div>
  </div>

  <div v-if="tab === 'refunds'" class="panel">
    <label class="row" style="margin-bottom: 8px"><input v-model="showDone" type="checkbox" /> Show paid ones too</label>
    <div v-if="error" class="error">{{ error }}</div>
    <table>
      <thead><tr><th>When</th><th>For</th><th>Pay to</th><th>How</th><th class="num">Amount</th><th></th></tr></thead>
      <tbody>
        <tr v-for="r in refunds" :key="r.id">
          <td class="small">{{ day(r.created_at) }}</td><td>{{ r.return_code || r.order_code }}<div class="small muted">{{ r.note }}</div></td>
          <td>{{ r.to_name }}<div class="small muted">{{ r.to_phone }}</div></td><td>{{ r.method_label }}</td><td class="num">{{ taka(r.amount) }}</td>
          <td><span v-if="r.done" class="badge ok">Paid {{ r.reference }}</span><button v-else class="btn light small" @click="paid(r)">Mark paid</button></td>
        </tr>
        <tr v-if="!refunds.length"><td colspan="6" class="muted">Nothing waiting to be refunded.</td></tr>
      </tbody>
    </table>
  </div>

  <div v-if="nu" class="modal-bg" @click.self="nu = null">
    <div class="modal">
      <h2>New return</h2>
      <div v-if="error" class="error">{{ error }}</div>
      <div class="row">
        <label>Sale type<select v-model="nu.source"><option value="COUNTER">Counter sale (invoice no.)</option><option value="ONLINE">Online order</option><option value="VENDOR">Vendor order</option></select></label>
        <label style="flex: 1">Invoice / order number<input v-model="nu.ref" @keyup.enter="lookup" /></label>
        <button class="btn light" style="align-self: end" @click="lookup">Find</button>
      </div>
      <template v-if="nu.info">
        <p class="small muted" style="margin-top: 8px">Return window {{ nu.info.days }} days (ends {{ day(nu.info.window_ends_at) }}) · deduction {{ nu.info.deduction_pct }}%</p>
        <table>
          <tr v-for="i in nu.info.items" :key="i.item">
            <td>{{ i.product }} <span class="muted small">batch {{ i.batch_no }}</span><div v-if="!i.returnable" class="small" style="color: var(--bad)">Cannot be returned</div></td>
            <td class="num">{{ i.quantity - i.returned }} left</td>
            <td class="num"><input v-model.number="nu.qty[i.item]" type="number" min="0" :max="i.quantity - i.returned" class="qty" :disabled="!i.returnable" /></td>
          </tr>
        </table>
        <label style="margin-top: 10px">Reason<input v-model="nu.reason" /></label>
        <div class="row" style="margin-top: 12px"><button class="btn" @click="createReturn">Create return</button><button class="btn ghost" @click="nu = null">Cancel</button></div>
      </template>
    </div>
  </div>
</template>
