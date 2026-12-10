<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import api, { errorText, taka } from '../api'
import { useAuth } from '../stores/auth'
import { useLive } from '../stores/live'

const auth = useAuth()
const live = useLive()
const tab = ref('vendors') // vendors | ageing
const q = ref('')
const rows = ref([])
const groups = ref([])
const ageing = ref(null)
const current = ref(null) // selected vendor + ledger
const ledger = ref([])
const form = ref(null)
const pay = ref(null)
const error = ref('')
const canEdit = auth.can('OWNER', 'MANAGER_HO')
const canPay = auth.can('OWNER', 'MANAGER_HO', 'ACCOUNTANT')

async function load() { rows.value = (await api.get('/vendors/', { params: { search: q.value || undefined, page_size: 200 } })).data.results }
async function loadAgeing() { ageing.value = (await api.get('/reports/vendor-ageing/')).data }
async function openVendor(v) {
  current.value = v
  ledger.value = (await api.get(`/vendors/${v.id}/ledger/`, { params: { page_size: 100 } })).data.results
}
function newVendor() { form.value = { code: '', name: '', owner_name: '', phone: '', address: '', group: groups.value[0]?.id, credit_limit: 50000, payment_terms_days: 30, login_username: '', login_password: '' } }
function edit(v) { form.value = { ...v, login_username: v.username || '', login_password: '' } }
async function save() {
  error.value = ''
  try {
    const body = { ...form.value }
    if (!body.login_password) delete body.login_password
    if (!body.login_username) delete body.login_username
    if (body.id) await api.patch(`/vendors/${body.id}/`, body); else await api.post('/vendors/', body)
    form.value = null
    load()
  } catch (e) { error.value = errorText(e) }
}
async function savePayment() {
  error.value = ''
  try {
    await api.post('/vendor-payments/', { vendor: pay.value.vendor.id, amount: pay.value.amount, method: pay.value.method, ref: pay.value.ref })
    const v = pay.value.vendor
    pay.value = null
    load(); if (tab.value === 'ageing') loadAgeing()
    openVendor(v)
  } catch (e) { error.value = errorText(e) }
}

watch(q, () => load())
watch(tab, () => tab.value === 'ageing' && loadAgeing())
const offs = []
onMounted(async () => {
  groups.value = (await api.get('/vendor-groups/')).data
  load()
  offs.push(live.on('vendor.payment', () => { load(); if (tab.value === 'ageing') loadAgeing() }), live.on('vendor_order.updated', (d) => d.action === 'dispatched' && load()))
})
onUnmounted(() => offs.forEach((o) => o()))
const day = (d) => (d ? new Date(d).toLocaleDateString() : '')
</script>

