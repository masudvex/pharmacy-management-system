<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import api, { errorText, taka } from '../api'
import { useAuth } from '../stores/auth'
import { useLive } from '../stores/live'

const auth = useAuth()
const live = useLive()
const route = useRoute()
const router = useRouter()

const view = ref(route.path === '/shop/orders' ? 'orders' : 'shop')
const config = ref({ payment_methods: ['COD'], delivery_fee: 60, free_delivery_above: 1000, return_days: 3, return_deduction_pct: 10 })
const q = ref('')
const products = ref([])
const cart = ref(JSON.parse(localStorage.getItem('cart') || '[]')) // {product, quantity}
const showCart = ref(false)
const showAuth = ref(false)
const mode = ref('login')
const form = ref({ name: '', phone: '', password: '', address: '' })
const checkout = ref({ ship_name: '', ship_phone: '', ship_address: '', payment_method: 'COD', use_wallet: false, note: '' })
const rxFile = ref(null)
const error = ref('')
const ok = ref(route.query.order ? (route.query.paid === '1' ? `Payment received for ${route.query.order}. Thank you!` : `Payment for ${route.query.order} was not completed. You can pay again from My orders.`) : '')
const busy = ref(false)
const profile = ref(null)
const orders = ref([])
const open = ref(null)
const myReturns = ref([])
const ret = ref(null) // {order, qty:{itemId: n}, reason}

watch(cart, (c) => localStorage.setItem('cart', JSON.stringify(c)), { deep: true })

let t = null
async function search() {
  products.value = (await api.get('/shop/products/', { params: { q: q.value || undefined, page_size: 40 } })).data.results
}
watch(q, () => { clearTimeout(t); t = setTimeout(search, 250) })

function add(p) {
  const l = cart.value.find((x) => x.product.id === p.id)
  if (l) l.quantity = Math.min(l.quantity + 1, Math.max(p.in_stock, 1))
  else cart.value.push({ product: p, quantity: 1 })
  showCart.value = true
}
const subtotal = computed(() => cart.value.reduce((s, l) => s + Number(l.product.mrp) * l.quantity, 0))
const fee = computed(() => (subtotal.value >= Number(config.value.free_delivery_above) || !cart.value.length ? 0 : Number(config.value.delivery_fee)))
const total = computed(() => subtotal.value + fee.value)
const needsRx = computed(() => cart.value.some((l) => l.product.is_rx))
const walletUse = computed(() => (checkout.value.use_wallet && profile.value ? Math.min(Number(profile.value.wallet_balance), total.value) : 0))
const methodLabels = { COD: 'Cash on delivery', BKASH: 'bKash', NAGAD: 'Nagad', CARD: 'Card / mobile banking (SSLCommerz)' }

async function loadProfile() {
  if (!auth.user || auth.user.role !== 'CUSTOMER') { profile.value = null; return }
  profile.value = (await api.get('/shop/profile/')).data
  checkout.value.ship_name ||= profile.value.name
  checkout.value.ship_phone ||= profile.value.phone
  checkout.value.ship_address ||= profile.value.address
}
async function loadOrders() {
  if (!profile.value) return
  orders.value = (await api.get('/shop/orders/', { params: { page_size: 50 } })).data.results
  myReturns.value = (await api.get('/shop/returns/', { params: { page_size: 50 } })).data.results
  if (open.value) open.value = orders.value.find((o) => o.id === open.value.id) || null
}

async function submitAuth() {
  error.value = ''
  busy.value = true
  try {
    if (mode.value === 'register') {
      await api.post('/shop/register/', { name: form.value.name, phone: form.value.phone, password: form.value.password, address: form.value.address })
    }
    await auth.login(form.value.phone, form.value.password)
    if (auth.user.role !== 'CUSTOMER') { auth.logout(); throw new Error('Please use the staff login page.') }
    showAuth.value = false
    await loadProfile(); loadOrders()
  } catch (e) { error.value = e.response?.status === 401 ? 'Wrong phone or password.' : errorText(e) } finally { busy.value = false }
}
function logout() { auth.logout(); profile.value = null; orders.value = []; view.value = 'shop' }

async function placeOrder() {
  error.value = ''
  if (!profile.value) { showCart.value = false; showAuth.value = true; return }
  busy.value = true
  try {
    const fd = new FormData()
    fd.append('lines', JSON.stringify(cart.value.map((l) => ({ product: l.product.id, quantity: l.quantity }))))
    Object.entries(checkout.value).forEach(([k, v]) => fd.append(k, v))
    if (rxFile.value) fd.append('prescription', rxFile.value)
    const { data } = await api.post('/shop/orders/', fd)
    cart.value = []; rxFile.value = null; showCart.value = false
    if (data.redirect_url) { window.location.href = data.redirect_url; return }
    ok.value = data.payment_error
      ? `Order ${data.order.code} saved, but payment could not start: ${data.payment_error} Open My orders to try again within 30 minutes.`
      : `Order ${data.order.code} placed. We will call you if we need anything.`
    view.value = 'orders'; await loadProfile(); loadOrders()
  } catch (e) { error.value = errorText(e) } finally { busy.value = false }
}

