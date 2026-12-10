<script setup>
import { taka } from '../api'

defineProps({ sale: { type: Object, required: true } })
defineEmits(['close'])

const print = () => window.print()
</script>

<template>
  <div class="modal-bg" @click.self="$emit('close')">
    <div class="modal" style="width: 380px">
      <div style="text-align: center">
        <strong>{{ sale.branch_name }}</strong>
        <div class="small muted">Invoice {{ sale.invoice_no }}</div>
        <div class="small muted">{{ new Date(sale.created_at).toLocaleString() }} · {{ sale.cashier_name }}</div>
      </div>
      <table style="margin: 12px 0">
        <tr v-for="l in sale.lines" :key="l.id">
          <td>{{ l.product_name }}<div class="small muted">Batch {{ l.batch_no }} · exp {{ l.expiry_date }}</div></td>
          <td class="num">{{ l.quantity }} × {{ taka(l.unit_price) }}</td>
          <td class="num">{{ taka(l.line_total) }}</td>
        </tr>
      </table>
      <div class="totals">
        <div><span>Subtotal</span><span>{{ taka(sale.subtotal) }}</span></div>
        <div v-if="Number(sale.discount_amount)"><span>Discount</span><span>−{{ taka(sale.discount_amount) }}</span></div>
        <div class="grand"><span>Total</span><span>{{ taka(sale.total) }}</span></div>
        <div><span>Paid ({{ sale.payment_method_label }})</span><span>{{ taka(sale.paid_amount) }}</span></div>
        <div v-if="Number(sale.change_amount)"><span>Change</span><span>{{ taka(sale.change_amount) }}</span></div>
      </div>
      <p v-if="sale.note" class="small" style="text-align: center; color: var(--warn)">{{ sale.note }}</p>
      <p class="small muted" style="text-align: center">Returns accepted within 3 days with receipt (10% deduction).</p>
      <div class="row no-print">
        <button class="btn" @click="print">Print</button>
        <span class="spacer" />
        <button class="btn ghost" @click="$emit('close')">New sale</button>
      </div>
    </div>
  </div>
</template>
