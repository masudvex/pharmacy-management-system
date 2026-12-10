import { defineStore } from 'pinia'
import api, { tokens } from '../api'

export const useAuth = defineStore('auth', {
  state: () => ({ user: null }),
  getters: {
    loggedIn: (s) => !!s.user,
    isHeadOffice: (s) => !!s.user?.is_head_office,
    role: (s) => s.user?.role,
    can: (s) => (...roles) => !!s.user && roles.includes(s.user.role),
  },
  actions: {
    async login(username, password) {
      const { data } = await api.post('/auth/login/', { username, password })
      tokens.set(data.access, data.refresh)
      await this.loadMe()
    },
    async loadMe() {
      if (!tokens.access) return null
      try {
        const { data } = await api.get('/auth/me/')
        this.user = data
      } catch {
        this.user = null
      }
      return this.user
    },
    logout() {
      tokens.clear()
      this.user = null
    },
  },
})