async function payAgain(o) {
  try { window.location.href = (await api.post(`/shop/orders/${o.id}/pay/`)).data.redirect_url } catch (e) { error.value = errorText(e) }
}
async function cancelOrder(o) {
  if (!confirm(`Cancel ${o.code}?`)) return
  try { await api.post(`/shop/orders/${o.id}/cancel/`); loadOrders() } catch (e) { error.value = errorText(e) }
}

function startReturn(o) {
  ret.value = { order: o, qty: {}, reason: '' }
  error.value = ''
}
async function sendReturn() {
  error.value = ''
  const lines = Object.entries(ret.value.qty).filter(([, n]) => n > 0).map(([item, quantity]) => ({ item: Number(item), quantity }))
  try {
    await api.post(`/shop/orders/${ret.value.order.id}/return/`, { reason: ret.value.reason, lines })
    ret.value = null; open.value = null
    ok.value = 'Return request sent. We will review it and tell you what to do next.'
    loadOrders()
  } catch (e) { error.value = errorText(e) }
}
const returnable = (o) => o.status === 'DELIVERED' && o.delivered_at && (Date.now() - new Date(o.delivered_at)) / 864e5 <= config.value.return_days
const day = (d) => (d ? new Date(d).toLocaleString() : '')
const STEPS = ['PLACED', 'CONFIRMED', 'PACKED', 'OUT_FOR_DELIVERY', 'DELIVERED']
const stepNames = { PLACED: 'Placed', CONFIRMED: 'Confirmed', PACKED: 'Packed', OUT_FOR_DELIVERY: 'On the way', DELIVERED: 'Delivered' }

const offs = []
onMounted(async () => {
  config.value = (await api.get('/shop/config/')).data
  search()
  await loadProfile(); loadOrders()
  offs.push(live.on('online_order.updated', loadOrders), live.on('return.updated', loadOrders), live.on('reconnected', loadOrders))
})
onUnmounted(() => offs.forEach((o) => o()))
watch(view, (v) => router.replace(v === 'orders' ? '/shop/orders' : '/shop'))
</script>

