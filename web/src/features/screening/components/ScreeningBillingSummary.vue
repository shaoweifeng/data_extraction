<template>
  <div class="screening-billing" :class="{ 'is-insufficient': billing.sufficient === false }" aria-live="polite">
    <div class="billing-totals">
      <span class="billing-number"><i class="fas fa-coins" aria-hidden="true"></i>可用积分 <strong>{{ billing.balance ?? '…' }}</strong></span>
      <template v-if="refCount > 0 && !billing.isUnlimited">
        <span class="billing-number">预计消耗 <strong>{{ billing.baseEstimated ?? '…' }}</strong></span>
        <span class="billing-number billing-hold">{{ billing.reservationEnabled === false ? '启动所需积分' : '预占积分' }} <strong>{{ billing.estimated ?? '…' }}</strong></span>
      </template>
      <span v-if="billing.isUnlimited" class="billing-context">管理员免费使用</span>
      <span v-else-if="refCount > 0" class="billing-context">{{ refCount.toLocaleString() }} 篇 · {{ modelCount }} 个模型</span>
      <span v-if="billing.sufficient === false" class="billing-warning"><i class="fas fa-circle-exclamation" aria-hidden="true"></i>可用积分不足</span>
    </div>
    <p v-if="refCount > 0 && !billing.isUnlimited" class="billing-note">
      <template v-if="billing.overagePolicy === 'platform_covers_above_hold'">整任务一次性预占；结束按实际用量结算，多余退回。超出预占的估算差额由平台承担，不追加扣费。</template>
      <template v-else>预计消耗按当前题录和模型估算，实际费用以任务结算为准。</template>
    </p>
  </div>
</template>
<script setup>
defineProps({
  billing: { type: Object, required: true },
  refCount: { type: Number, default: 0 },
  modelCount: { type: Number, default: 0 },
})
</script>
<style scoped>
.screening-billing { border: 1px solid #dce3f5; background: #f8f9ff; color: #475569; border-radius: 12px; padding: 12px 16px; min-width: 0; }
.billing-totals { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 22px; min-width: 0; font-size: 13px; }
.billing-number { display: inline-flex; align-items: baseline; gap: 7px; flex-wrap: wrap; min-width: 0; overflow-wrap: anywhere; }
.billing-number i { color: #9b8ce5; }
.billing-number strong { color: #334155; font-size: 16px; font-variant-numeric: tabular-nums; }
.billing-hold strong { color: #6c5ce7; }
.billing-context { color: #94a3b8; font-size: 12px; }
.billing-warning { display: inline-flex; align-items: center; gap: 5px; color: #be123c; font-size: 12px; margin-left: auto; }
.billing-note { margin: 8px 0 0; color: #8592a8; font-size: 11px; line-height: 1.7; overflow-wrap: anywhere; }
.is-insufficient { border-color: #fecdd3; background: #fff7f8; }
@media(max-width: 480px) { .screening-billing { padding: 10px 12px; } .billing-totals { gap: 8px 15px; font-size: 12px; } .billing-number strong { font-size: 15px; } .billing-warning { margin-left: 0; } }
</style>
