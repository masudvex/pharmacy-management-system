<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import api, { taka } from '../api'
import { useAuth } from '../stores/auth'
import { useLive } from '../stores/live'

const auth = useAuth()
const live = useLive()
const data = ref(null)
const feed = ref([])
const flashBranch = ref(null)

async function load() {
  data.value = (await api.get('/dashboard/')).data
}

const LABELS = {
  'sale.created': (d) => `${d.branch_code} sold ${taka(d.total)} (${d.invoice_no})`,
  'sale.voided': (d) => `Sale ${d.invoice_no} voided`,
  'transfer.updated': (d) => `Transfer ${d.code} ${d.action}`,
  'alert.low_stock': (d) => `${d.branch_code}: ${d.count} products low`,
  'alert.expiry': (d) => `${d.branch_code}: ${d.expired} expired, ${d.within_30_days ?? 0} expiring in 30 days`,
}

const offs = []
onMounted(() => {
  load()
  offs.push(
    live.on('sale.created', (d) => {
      const row = data.value?.branches.find((b) => b.id === d.branch_id)
      if (row) {
        row.sales_total = Number(row.sales_total) + Number(d.total)
        row.sales_count += 1
        data.value.sales_total = Number(data.value.sales_total) + Number(d.total)
        data.value.sales_count += 1
        flashBranch.value = null
        requestAnimationFrame(() => (flashBranch.value = d.branch_id))
      }
    }),
    live.on('sale.voided', load),
    live.on('transfer.updated', load),
    live.on('reconnected', load),
    live.on('*', ({ event, data: d }) => {
      if (LABELS[event]) feed.value = [{ at: new Date(), text: LABELS[event](d) }, ...feed.value].slice(0, 15)
    }),
  )
})
onUnmounted(() => offs.forEach((off) => off()))
</script>

<template>
  <h1>Today · {{ data?.date }}</h1>
  <div v-if="data" class="grid cols-4" style="margin-bottom: 16px">
    <div class="stat"><div class="label">Sales today</div><div class="value">{{ taka(data.sales_total) }}</div></div>
    <div class="stat"><div class="label">Bills today</div><div class="value">{{ data.sales_count }}</div></div>
    <div class="stat"><div class="label">Expiring in 30 days (batches)</div><div class="value">{{ data.expiring_30_days }}</div></div>
    <div class="stat"><div class="label">Expired, need write-off</div><div class="value" :style="{ color: data.expired_batches ? 'var(--bad)' : '' }">{{ data.expired_batches }}</div></div>
    <div class="stat">
      <div class="label">Transfers waiting</div>
      <div class="small" style="margin-top: 6px">
        <span class="badge REQUESTED">{{ data.transfers_waiting.REQUESTED }} requested</span>
        <span class="badge APPROVED">{{ data.transfers_waiting.APPROVED }} approved</span>
        <span class="badge DISPATCHED">{{ data.transfers_waiting.DISPATCHED }} on the way</span>
      </div>
    </div>
  </div>

  <div class="grid pos">
    <div class="panel">
      <h2>{{ auth.isHeadOffice ? 'Sales by branch (live)' : 'My branch (live)' }}</h2>
      <table>
        <thead><tr><th>Branch</th><th class="num">Bills</th><th class="num">Sales</th></tr></thead>
        <tbody>
          <tr v-for="b in data?.branches || []" :key="b.id" :class="{ flash: flashBranch === b.id }">
            <td>{{ b.name }} <span class="muted small">{{ b.code }}</span></td>
            <td class="num">{{ b.sales_count }}</td>
            <td class="num">{{ taka(b.sales_total) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="panel">
      <h2>Live activity</h2>
      <p v-if="!feed.length" class="muted small">Events from all your branches appear here as they happen.</p>
      <div v-for="(f, i) in feed" :key="i" class="small" style="padding: 6px 0; border-bottom: 1px solid var(--line)">
        <span class="muted">{{ f.at.toLocaleTimeString() }}</span> · {{ f.text }}
      </div>
    </div>
  </div>
</template>
