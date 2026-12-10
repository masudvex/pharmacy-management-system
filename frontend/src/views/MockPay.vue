<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import api, { errorText } from '../api'

// TEST ONLY: stands in for the bKash / card page while PAYMENT_GATEWAY_MODE=mock.
const route = useRoute()
const router = useRouter()
const error = ref('')

async function finish(result) {
  try {
    const { data } = await api.post('/shop/pay/mock/complete/', { tran_id: route.query.tran_id, result })
    router.push(`/shop/orders?order=${data.order}&paid=${data.paid ? 1 : 0}`)
  } catch (e) { error.value = errorText(e) }
}
</script>

<template>
  <div class="login-wrap">
    <div class="panel login">
      <h1>Test payment page</h1>
      <p class="muted small">This is a pretend payment screen for testing. Real bKash / card pages replace it when the system goes live.</p>
      <div v-if="error" class="error">{{ error }}</div>
      <button class="btn big" @click="finish('success')">Pay successfully</button>
      <button class="btn big danger" @click="finish('fail')">Fail the payment</button>
    </div>
  </div>
</template>
