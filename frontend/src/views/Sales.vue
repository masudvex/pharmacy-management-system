<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import api, { errorText, taka } from '../api'
import { useAuth } from '../stores/auth'
import { useLive } from '../stores/live'
import Receipt from '../components/Receipt.vue'

const auth = useAuth()
const live = useLive()
const branches = ref([])
const branch = ref('')
const date = ref(new Date().toLocaleDateString('en-CA')) // YYYY-MM-DD
const search = ref('')
const rows = ref([])
const selected = ref(null)
const error = ref('')

async function load() {
  const params = { 'created_at__date': date.value, search: search.value || undefined, branch: branch.value || undefined, page_size: 100 }
  rows.value = (await api.get('/sales/', { params })).data.results
}

async function voidSale(s) {
  const reason = prompt(`Reason for voiding ${s.invoice_no}?`)
  if (!reason) return
  try {
    await api.post(`/sales/${s.id}/void/`, { reason })
    load()
  } catch (e) {
    error.value = errorText(e)
  }
}

watch([date, branch], load)
const offs = []
onMounted(async () => {
  if (auth.isHeadOffice) branches.value = (await api.get('/branches/')).data
  load()
  offs.push(live.on('sale.created', load), live.on('sale.voided', load))
})
onUnmounted(() => offs.forEach((o) => o()))
</script>

<template>
  <h1>Sales</h1>
  <div v-if="error" class="error">{{ error }}</div>
  <div class="panel">
    <div class="row" style="margin-bottom: 12px">
      <input v-model="date" type="date" />
      <select v-if="auth.isHeadOffice" v-model="branch">
        <option value="">All branches</option>
        <option v-for="b in branches" :key="b.id" :value="b.id">{{ b.name }}</option>
      </select>
      <input v-model="search" placeholder="Invoice or phone" @keyup.enter="load" />
      <button class="btn light" @click="load">Search</button>
    </div>
    <table>
      <thead><tr><th>Time</th><th>Invoice</th><th>Branch</th><th>Cashier</th><th>Method</th><th class="num">Total</th><th>Status</th><th></th></tr></thead>
      <tbody>
        <tr v-for="s in rows" :key="s.id" class="clickable" @click="selected = s">
          <td>{{ new Date(s.created_at).toLocaleTimeString() }}</td>
          <td>{{ s.invoice_no }}</td>
          <td>{{ s.branch_code }}</td>
          <td>{{ s.cashier_name }}</td>
          <td>{{ s.payment_method_label }}</td>
          <td class="num">{{ taka(s.total) }}</td>
          <td><span class="badge" :class="s.status">{{ s.status }}</span></td>
          <td>
            <button v-if="s.status === 'COMPLETED' && auth.can('OWNER', 'MANAGER_HO', 'BRANCH_MANAGER')"
                    class="btn ghost small" @click.stop="voidSale(s)">Void</button>
          </td>
        </tr>
        <tr v-if="!rows.length"><td colspan="8" class="muted">No sales for this day.</td></tr>
      </tbody>
    </table>
  </div>
  <Receipt v-if="selected" :sale="selected" @close="selected = null" />
</template>
