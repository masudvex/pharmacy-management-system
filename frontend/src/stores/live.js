import { defineStore } from 'pinia'
import { tokens } from '../api'

// One WebSocket per browser tab. Screens subscribe with live.on('stock.changed', fn).
const listeners = new Map()
let socket = null
let retry = 0
let pingTimer = null
let wanted = false

export const useLive = defineStore('live', {
  state: () => ({ connected: false, toasts: [] }),
  actions: {
    connect() {
      wanted = true
      if (socket && socket.readyState <= 1) return
      if (!tokens.access) return
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      socket = new WebSocket(`${proto}://${location.host}/ws/events/?token=${tokens.access}`)

      socket.onopen = () => {
        this.connected = true
        retry = 0
        pingTimer = setInterval(() => socket?.readyState === 1 && socket.send('{"type":"ping"}'), 25000)
        // After a reconnect, screens reload their data in case they missed events.
        this.emit('reconnected', {})
      }
      socket.onmessage = (msg) => {
        const { event, data } = JSON.parse(msg.data)
        this.emit(event, data)
        this.toastFor(event, data)
      }
      socket.onclose = () => {
        this.connected = false
        clearInterval(pingTimer)
        socket = null
        if (wanted) setTimeout(() => this.connect(), Math.min(30000, 1000 * 2 ** retry++))
      }
    },
    disconnect() {
      wanted = false
      socket?.close()
    },
    reconnectWithNewToken() {
      if (socket) socket.close() // onclose reconnects with the fresh token
    },
    on(event, fn) {
      if (!listeners.has(event)) listeners.set(event, new Set())
      listeners.get(event).add(fn)
      return () => listeners.get(event)?.delete(fn)
    },
    emit(event, data) {
      listeners.get(event)?.forEach((fn) => fn(data))
      listeners.get('*')?.forEach((fn) => fn({ event, data }))
    },
    toast(text, kind = 'info') {
      const id = Date.now() + Math.random()
      this.toasts.push({ id, text, kind })
      setTimeout(() => { this.toasts = this.toasts.filter((t) => t.id !== id) }, 6000)
    },
    toastFor(event, data) {
      if (event === 'transfer.updated') this.toast(`Transfer ${data.code} ${data.action}`, 'info')
      if (event === 'online_order.updated' && !['placed'].includes(data.action)) this.toast(`Online order ${data.code}: ${data.action.replace(/_/g, ' ')}`, 'info')
      if (event === 'return.updated') this.toast(`Return ${data.code}: ${data.action}`, 'info')
      if (event === 'vendor_order.updated') this.toast(`Vendor order ${data.code} ${data.action}`, 'info')
      if (event === 'vendor.payment') this.toast(`Payment received from vendor`, 'info')
      if (event === 'alert.vendor_overdue') this.toast(`${data.vendor_name}: overdue ৳${data.overdue}`, 'warn')
      if (event === 'alert.low_stock') this.toast(`${data.branch_code}: ${data.count} products at or below reorder level`, 'warn')
      if (event === 'alert.expiry' && data.expired) this.toast(`${data.branch_code}: ${data.expired} expired batches need write-off`, 'warn')
    },
  },
})