<template>
  <div class="row"><h1>Vendors & dues</h1><span class="spacer" /><button v-if="canEdit" class="btn" @click="newVendor">Add vendor</button></div>
  <div class="row" style="margin-bottom: 12px">
    <button class="btn" :class="{ light: tab !== 'vendors' }" @click="tab = 'vendors'">Vendors</button>
    <button class="btn" :class="{ light: tab !== 'ageing' }" @click="tab = 'ageing'">Dues ageing</button>
  </div>

  <div v-if="tab === 'vendors'" class="panel">
    <input v-model="q" placeholder="Search name, code, phone…" style="width: 300px; margin-bottom: 12px" />
    <table>
      <thead><tr><th>Vendor</th><th>Group</th><th>Phone</th><th class="num">Credit limit</th><th class="num">Owes</th><th></th></tr></thead>
      <tbody>
        <tr v-for="v in rows" :key="v.id" class="clickable" @click="openVendor(v)">
          <td><strong>{{ v.name }}</strong> <span class="muted small">{{ v.code }}</span> <span v-if="!v.is_active" class="badge bad">inactive</span></td>
          <td>{{ v.group_name }}</td><td>{{ v.phone }}</td>
          <td class="num">{{ taka(v.credit_limit) }}</td>
          <td class="num"><span class="badge" :class="Number(v.balance) > Number(v.credit_limit) ? 'bad' : Number(v.balance) > 0 ? 'warn' : 'ok'">{{ taka(v.balance) }}</span></td>
          <td><button v-if="canEdit" class="btn ghost small" @click.stop="edit(v)">Edit</button></td>
        </tr>
      </tbody>
    </table>
  </div>

  <div v-if="tab === 'ageing' && ageing" class="panel">
    <table>
      <thead><tr><th>Vendor</th><th class="num">Owes</th><th class="num">Not yet due</th><th class="num">1–30 late</th><th class="num">31–60</th><th class="num">60+</th></tr></thead>
      <tbody>
        <tr v-for="r in ageing.rows" :key="r.vendor_id">
          <td>{{ r.name }} <span class="muted small">{{ r.phone }}</span> <span v-if="r.over_limit" class="badge bad">over limit</span></td>
          <td class="num"><strong>{{ taka(r.balance) }}</strong></td><td class="num">{{ taka(r.current) }}</td><td class="num">{{ taka(r.d1_30) }}</td>
          <td class="num">{{ taka(r.d31_60) }}</td><td class="num" :style="{ color: Number(r.d60_plus) ? 'var(--bad)' : '' }">{{ taka(r.d60_plus) }}</td>
        </tr>
        <tr style="font-weight: 700"><td>Total</td>
          <td class="num">{{ taka(ageing.totals.balance) }}</td><td class="num">{{ taka(ageing.totals.current) }}</td><td class="num">{{ taka(ageing.totals.d1_30) }}</td>
          <td class="num">{{ taka(ageing.totals.d31_60) }}</td><td class="num">{{ taka(ageing.totals.d60_plus) }}</td></tr>
      </tbody>
    </table>
  </div>

  <div v-if="current" class="modal-bg" @click.self="current = null">
    <div class="modal">
      <div class="row"><h2>{{ current.name }}</h2><span class="spacer" />
        <button v-if="canPay" class="btn" @click="pay = { vendor: current, amount: '', method: 'CASH', ref: '' }">Record payment</button>
        <button class="btn ghost" @click="current = null">Close</button></div>
      <p class="muted small">{{ current.group_name }} · limit {{ taka(current.credit_limit) }} · terms {{ current.payment_terms_days }} days · login: {{ current.username || 'none' }}</p>
      <table>
        <thead><tr><th>Date</th><th>Type</th><th>Ref</th><th>Due</th><th class="num">Amount</th><th class="num">Balance</th></tr></thead>
        <tr v-for="e in ledger" :key="e.id"><td>{{ day(e.created_at) }}</td><td>{{ e.entry_label }}</td><td>{{ e.ref }} <span class="muted small">{{ e.note }}</span></td><td>{{ day(e.due_date) }}</td>
          <td class="num" :style="{ color: Number(e.amount) < 0 ? 'var(--brand)' : '' }">{{ taka(e.amount) }}</td><td class="num">{{ taka(e.balance_after) }}</td></tr>
      </table>
    </div>
  </div>

  <div v-if="pay" class="modal-bg" @click.self="pay = null">
    <div class="modal" style="width: 380px">
      <h2>Payment from {{ pay.vendor.name }}</h2>
      <div v-if="error" class="error">{{ error }}</div>
      <div class="grid" style="gap: 10px">
        <label>Amount (৳)<input v-model="pay.amount" type="number" min="0" step="0.01" /></label>
        <label>Method<select v-model="pay.method"><option>CASH</option><option>BANK</option><option>BKASH</option><option>NAGAD</option><option>CHEQUE</option></select></label>
        <label>Reference<input v-model="pay.ref" placeholder="Txn ID / cheque no." /></label>
        <div class="row"><button class="btn" @click="savePayment">Save payment</button><button class="btn ghost" @click="pay = null">Cancel</button></div>
      </div>
    </div>
  </div>

  <div v-if="form" class="modal-bg" @click.self="form = null">
    <div class="modal">
      <h2>{{ form.id ? 'Edit vendor' : 'New vendor' }}</h2>
      <div v-if="error" class="error">{{ error }}</div>
      <div class="grid cols-4">
        <label>Code<input v-model="form.code" /></label>
        <label>Name<input v-model="form.name" /></label>
        <label>Owner<input v-model="form.owner_name" /></label>
        <label>Phone<input v-model="form.phone" /></label>
        <label>Price group<select v-model="form.group"><option v-for="g in groups" :key="g.id" :value="g.id">{{ g.name }} ({{ g.discount_pct }}% off)</option></select></label>
        <label>Credit limit (৳)<input v-model="form.credit_limit" type="number" /></label>
        <label>Terms (days)<input v-model="form.payment_terms_days" type="number" /></label>
        <label>Active<select v-model="form.is_active"><option :value="true">Yes</option><option :value="false">No</option></select></label>
      </div>
      <label style="margin-top: 10px">Address<input v-model="form.address" /></label>
      <h2 style="margin-top: 16px">Portal login</h2>
      <div class="row"><label>Username<input v-model="form.login_username" /></label><label>Password (8+ chars; leave empty to keep)<input v-model="form.login_password" type="password" /></label></div>
      <div class="row" style="margin-top: 16px"><button class="btn" @click="save">Save</button><button class="btn ghost" @click="form = null">Cancel</button></div>
    </div>
  </div>
</template>
