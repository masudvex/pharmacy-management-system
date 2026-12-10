<script setup>
import { ref, watch } from 'vue'
import api, { taka } from '../api'

const props = defineProps({ branch: { type: [Number, String], default: null } })
const emit = defineEmits(['pick'])
const q = ref('')
const results = ref([])

let t = null
watch(q, (value) => {
  clearTimeout(t)
  if (!value.trim()) { results.value = []; return }
  t = setTimeout(async () => {
    const params = { q: value, is_active: true, branch: props.branch || undefined }
    results.value = (await api.get('/products/', { params })).data.results
  }, 200)
})

function pick(p) {
  emit('pick', p)
  q.value = ''
  results.value = []
}
</script>

<template>
  <div>
    <input v-model="q" placeholder="Search product to add…" style="width: 100%" />
    <div v-if="results.length" class="search-results">
      <div v-for="p in results" :key="p.id" class="result" @click="pick(p)">
        <div style="flex: 1"><strong>{{ p.name }}</strong> {{ p.strength }} <span class="muted small">{{ p.generic_name }}</span></div>
        <span class="muted small">{{ taka(p.mrp) }}</span>
        <span v-if="p.stock !== undefined && p.stock !== null" class="small">· {{ p.stock }} here</span>
      </div>
    </div>
  </div>
</template>
