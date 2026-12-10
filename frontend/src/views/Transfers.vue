<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import api, { errorText } from '../api'
import { useAuth } from '../stores/auth'
import { useLive } from '../stores/live'
import ProductPicker from '../components/ProductPicker.vue'

const auth = useAuth()
const live = useLive()
const status = ref('')
const rows = ref([])
const current = ref(null)
const error = ref('')
const busy = ref(false)

// New request form
const showNew = ref(false)
const newLines = ref([]) // {product, quantity}
const newNote = ref('')

// Inputs for approve / receive
const approveQty = ref({}) // line_id -> qty
const receiveQty = ref({}) // item_id -> {quantity, note}

const isApprover = auth.can('OWNER', 'MANAGER_HO')
const isDispatcher = auth.can('OWNER', 'MANAGER_HO', 'WAREHOUSE')

async function load() {
  rows.value = (await api.get('/transfers/', { params: { status: status.value || undefined, page_size: 100 } })).data.results
  if (current.value) open(current.value.id)
}

async function open(id) {
  const { data } = await api.get(`/transfers/${id}/`)
  current.value = data
  approveQty.value = Object.fromEntries(data.lines.map((l) => [l.id, l.qty_approved ?? l.qty_requested]))
  receiveQty.value = Object.fromEntries(
    data.lines.flatMap((l) => l.items).map((i) => [i.id, { quantity: i.qty_received ?? i.qty_sent, note: i.receive_note || '' }]),
  )
}

async function act(action, body = {}) {
  error.value = ''
  busy.value = true
  try {
    const { data } = await api.post(`/transfers/${current.value.id}/${action}/`, body)
    current.value = data
    load()
  } catch (e) {
    error.value = errorText(e)
  } finally {
    busy.value = false
  }
}

const approve = () => act('approve', { quantities: approveQty.value })
const reject = () => { const reason = prompt('Reason for rejecting?'); if (reason !== null) act('reject', { reason }) }
const dispatchIt = () => act('dispatch')
const receive = () => act('receive', { items: receiveQty.value })
const cancel = () => confirm('Cancel this request?') && act('cancel')

function addLine(p) {
  if (!newLines.value.find((l) => l.product.id === p.id)) newLines.value.push({ product: p, quantity: Math.max(p.reorder_level, 10) })
}

async function submitNew() {
  error.value = ''
  try {
    const { data } = await api.post('/transfers/', {
      note: newNote.value,
      lines: newLines.value.map((l) => ({ product: l.product.id, quantity: l.quantity })),
    })
    showNew.value = false
    newLines.value = []
    newNote.value = ''
    await load()
    open(data.id)
  } catch (e) {
    error.value = errorText(e)
  }
}

watch(status, load)
const offs = []
onMounted(() => {
  load()
  offs.push(live.on('transfer.updated', load), live.on('reconnected', load))
})
onUnmounted(() => offs.forEach((o) => o()))

const fmt = (d) => (d ? new Date(d).toLocaleString() : '')
</script>

