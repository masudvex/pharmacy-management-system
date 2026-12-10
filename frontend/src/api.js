import axios from 'axios'

// Tokens live in localStorage so a page refresh keeps the user logged in.
export const tokens = {
  get access() { return localStorage.getItem('access') },
  get refresh() { return localStorage.getItem('refresh') },
  set(access, refresh) {
    localStorage.setItem('access', access)
    if (refresh) localStorage.setItem('refresh', refresh)
  },
  clear() {
    localStorage.removeItem('access')
    localStorage.removeItem('refresh')
  },
}

const api = axios.create({ baseURL: '/api/v1' })

api.interceptors.request.use((config) => {
  if (tokens.access) config.headers.Authorization = `Bearer ${tokens.access}`
  return config
})

// When the access token expires, refresh it once and retry the request.
let refreshing = null
api.interceptors.response.use(
  (res) => res,
  async (error) => {
    const original = error.config
    if (error.response?.status === 401 && tokens.refresh && !original._retry && !original.url.includes('/auth/')) {
      original._retry = true
      refreshing = refreshing || axios
        .post('/api/v1/auth/refresh/', { refresh: tokens.refresh })
        .then(({ data }) => tokens.set(data.access, data.refresh))
        .finally(() => { refreshing = null })
      try {
        await refreshing
        window.dispatchEvent(new Event('tokens-refreshed'))
        return api(original)
      } catch {
        tokens.clear()
        window.location.href = '/login'
      }
    }
    return Promise.reject(error)
  },
)

// Turn a DRF error response into one readable line.
export function errorText(error) {
  const data = error?.response?.data
  if (!data) return error?.message || 'Network error'
  if (typeof data === 'string') return data
  if (data.detail) return data.detail
  return Object.entries(data)
    .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(' ') : JSON.stringify(v)}`)
    .join(' · ')
}

export function taka(value) {
  const n = Number(value || 0)
  return '৳' + n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

export default api
