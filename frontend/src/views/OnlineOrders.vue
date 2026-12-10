<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import api, { errorText, taka } from '../api'
import { useAuth } from '../stores/auth'
import { useLive } from '../stores/live'

const auth = useAuth()
const live = useLive()
const isRider = auth.can('RIDER')
const ops = auth.can('OWNER', 'MANAGER_HO', 'WAREHOUSE')
const pharmacist = auth.can('OWNER', 'MANAGER_HO', 'BRANCH_MANAGER', 'CASHIER')
const status = ref(isRider ? 'OUT_FOR_DELIVERY' : '')
const rows = ref([])
const current = ref(null)
const riders = ref([])
const rider = ref('')
const cash = ref('')
const error = ref('')
const busy = ref(false)
const rxUrl = ref('')

async function load() {
  rows.value = (await api.get('/online-orders/', { params: { status: status.value || undefined, page_size: 100 } })).data.results
  if (current.value) open(current.value.id)
}
async function open(id) {
  const { data } = await api.get(`/online-orders/${id}/`)
  current.value = data
  cash.value = data.amount_due_on_delivery > 0 ? data.amount_due_on_delivery : ''
  rxUrl.value = ''
  if (data.has_prescription) {
    // fetch with the login token and show as a local blob (the file is private)
    const res = await api.get(`/shop/prescription/${id}/`, { responseType: 'blob' })
    rxUrl.value = URL.createObjectURL(res.data)
  }
}
async function act(action, body = {}) {
  error.value = ''
  busy.value = true
  try { current.value = (await api.post(`/online-orders/${current.value.id}/${action}/`, body)).data; load() }
  catch (e) { error.value = errorText(e) } finally { busy.value = false }
}
const rxNo = () => { const n = prompt('Why is the prescription not accepted?'); if (n) act('rx-reject', { note: n }) }
const cancel = () => { const r = prompt('Reason for cancelling?'); if (r) act('cancel', { reason: r }) }
const failed = () => { const r = prompt('Why could the delivery not be completed?'); if (r) act('cancel', { reason: r, failed: true }) }

watch(status, load)
const offs = []
onMounted(async () => {
  if (ops) riders.value = (await api.get('/riders/')).data
  load()
  offs.push(live.on('online_order.updated', load), live.on('reconnected', load))
})
onUnmounted(() => offs.forEach((o) => o()))
const day = (d) => (d ? new Date(d).toLocaleString() : '')
</script>

<template>
  <h1>{{ isRider ? 'My deliveries' : 'Online orders' }}</h1>
  <div class="grid pos">
    <div class="panel">
      <select v-if="!isRider" v-model="status" style="margin-bottom: 12px">
        <option value="">All</option>
        <option v-for="s in ['PENDING_PAYMENT', 'PLACED', 'CONFIRMED', 'PACKED', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED', 'FAILED']" :key="s" :value="s">{{ s }}</option>
      </select>
      <table>
        <thead><tr><th>Order</th><th>Customer</th><th>Status</th><th class="num">Total</th></tr></thead>
        <tbody>
          <tr v-for="o in rows" :key="o.id" class="clickable" @click="open(o.id)">
            <td>{{ o.code }}<div v-if="o.rx_status === 'PENDING'" class="badge warn">Rx check</div><div class="small muted">{{ day(o.created_at) }}</div></td>
            <td>{{ o.ship_name }}<div class="small muted">{{ o.ship_phone }}</div></td>
            <td><span class="badge" :class="o.status">{{ o.status_label }}</span><div class="small muted">{{ o.payment_method_label }} · {{ o.payment_status }}</div></td>
            <td class="num">{{ taka(o.total) }}</td>
          </tr>
          <tr v-if="!rows.length"><td colspan="4" class="muted">No orders.</td></tr>
        </tbody>
      </table>
    </div>

    <div v-if="current" class="panel">
      <div class="row"><h2>{{ current.code }}</h2><span class="badge" :class="current.status">{{ current.status_label }}</span><span class="spacer" /><button class="btn ghost small" @click="current = null">Close</button></div>
      <p><strong>{{ current.ship_name }}</strong> · <a :href="`tel:${current.ship_phone}`">{{ current.ship_phone }}</a><br />{{ current.ship_address }}<span v-if="current.note" class="muted"><br />Note: {{ current.note }}</span></p>
      <div v-if="error" class="error">{{ error }}</div>

      <div v-if="current.has_prescription" class="panel" style="background: #fafcfb">
        <div class="row"><strong>Prescription</strong><span class="badge" :class="current.rx_status === 'APPROVED' ? 'ok' : current.rx_status === 'REJECTED' ? 'bad' : 'warn'">{{ current.rx_status }}</span></div>
        <img v-if="rxUrl" :src="rxUrl" style="max-width: 100%; max-height: 320px; margin-top: 8px" alt="prescription" />
        <div v-if="current.rx_status === 'PENDING' && pharmacist" class="row" style="margin-top: 8px">
          <button class="btn" :disabled="busy" @click="act('rx-approve')">Approve prescription</button>
          <button class="btn danger" :disabled="busy" @click="rxNo">Reject</button>
        </div>
      </div>

      <table>
        <tr v-for="l in current.lines" :key="l.id">
          <td>{{ l.product_name }}<div v-for="i in l.items" :key="i.id" class="small muted">Batch {{ i.batch_no }} · exp {{ i.expiry_date }} · {{ i.quantity }}</div></td>
          <td class="num">{{ l.quantity }}</td><td class="num">{{ taka(l.unit_price * l.quantity) }}</td>
        </tr>
      </table>
      <div class="totals">
        <div><span>Delivery</span><span>{{ taka(current.delivery_fee) }}</span></div>
        <div class="grand"><span>Total</span><span>{{ taka(current.total) }}</span></div>
        <div v-if="Number(current.amount_due_on_delivery)"><span><strong>Collect cash</strong></span><strong>{{ taka(current.amount_due_on_delivery) }}</strong></div>
      </div>

      <div class="row">
        <template v-if="ops">
          <button v-if="current.status === 'PLACED'" class="btn" :disabled="busy" @click="act('confirm')">Confirm</button>
          <button v-if="current.status === 'CONFIRMED'" class="btn" :disabled="busy" @click="act('pack')">Mark packed</button>
          <template v-if="current.status === 'PACKED'">
            <select v-model="rider"><option value="">Choose rider…</option><option v-for="r in riders" :key="r.id" :value="r.id">{{ r.first_name || r.username }}</option></select>
            <button class="btn" :disabled="busy || !rider" @click="act('dispatch', { rider })">Send out for delivery</button>
          </template>
          <button v-if="['PENDING_PAYMENT', 'PLACED', 'CONFIRMED', 'PACKED'].includes(current.status)" class="btn ghost" :disabled="busy" @click="cancel">Cancel order</button>
        </template>
        <template v-if="current.status === 'OUT_FOR_DELIVERY' && (isRider || ops)">
          <label v-if="Number(current.amount_due_on_delivery)" class="row">Cash collected <input v-model="cash" type="number" step="0.01" style="width: 110px" /></label>
          <button class="btn" :disabled="busy" @click="act('deliver', { cash_collected: cash || undefined })">Delivered</button>
          <button v-if="ops" class="btn danger" :disabled="busy" @click="failed">Could not deliver</button>
        </template>
      </div>
      <p class="small muted" style="margin-top: 10px">Rider: {{ current.rider_name || '—' }} · Placed {{ day(current.created_at) }}<span v-if="current.delivered_at"> · Delivered {{ day(current.delivered_at) }}</span></p>
    </div>
  </div>
</template>
