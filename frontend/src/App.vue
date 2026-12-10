<script setup>
import { computed, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from './stores/auth'
import { useLive } from './stores/live'

const auth = useAuth()
const live = useLive()
const route = useRoute()
const router = useRouter()

const nav = computed(() => {
  if (auth.user?.role === 'VENDOR') return [{ to: '/portal', label: 'My account & orders' }]
  const items = [{ to: '/', label: 'Dashboard' }]
  if (auth.user?.branch && auth.can('CASHIER', 'BRANCH_MANAGER', 'OWNER', 'MANAGER_HO')) items.push({ to: '/pos', label: 'POS / Billing' })
  items.push({ to: '/sales', label: 'Sales' }, { to: '/stock', label: 'Stock' }, { to: '/transfers', label: 'Transfers' })
  if (auth.can('OWNER', 'MANAGER_HO', 'WAREHOUSE', 'ACCOUNTANT')) items.push({ to: '/vendor-orders', label: 'Vendor orders' }, { to: '/vendors', label: 'Vendors & dues' })
  if (auth.can('RIDER')) return [{ to: '/online-orders', label: 'My deliveries' }]
  items.push({ to: '/online-orders', label: 'Online orders' })
  if (auth.can('OWNER', 'MANAGER_HO', 'BRANCH_MANAGER', 'ACCOUNTANT')) items.push({ to: '/reports', label: 'Reports' })
  if (auth.can('OWNER', 'MANAGER_HO', 'BRANCH_MANAGER', 'ACCOUNTANT')) items.push({ to: '/returns', label: 'Returns & refunds' })
  if (auth.can('OWNER', 'MANAGER_HO', 'WAREHOUSE')) items.push({ to: '/receive', label: 'Receive stock' })
  return items
})

watch(() => auth.loggedIn, (yes) => (yes ? live.connect() : live.disconnect()), { immediate: true })

const onRefreshed = () => live.reconnectWithNewToken()
onMounted(() => window.addEventListener('tokens-refreshed', onRefreshed))
onUnmounted(() => window.removeEventListener('tokens-refreshed', onRefreshed))

function logout() {
  auth.logout()
  router.push('/login')
}
</script>

<template>
  <div v-if="auth.loggedIn && !route.meta.public" class="shell">
    <aside class="sidebar">
      <div class="brand">💊 Pharmacy</div>
      <nav>
        <RouterLink v-for="n in nav" :key="n.to" :to="n.to" class="nav-link">{{ n.label }}</RouterLink>
      </nav>
      <div class="me">
        <div class="me-name">{{ auth.user.first_name || auth.user.username }}</div>
        <div class="muted small">{{ auth.user.role_label }}<span v-if="auth.user.branch"> · {{ auth.user.branch.code }}</span></div>
        <div class="small live-dot" :class="{ on: live.connected }">{{ live.connected ? 'Live' : 'Reconnecting…' }}</div>
        <button class="btn ghost small" @click="logout">Log out</button>
      </div>
    </aside>
    <main class="content"><RouterView /></main>
  </div>
  <RouterView v-else />

  <div class="toasts">
    <div v-for="t in live.toasts" :key="t.id" class="toast" :class="t.kind">{{ t.text }}</div>
  </div>
</template>
