<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import api, { errorText, taka } from '../api'
import { useAuth } from '../stores/auth'
import { useLive } from '../stores/live'

const auth = useAuth()
const live = useLive()

const today = new Date()
const iso = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
const from = ref(iso(new Date(today.getFullYear(), today.getMonth(), 1)))
const to = ref(iso(today))
const branch = ref('')
const groupBy = ref('day')
const branches = ref([])
const list = ref([])
const slug = ref('sales-summary')
const report = ref(null)
const overview = ref(null)
const error = ref('')
const loading = ref(false)

const params = computed(() => {
  const p = { from: from.value, to: to.value }
  if (branch.value) p.branch = branch.value
  if (slug.value === 'sales-summary') p.group_by = groupBy.value
  return p
})

async function loadOverview() {
  try { overview.value = (await api.get('/reports/overview/', { params: branch.value ? { branch: branch.value } : {} })).data } catch (e) { error.value = errorText(e) }
}
async function loadReport() {
  error.value = ''
  loading.value = true
  try { report.value = (await api.get(`/reports/${slug.value}/`, { params: params.value })).data } catch (e) { error.value = errorText(e); report.value = null } finally { loading.value = false }
}
async function download(fmt) {
  try {
    const res = await api.get(`/reports/${slug.value}/`, { params: { ...params.value, format: fmt }, responseType: 'blob' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(res.data)
    a.download = `${slug.value}-${from.value}-to-${to.value}.${fmt}`
    a.click()
    URL.revokeObjectURL(a.href)
  } catch (e) { error.value = 'Could not download the file.' }
}

onMounted(async () => {
  list.value = (await api.get('/reports/')).data
  if (auth.isHeadOffice) branches.value = (await api.get('/branches/')).data
  await Promise.all([loadOverview(), loadReport()])
})
watch([slug, from, to, branch, groupBy], loadReport)
watch(branch, loadOverview)

// a new sale anywhere: refresh the owner's numbers (at most once every 10 seconds)
let last = 0
live.on('sale.created', () => { if (Date.now() - last > 10000) { last = Date.now(); loadOverview() } })

const cell = (row, col) => {
  const v = row[col.key]
  if (v === null || v === undefined || v === '') return col.type === 'pct' ? '-' : ''
  if (col.type === 'money') return taka(v)
  if (col.type === 'pct') return `${Number(v).toFixed(1)}%`
  if (col.type === 'int') return Number(v).toLocaleString('en-IN')
  return v
}
const isNum = (c) => c.type !== 'text' && c.type !== 'date'

// --- charts (plain SVG, no library) ---
const W = 640, H = 170, PAD = 28
const maxRev = computed(() => Math.max(1, ...(overview.value?.series || []).map((d) => Number(d.revenue))))
const bars = computed(() => {
  const s = overview.value?.series || []
  const bw = (W - PAD) / Math.max(1, s.length)
  return s.map((d, i) => {
    const h = (Number(d.revenue) / maxRev.value) * (H - PAD)
    const ph = Math.max(0, (Number(d.profit) / maxRev.value) * (H - PAD))
    return { x: PAD + i * bw, w: bw * 0.7, y: H - 18 - h, h, py: H - 18 - ph, ph, date: d.date, revenue: d.revenue, profit: d.profit }
  })
})
const maxBranch = computed(() => Math.max(1, ...(overview.value?.branches || []).map((b) => Number(b.revenue))))
const change = computed(() => {
  const o = overview.value
  if (!o || !Number(o.yesterday)) return null
  return ((Number(o.today) - Number(o.yesterday)) / Number(o.yesterday)) * 100
})
</script>

<template>
  <h1>Reports</h1>
  <div v-if="error" class="error">{{ error }}</div>

  <div v-if="overview" class="grid" style="grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); margin-bottom: 14px">
    <div class="stat"><div class="label">Sales today</div><div class="value">{{ taka(overview.today) }}</div>
      <div v-if="change !== null" class="small" :style="{ color: change >= 0 ? 'var(--brand)' : 'var(--bad)' }">{{ change >= 0 ? '▲' : '▼' }} {{ Math.abs(change).toFixed(0) }}% vs yesterday</div></div>
    <div class="stat"><div class="label">This month</div><div class="value">{{ taka(overview.month) }}</div><div class="small muted">Profit {{ taka(overview.month_profit) }}</div></div>
    <template v-if="overview.stock_cost !== undefined">
      <div class="stat"><div class="label">Stock value (cost)</div><div class="value">{{ taka(overview.stock_cost) }}</div>
        <div class="small" style="color: var(--warn)">{{ taka(overview.expiry_risk) }} expired or expiring in 30 days</div></div>
      <div class="stat"><div class="label">Vendors owe us</div><div class="value">{{ taka(overview.vendor_dues) }}</div>
        <div class="small" style="color: var(--bad)">{{ taka(overview.vendor_overdue) }} late</div></div>
    </template>
  </div>

  <div v-if="overview" class="grid" style="grid-template-columns: 2fr 1fr; margin-bottom: 14px">
    <div class="panel">
      <h2>Last 30 days <span class="muted small">revenue (light) and profit (dark)</span></h2>
      <svg :viewBox="`0 0 ${W} ${H}`" width="100%" role="img" aria-label="Daily revenue and profit for the last 30 days">
        <text :x="2" :y="12" font-size="10" fill="currentColor" opacity="0.6">{{ taka(maxRev) }}</text>
        <line :x1="PAD" :x2="W" :y1="H - 18" :y2="H - 18" stroke="currentColor" opacity="0.2" />
        <g v-for="b in bars" :key="b.date">
          <title>{{ b.date }}: revenue {{ taka(b.revenue) }}, profit {{ taka(b.profit) }}</title>
          <rect :x="b.x" :y="b.y" :width="b.w" :height="b.h" fill="var(--brand)" opacity="0.35" />
          <rect :x="b.x" :y="b.py" :width="b.w" :height="b.ph" fill="var(--brand)" />
        </g>
        <text :x="PAD" :y="H - 4" font-size="10" fill="currentColor" opacity="0.6">{{ overview.series[0]?.date }}</text>
        <text :x="W" :y="H - 4" font-size="10" text-anchor="end" fill="currentColor" opacity="0.6">{{ overview.series[overview.series.length - 1]?.date }}</text>
      </svg>
    </div>
    <div class="panel">
      <h2>Top branches <span class="muted small">this month</span></h2>
      <div v-for="b in overview.branches" :key="b.branch" style="margin-bottom: 6px">
        <div class="row small"><span>{{ b.branch }}</span><span class="spacer" /><span class="num">{{ taka(b.revenue) }}</span></div>
        <div style="height: 6px; background: var(--line); border-radius: 3px"><div :style="{ width: (Number(b.revenue) / maxBranch) * 100 + '%', height: '6px', background: 'var(--brand)', borderRadius: '3px' }" /></div>
      </div>
      <div class="small muted" style="margin-top: 10px">
        <span v-for="c in overview.channels" :key="c.channel" style="margin-right: 12px">{{ c.channel }} {{ taka(c.revenue) }}</span>
      </div>
    </div>
  </div>

  <div class="panel">
    <div class="row" style="flex-wrap: wrap; gap: 10px">
      <select v-model="slug"><option v-for="r in list" :key="r.slug" :value="r.slug">{{ r.title }}</option></select>
      <label class="small">From <input v-model="from" type="date" /></label>
      <label class="small">To <input v-model="to" type="date" /></label>
      <select v-if="auth.isHeadOffice" v-model="branch"><option value="">All branches</option><option v-for="b in branches" :key="b.id" :value="b.id">{{ b.name }}</option></select>
      <select v-if="slug === 'sales-summary'" v-model="groupBy"><option value="day">By day</option><option value="branch">By branch</option><option value="channel">By channel</option></select>
      <span class="spacer" />
      <button class="btn ghost small" @click="download('xlsx')">Excel</button>
      <button class="btn ghost small" @click="download('pdf')">PDF</button>
      <button class="btn ghost small" @click="download('csv')">CSV</button>
    </div>
    <p v-if="loading" class="muted">Loading…</p>
    <template v-if="report">
      <h2 style="margin-top: 14px">{{ report.title }}</h2>
      <p class="muted small">{{ report.subtitle }}</p>
      <p v-if="!report.rows.length" class="muted">No data for this period.</p>
      <div v-else style="overflow-x: auto">
        <table>
          <thead><tr><th v-for="c in report.columns" :key="c.key" :class="{ num: isNum(c) }">{{ c.label }}</th></tr></thead>
          <tbody>
            <tr v-for="(r, i) in report.rows" :key="i"><td v-for="c in report.columns" :key="c.key" :class="{ num: isNum(c) }">{{ cell(r, c) }}</td></tr>
          </tbody>
          <tfoot v-if="report.totals"><tr><th v-for="c in report.columns" :key="c.key" :class="{ num: isNum(c) }">{{ cell(report.totals, c) }}</th></tr></tfoot>
        </table>
      </div>
    </template>
  </div>
</template>
