import { createRouter, createWebHistory } from 'vue-router'
import { useAuth } from './stores/auth'

const HO = ['OWNER', 'MANAGER_HO', 'WAREHOUSE', 'ACCOUNTANT']

const routes = [
  { path: '/login', component: () => import('./views/Login.vue'), meta: { public: true } },
  { path: '/shop', component: () => import('./views/Shop.vue'), meta: { public: true } },
  { path: '/shop/orders', component: () => import('./views/Shop.vue'), meta: { public: true } },
  { path: '/pay/mock', component: () => import('./views/MockPay.vue'), meta: { public: true } },
  { path: '/', component: () => import('./views/Dashboard.vue') },
  { path: '/online-orders', component: () => import('./views/OnlineOrders.vue'), meta: { roles: ['OWNER', 'MANAGER_HO', 'WAREHOUSE', 'ACCOUNTANT', 'BRANCH_MANAGER', 'CASHIER', 'RIDER'] } },
  { path: '/returns', component: () => import('./views/Returns.vue'), meta: { roles: ['OWNER', 'MANAGER_HO', 'BRANCH_MANAGER', 'ACCOUNTANT'] } },
  { path: '/pos', component: () => import('./views/POS.vue'), meta: { roles: ['CASHIER', 'BRANCH_MANAGER', 'OWNER', 'MANAGER_HO'] } },
  { path: '/reports', component: () => import('./views/Reports.vue'), meta: { roles: ['OWNER', 'MANAGER_HO', 'ACCOUNTANT', 'BRANCH_MANAGER'] } },
  { path: '/sales', component: () => import('./views/Sales.vue') },
  { path: '/stock', component: () => import('./views/Stock.vue') },
  { path: '/transfers', component: () => import('./views/Transfers.vue') },
  { path: '/vendors', component: () => import('./views/Vendors.vue'), meta: { roles: ['OWNER', 'MANAGER_HO', 'ACCOUNTANT', 'WAREHOUSE'] } },
  { path: '/vendor-orders', component: () => import('./views/VendorOrders.vue'), meta: { roles: ['OWNER', 'MANAGER_HO', 'ACCOUNTANT', 'WAREHOUSE'] } },
  { path: '/portal', component: () => import('./views/VendorPortal.vue'), meta: { roles: ['VENDOR'] } },
  { path: '/receive', component: () => import('./views/ReceiveStock.vue'), meta: { roles: ['OWNER', 'MANAGER_HO', 'WAREHOUSE'] } },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({ history: createWebHistory(), routes })

router.beforeEach(async (to) => {
  const auth = useAuth()
  if (!auth.user) await auth.loadMe()
  if (to.meta.public) return true
  if (!auth.user) return '/login'
  if (auth.user.role === 'CUSTOMER') return '/shop'
  if (auth.user.role === 'RIDER') return to.path === '/online-orders' ? true : '/online-orders'
  // Vendor logins only ever see the vendor portal.
  if (auth.user.role === 'VENDOR') return to.path === '/portal' ? true : '/portal'
  if (to.meta.roles && !to.meta.roles.includes(auth.user.role) && !auth.user.is_head_office) return '/'
  return true
})

export { HO }
export default router
