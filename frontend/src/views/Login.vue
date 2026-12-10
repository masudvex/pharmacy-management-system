<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuth } from '../stores/auth'
import { errorText } from '../api'

const auth = useAuth()
const router = useRouter()
const username = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  busy.value = true
  error.value = ''
  try {
    await auth.login(username.value, password.value)
    router.push(auth.user.role === 'CUSTOMER' ? '/shop' : auth.user.role === 'RIDER' ? '/online-orders' : auth.user.role === 'VENDOR' ? '/portal' : auth.user.role === 'CASHIER' ? '/pos' : '/')
  } catch (e) {
    error.value = e.response?.status === 401 ? 'Wrong username or password.' : errorText(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="login-wrap">
    <form class="panel login" @submit.prevent="submit">
      <h1>💊 Pharmacy login</h1>
      <div v-if="error" class="error">{{ error }}</div>
      <label>Username <input v-model="username" autocomplete="username" autofocus required /></label>
      <label>Password <input v-model="password" type="password" autocomplete="current-password" required /></label>
      <button class="btn big" :disabled="busy">{{ busy ? 'Signing in…' : 'Sign in' }}</button>
    </form>
  </div>
</template>