<template>
  <div class="row"><h1>Branch transfers</h1><span class="spacer" />
    <button v-if="auth.user.branch && !auth.user.branch.is_main" class="btn" @click="showNew = true">Request stock</button>
  </div>
  <div v-if="error && !current && !showNew" class="error">{{ error }}</div>

  <div class="grid pos">
    <div class="panel">
      <div class="row" style="margin-bottom: 12px">
        <select v-model="status">
          <option value="">All statuses</option>
          <option v-for="s in ['REQUESTED', 'APPROVED', 'DISPATCHED', 'RECEIVED', 'REJECTED', 'CANCELLED']" :key="s" :value="s">{{ s }}</option>
        </select>
      </div>
      <table>
        <thead><tr><th>Code</th><th>From → To</th><th>Status</th><th>Requested</th></tr></thead>
        <tbody>
          <tr v-for="t in rows" :key="t.id" class="clickable" @click="open(t.id)">
            <td>{{ t.code }} <span v-if="t.has_discrepancy" class="badge bad">short</span></td>
            <td>{{ t.from_branch_code }} → {{ t.to_branch_code }}</td>
            <td><span class="badge" :class="t.status">{{ t.status_label }}</span></td>
            <td class="small">{{ fmt(t.created_at) }}<div class="muted">{{ t.requested_by_name }}</div></td>
          </tr>
          <tr v-if="!rows.length"><td colspan="4" class="muted">No transfers.</td></tr>
        </tbody>
      </table>
    </div>

    <div v-if="current" class="panel">
      <div class="row"><h2>{{ current.code }}</h2><span class="badge" :class="current.status">{{ current.status_label }}</span><span class="spacer" /><button class="btn ghost small" @click="current = null">Close</button></div>
      <p class="small muted">{{ current.from_branch_code }} → {{ current.to_branch_code }} · {{ current.note }}</p>
      <div v-if="error" class="error">{{ error }}</div>

      <table>
        <thead><tr><th>Product</th><th class="num">Asked</th><th class="num">Approved</th></tr></thead>
        <tbody>
          <template v-for="l in current.lines" :key="l.id">
            <tr>
              <td>{{ l.product_name }}</td>
              <td class="num">{{ l.qty_requested }}</td>
              <td class="num">
                <input v-if="current.status === 'REQUESTED' && isApprover" v-model.number="approveQty[l.id]" type="number" min="0" class="qty" />
                <span v-else>{{ l.qty_approved ?? '—' }}</span>
              </td>
            </tr>
            <tr v-for="i in l.items" :key="'i' + i.id" class="small">
              <td class="muted" style="padding-left: 24px">Batch {{ i.batch_no }} · exp {{ i.expiry_date }}</td>
              <td class="num muted">sent {{ i.qty_sent }}</td>
              <td class="num">
                <template v-if="current.status === 'DISPATCHED'">
                  <input v-model.number="receiveQty[i.id].quantity" type="number" min="0" :max="i.qty_sent" class="qty" />
                  <input v-if="receiveQty[i.id].quantity !== i.qty_sent" v-model="receiveQty[i.id].note" placeholder="why short?" style="width: 110px" />
                </template>
                <span v-else-if="i.qty_received !== null" :style="{ color: i.qty_received !== i.qty_sent ? 'var(--bad)' : '' }">got {{ i.qty_received }}</span>
              </td>
            </tr>
          </template>
        </tbody>
      </table>

      <div class="row" style="margin-top: 16px">
        <template v-if="current.status === 'REQUESTED' && isApprover">
          <button class="btn" :disabled="busy" @click="approve">Approve</button>
          <button class="btn danger" :disabled="busy" @click="reject">Reject</button>
        </template>
        <button v-if="current.status === 'APPROVED' && isDispatcher" class="btn" :disabled="busy" @click="dispatchIt">Dispatch (pick earliest expiry)</button>
        <button v-if="current.status === 'DISPATCHED' && (auth.isHeadOffice || auth.user.branch?.id === current.to_branch)" class="btn" :disabled="busy" @click="receive">Confirm received</button>
        <button v-if="['REQUESTED', 'APPROVED'].includes(current.status)" class="btn ghost" :disabled="busy" @click="cancel">Cancel request</button>
      </div>
      <div class="small muted" style="margin-top: 12px; display: grid; gap: 2px">
        <span>Requested {{ fmt(current.created_at) }}</span>
        <span v-if="current.approved_at">Approved {{ fmt(current.approved_at) }}</span>
        <span v-if="current.dispatched_at">Dispatched {{ fmt(current.dispatched_at) }}</span>
        <span v-if="current.received_at">Received {{ fmt(current.received_at) }}</span>
      </div>
    </div>
  </div>

  <div v-if="showNew" class="modal-bg" @click.self="showNew = false">
    <div class="modal">
      <h2>Request stock from main branch</h2>
      <div v-if="error" class="error">{{ error }}</div>
      <ProductPicker :branch="auth.user.branch.id" @pick="addLine" />
      <table v-if="newLines.length" style="margin-top: 12px">
        <thead><tr><th>Product</th><th class="num">Have</th><th class="num">Request</th><th></th></tr></thead>
        <tr v-for="(l, i) in newLines" :key="l.product.id">
          <td>{{ l.product.name }} {{ l.product.strength }}</td>
          <td class="num muted">{{ l.product.stock }}</td>
          <td class="num"><input v-model.number="l.quantity" type="number" min="1" class="qty" /></td>
          <td><button class="btn ghost small" @click="newLines.splice(i, 1)">✕</button></td>
        </tr>
      </table>
      <label style="margin-top: 12px">Note <input v-model="newNote" placeholder="e.g. urgent, festival demand" /></label>
      <div class="row" style="margin-top: 12px">
        <button class="btn" :disabled="!newLines.length" @click="submitNew">Send request</button>
        <button class="btn ghost" @click="showNew = false">Cancel</button>
      </div>
    </div>
  </div>
</template>
