<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import api, { errorText, taka } from '../api'
import { useAuth } from '../stores/auth'
import { useLive } from '../stores/live'

const auth = useAuth()
const live = useLive()
const status = ref('PLACED')
const rows = ref([])
const current = ref(null)
const qty = ref({})
const error = ref('')
const busy = ref(false)
const canDecide = auth.can('OWNER', 'MANAGER_HO')
const printIt = () => window.print()

async function load() {
  rows.value = (await api.get('/vendor-orders/', { params: { status: status.value || undefined, page_size: 100 } })).data.results
  if (current.value) open(current.value.id)
}
async function open(id) {
  const { data } = await api.get(`/vendor-orders/${id}/`)
  current.value = data
  qty.value = Object.fromEntries(data.lines.map((l) => [l.id, l.qty_approved ?? l.qty_requested]))
}
async function act(action, body = {}) {
  error.value = ''
  busy.value = true
  try { current.value = (await api.post(`/vendor-orders/${current.value.id}/${action}/`, body)).data; load() }
  catch (e) { error.value = errorText(e) } finally { busy.value = false }
}
const reject = () => { const r = prompt('Reason?'); if (r !== null) act('reject', { reason: r }) }

watch(status, load)
const offs = []
onMounted(() => { load(); offs.push(live.on('vendor_order.updated', load), live.on('reconnected', load)) })
onUnmounted(() => offs.forEach((o) => o()))
</script>

<template>
  <h1>Vendor orders</h1>
  <div class="grid pos">
    <div class="panel">
      <select v-model="status" style="margin-bottom: 12px">
        <option value="">All</option>
        <option v-for="s in ['PLACED', 'CONFIRMED', 'DISPATCHED', 'DELIVERED', 'REJECTED', 'CANCELLED']" :key="s" :value="s">{{ s }}</option>
      </select>
      <table>
        <thead><tr><th>Order</th><th>Vendor</th><th>Status</th><th class="num">Amount</th></tr></thead>
        <tbody>
          <tr v-for="o in rows" :key="o.id" class="clickable" @click="open(o.id)">
            <td>{{ o.code }} <span v-if="o.over_credit_limit" class="badge bad">over limit</span></td>
            <td>{{ o.vendor_name }}</td>
            <td><span class="badge" :class="o.status">{{ o.status_label }}</span></td>
            <td class="num">{{ taka(Number(o.total) || o.estimate) }}</td>
          </tr>
          <tr v-if="!rows.length"><td colspan="4" class="muted">No orders.</td></tr>
        </tbody>
      </table>
    </div>

    <div v-if="current" class="panel">
      <div class="row"><h2>{{ current.code }}</h2><span class="badge" :class="current.status">{{ current.status_label }}</span><span class="spacer" /><button class="btn ghost small" @click="current = null">Close</button></div>
      <p class="small muted">{{ current.vendor_name }} · {{ current.note }}</p>
      <div v-if="current.over_credit_limit" class="error small">This order takes the vendor over their credit limit. Confirming it is an override and is logged.</div>
      <div v-if="error" class="error">{{ error }}</div>
      <table>
        <thead><tr><th>Product</th><th class="num">Price</th><th class="num">Asked</th><th class="num">Approve</th></tr></thead>
        <tr v-for="l in current.lines" :key="l.id">
          <td>{{ l.product_name }}<div v-for="i in l.items" :key="i.id" class="muted small">Batch {{ i.batch_no }} · exp {{ i.expiry_date }} · {{ i.quantity }}</div></td>
          <td class="num">{{ taka(l.unit_price) }}</td><td class="num">{{ l.qty_requested }}</td>
          <td class="num">
            <input v-if="current.status === 'PLACED' && canDecide" v-model.number="qty[l.id]" type="number" min="0" class="qty" />
            <span v-else>{{ l.qty_approved ?? '—' }}</span>
          </td>
        </tr>
      </table>
      <div class="totals"><div class="grand"><span>{{ Number(current.total) ? 'Invoice' : 'Estimate' }}</span><span>{{ taka(Number(current.total) || current.estimate) }}</span></div></div>
      <div class="row">
        <template v-if="current.status === 'PLACED' && canDecide">
          <button class="btn" :disabled="busy" @click="act('confirm', { quantities: qty })">Confirm</button>
          <button class="btn danger" :disabled="busy" @click="reject">Reject</button>
        </template>
        <button v-if="current.status === 'CONFIRMED' && auth.can('OWNER', 'MANAGER_HO', 'WAREHOUSE')" class="btn" :disabled="busy" @click="act('dispatch')">Pack & dispatch (earliest expiry) + invoice</button>
        <button v-if="current.status === 'DISPATCHED' && auth.can('OWNER', 'MANAGER_HO', 'WAREHOUSE')" class="btn" :disabled="busy" @click="act('deliver')">Mark delivered</button>
        <button v-if="['PLACED', 'CONFIRMED'].includes(current.status) && canDecide" class="btn ghost" :disabled="busy" @click="act('cancel')">Cancel</button>
        <button v-if="['DISPATCHED', 'DELIVERED'].includes(current.status)" class="btn ghost no-print" @click="printIt">Print invoice</button>
      </div>
    </div>
  </div>
</template>
