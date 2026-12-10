<script setup>
import { computed, onMounted, ref } from 'vue'
import api, { errorText, taka } from '../api'
import ProductPicker from '../components/ProductPicker.vue'

const supplier = ref('')
const invoiceNo = ref('')
const note = ref('')
const lines = ref([]) // {product, batch_no, expiry_date, cost_price, mrp, quantity}
const error = ref('')
const done = ref(null)
const busy = ref(false)
const recent = ref([])

function add(p) {
  lines.value.push({ product: p, batch_no: '', expiry_date: '', cost_price: '', mrp: p.mrp, quantity: 1 })
}

const total = computed(() => lines.value.reduce((s, l) => s + Number(l.cost_price || 0) * Number(l.quantity || 0), 0))

async function loadRecent() {
  recent.value = (await api.get('/inventory/receipts/', { params: { page_size: 10 } })).data.results
}

async function submit() {
  error.value = ''
  busy.value = true
  try {
    const { data } = await api.post('/inventory/receipts/', {
      supplier_name: supplier.value,
      supplier_invoice_no: invoiceNo.value,
      note: note.value,
      lines: lines.value.map((l) => ({ ...l, product: l.product.id, mrp: l.mrp === '' ? undefined : l.mrp })),
    })
    done.value = data
    lines.value = []
    supplier.value = invoiceNo.value = note.value = ''
    loadRecent()
  } catch (e) {
    error.value = errorText(e)
  } finally {
    busy.value = false
  }
}

onMounted(loadRecent)
</script>

<template>
  <h1>Receive stock from supplier</h1>
  <div v-if="done" class="success">Saved {{ done.code }} — stock added to {{ done.branch_code }}.</div>
  <div v-if="error" class="error">{{ error }}</div>

  <div class="panel">
    <div class="row" style="margin-bottom: 12px">
      <label style="flex: 1">Supplier <input v-model="supplier" required /></label>
      <label>Supplier invoice no. <input v-model="invoiceNo" /></label>
      <label style="flex: 1">Note <input v-model="note" /></label>
    </div>
    <ProductPicker @pick="add" />
    <table v-if="lines.length" style="margin-top: 12px">
      <thead><tr><th>Product</th><th>Batch no.</th><th>Expiry</th><th class="num">Cost/unit</th><th class="num">MRP/unit</th><th class="num">Qty</th><th class="num">Amount</th><th></th></tr></thead>
      <tbody>
        <tr v-for="(l, i) in lines" :key="i">
          <td>{{ l.product.name }} {{ l.product.strength }}</td>
          <td><input v-model="l.batch_no" style="width: 110px" /></td>
          <td><input v-model="l.expiry_date" type="date" /></td>
          <td class="num"><input v-model="l.cost_price" type="number" step="0.01" min="0" style="width: 90px" /></td>
          <td class="num"><input v-model="l.mrp" type="number" step="0.01" min="0" style="width: 90px" /></td>
          <td class="num"><input v-model.number="l.quantity" type="number" min="1" class="qty" /></td>
          <td class="num">{{ taka(Number(l.cost_price || 0) * l.quantity) }}</td>
          <td><button class="btn ghost small" @click="lines.splice(i, 1)">✕</button></td>
        </tr>
      </tbody>
    </table>
    <div class="row" style="margin-top: 12px">
      <strong>Total cost {{ taka(total) }}</strong><span class="spacer" />
      <button class="btn" :disabled="busy || !lines.length || !supplier" @click="submit">Save and add to stock</button>
    </div>
  </div>

  <div class="panel">
    <h2>Recent receipts</h2>
    <table>
      <thead><tr><th>Code</th><th>Supplier</th><th>Invoice</th><th>Branch</th><th>By</th><th>When</th><th class="num">Lines</th></tr></thead>
      <tr v-for="r in recent" :key="r.id">
        <td>{{ r.code }}</td><td>{{ r.supplier_name }}</td><td>{{ r.supplier_invoice_no }}</td><td>{{ r.branch_code }}</td>
        <td>{{ r.received_by_name }}</td><td class="small">{{ new Date(r.created_at).toLocaleString() }}</td><td class="num">{{ r.lines.length }}</td>
      </tr>
    </table>
  </div>
</template>