<template>
  <div class="shop">
    <div class="shop-head">
      <div class="brand">💊 Online Pharmacy</div>
      <button class="btn" :class="{ light: view !== 'shop' }" @click="view = 'shop'">Shop</button>
      <button v-if="profile" class="btn" :class="{ light: view !== 'orders' }" @click="view = 'orders'; loadOrders()">My orders</button>
      <span class="spacer" />
      <span v-if="profile" class="small muted">{{ profile.name }} · wallet {{ taka(profile.wallet_balance) }}</span>
      <button v-if="profile" class="btn ghost small" @click="logout">Log out</button>
      <button v-else class="btn light" @click="showAuth = true">Log in / Sign up</button>
      <button class="btn" @click="showCart = true">Cart ({{ cart.length }})</button>
    </div>
    <div v-if="ok" class="success">{{ ok }} <a href="#" @click.prevent="ok = ''">dismiss</a></div>
    <div v-if="error && !showCart && !showAuth && !ret" class="error">{{ error }}</div>

    <div v-if="view === 'shop'">
      <input v-model="q" placeholder="Search medicine or generic name…" style="width: 100%; margin-bottom: 12px" />
      <div class="product-grid">
        <div v-for="p in products" :key="p.id" class="product">
          <strong>{{ p.name }} {{ p.strength }}</strong>
          <span class="muted small">{{ p.generic_name }} · {{ p.manufacturer_name }}</span>
          <div class="row"><span v-if="p.is_rx" class="badge warn">Prescription needed</span><span class="badge" :class="p.in_stock > 0 ? 'ok' : 'bad'">{{ p.in_stock > 0 ? 'In stock' : 'Out of stock' }}</span></div>
          <div class="price">{{ taka(p.mrp) }}</div>
          <button class="btn light" :disabled="p.in_stock <= 0" @click="add(p)">Add to cart</button>
        </div>
      </div>
      <p class="muted small" style="margin-top: 16px">Free delivery over {{ taka(config.free_delivery_above) }}, otherwise {{ taka(config.delivery_fee) }}. Returns within {{ config.return_days }} days of delivery ({{ config.return_deduction_pct }}% deducted). Medicines that need refrigeration, are opened, or expire within 30 days cannot be returned.</p>
    </div>

    <div v-if="view === 'orders'">
      <div class="panel">
        <table>
          <thead><tr><th>Order</th><th>Date</th><th>Status</th><th>Payment</th><th class="num">Total</th></tr></thead>
          <tbody>
            <tr v-for="o in orders" :key="o.id" class="clickable" @click="open = o">
              <td>{{ o.code }}</td><td class="small">{{ day(o.created_at) }}</td>
              <td><span class="badge" :class="o.status">{{ o.status_label }}</span></td>
              <td class="small">{{ o.payment_method_label }} · {{ o.payment_status }}</td><td class="num">{{ taka(o.total) }}</td>
            </tr>
            <tr v-if="!orders.length"><td colspan="5" class="muted">No orders yet.</td></tr>
          </tbody>
        </table>
      </div>
      <div v-if="myReturns.length" class="panel">
        <h2>My returns</h2>
        <table>
          <tr v-for="r in myReturns" :key="r.id">
            <td>{{ r.code }}</td><td class="small">{{ r.ref }}</td><td><span class="badge" :class="r.status">{{ r.status_label }}</span></td>
            <td class="num">{{ taka(r.refund_amount) }}</td><td class="small muted">{{ r.staff_note }}</td>
          </tr>
        </table>
      </div>
    </div>
  </div>

  <!-- cart & checkout -->
  <div v-if="showCart" class="modal-bg" @click.self="showCart = false">
    <div class="drawer">
      <div class="row"><h2>Your cart</h2><span class="spacer" /><button class="btn ghost small" @click="showCart = false">Close</button></div>
      <p v-if="!cart.length" class="muted">Your cart is empty.</p>
      <table v-else>
        <tr v-for="(l, i) in cart" :key="l.product.id">
          <td>{{ l.product.name }} {{ l.product.strength }}<span v-if="l.product.is_rx" class="badge warn" style="margin-left: 6px">Rx</span></td>
          <td class="num"><input v-model.number="l.quantity" type="number" min="1" max="500" class="qty" /></td>
          <td class="num">{{ taka(l.product.mrp * l.quantity) }}</td>
          <td><button class="btn ghost small" @click="cart.splice(i, 1)">✕</button></td>
        </tr>
      </table>
      <div v-if="cart.length">
        <div class="totals">
          <div><span>Subtotal</span><span>{{ taka(subtotal) }}</span></div>
          <div><span>Delivery</span><span>{{ fee ? taka(fee) : 'Free' }}</span></div>
          <div v-if="walletUse"><span>Wallet</span><span>−{{ taka(walletUse) }}</span></div>
          <div class="grand"><span>To pay</span><span>{{ taka(total - walletUse) }}</span></div>
        </div>
        <div v-if="error" class="error">{{ error }}</div>
        <div v-if="!profile" class="panel"><p>Please log in to place your order.</p><button class="btn" @click="showCart = false; showAuth = true">Log in / Sign up</button></div>
        <div v-else class="grid" style="gap: 10px">
          <label>Deliver to (name)<input v-model="checkout.ship_name" /></label>
          <label>Mobile<input v-model="checkout.ship_phone" placeholder="01XXXXXXXXX" /></label>
          <label>Full address<textarea v-model="checkout.ship_address" rows="2" /></label>
          <label>Payment
            <select v-model="checkout.payment_method"><option v-for="m in config.payment_methods" :key="m" :value="m">{{ methodLabels[m] }}</option></select>
          </label>
          <p v-if="config.mock_payments && checkout.payment_method !== 'COD'" class="small muted">Test mode: you will see a pretend payment page.</p>
          <label v-if="needsRx" style="color: var(--warn)">Upload prescription (JPG, PNG or PDF) — required
            <input type="file" accept="image/*,application/pdf" @change="rxFile = $event.target.files[0]" />
          </label>
          <label v-if="profile.wallet_balance > 0" class="row"><input v-model="checkout.use_wallet" type="checkbox" /> Use wallet balance ({{ taka(profile.wallet_balance) }})</label>
          <label>Note (optional)<input v-model="checkout.note" /></label>
          <button class="btn big" :disabled="busy" @click="placeOrder">{{ busy ? 'Please wait…' : checkout.payment_method === 'COD' ? 'Place order' : 'Place order and pay' }}</button>
        </div>
      </div>
    </div>
  </div>

  <!-- login / signup -->
  <div v-if="showAuth" class="modal-bg" @click.self="showAuth = false">
    <form class="modal" style="width: 360px" @submit.prevent="submitAuth">
      <h2>{{ mode === 'login' ? 'Log in' : 'Create account' }}</h2>
      <div v-if="error" class="error">{{ error }}</div>
      <div class="grid" style="gap: 10px">
        <label v-if="mode === 'register'">Your name<input v-model="form.name" required /></label>
        <label>Mobile number<input v-model="form.phone" placeholder="01XXXXXXXXX" required /></label>
        <label>Password<input v-model="form.password" type="password" minlength="8" required /></label>
        <label v-if="mode === 'register'">Address (optional)<input v-model="form.address" /></label>
        <button class="btn big" :disabled="busy">{{ mode === 'login' ? 'Log in' : 'Sign up' }}</button>
        <a href="#" class="small" @click.prevent="mode = mode === 'login' ? 'register' : 'login'; error = ''">{{ mode === 'login' ? 'New here? Create an account' : 'Have an account? Log in' }}</a>
      </div>
    </form>
  </div>

  <!-- order detail -->
  <div v-if="open" class="modal-bg" @click.self="open = null">
    <div class="modal">
      <div class="row"><h2>{{ open.code }}</h2><span class="badge" :class="open.status">{{ open.status_label }}</span><span class="spacer" /><button class="btn ghost small" @click="open = null">Close</button></div>
      <div v-if="STEPS.includes(open.status)" class="steps"><span v-for="s in STEPS" :key="s" class="step" :class="{ on: STEPS.indexOf(s) <= STEPS.indexOf(open.status) }">{{ stepNames[s] }}</span></div>
      <div v-if="open.rx_status === 'PENDING'" class="badge warn">A pharmacist is checking your prescription</div>
      <div v-if="open.rx_status === 'REJECTED'" class="error">Prescription not accepted. {{ open.rx_note }}</div>
      <p class="small muted">{{ open.ship_name }} · {{ open.ship_phone }} · {{ open.ship_address }}</p>
      <table>
        <tr v-for="l in open.lines" :key="l.id"><td>{{ l.product_name }}</td><td class="num">{{ l.quantity }} × {{ taka(l.unit_price) }}</td><td class="num">{{ taka(l.unit_price * l.quantity) }}</td></tr>
      </table>
      <div class="totals">
        <div><span>Delivery</span><span>{{ taka(open.delivery_fee) }}</span></div>
        <div v-if="Number(open.wallet_used)"><span>Wallet used</span><span>−{{ taka(open.wallet_used) }}</span></div>
        <div class="grand"><span>Total</span><span>{{ taka(open.total) }}</span></div>
        <div v-if="Number(open.amount_due_on_delivery)"><span>Pay the rider</span><span>{{ taka(open.amount_due_on_delivery) }}</span></div>
      </div>
      <div v-if="error" class="error">{{ error }}</div>
      <div class="row">
        <button v-if="open.status === 'PENDING_PAYMENT'" class="btn" @click="payAgain(open)">Pay now</button>
        <button v-if="['PENDING_PAYMENT', 'PLACED'].includes(open.status)" class="btn danger" @click="cancelOrder(open)">Cancel order</button>
        <button v-if="returnable(open)" class="btn light" @click="startReturn(open)">Return items</button>
      </div>
      <p v-if="open.status === 'DELIVERED' && !returnable(open)" class="small muted">The {{ config.return_days }}-day return period has ended.</p>
    </div>
  </div>

  <!-- return form -->
  <div v-if="ret" class="modal-bg" @click.self="ret = null">
    <div class="modal">
      <h2>Return items from {{ ret.order.code }}</h2>
      <p class="small muted">Refund = item price minus {{ config.return_deduction_pct }}%. Delivery fee is not refunded. We check the goods before refunding.</p>
      <div v-if="error" class="error">{{ error }}</div>
      <table>
        <template v-for="l in ret.order.lines" :key="l.id">
          <tr v-for="i in l.items" :key="i.id">
            <td>{{ l.product_name }} <span class="muted small">batch {{ i.batch_no }}</span><div v-if="!l.is_returnable" class="small" style="color: var(--bad)">Cannot be returned</div></td>
            <td class="num"><input v-model.number="ret.qty[i.id]" type="number" min="0" :max="i.quantity - i.returned_quantity" class="qty" :disabled="!l.is_returnable || i.quantity === i.returned_quantity" /> / {{ i.quantity - i.returned_quantity }}</td>
          </tr>
        </template>
      </table>
      <label style="margin-top: 10px">Reason<input v-model="ret.reason" placeholder="e.g. wrong item, damaged" /></label>
      <div class="row" style="margin-top: 12px"><button class="btn" @click="sendReturn">Send return request</button><button class="btn ghost" @click="ret = null">Cancel</button></div>
    </div>
  </div>
</template>
