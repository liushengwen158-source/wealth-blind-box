<template>
  <div class="board">
    <div class="row head">
      <span>标的</span>
      <span class="right">最新</span>
      <span class="right">涨跌幅</span>
      <span class="right hide-sm">最高 / 最低</span>
    </div>
    <button
      v-for="quote in quotes"
      :key="quote.symbol"
      class="row item"
      :class="{ active: quote.symbol === activeSymbol }"
      @click="$emit('select', quote.symbol)"
    >
      <span class="name">
        <b>{{ quote.name }}</b>
        <small class="muted mono">{{ quote.symbol }}</small>
      </span>
      <span class="right mono" :class="tone(quote.changePct)">{{ yuan(quote.last) }}</span>
      <span class="right mono pct" :class="tone(quote.changePct)">{{ percent(quote.changePct) }}</span>
      <span class="right mono hide-sm muted">
        {{ yuan(quote.high) }} / {{ yuan(quote.low) }}
      </span>
    </button>
    <p v-if="!quotes.length" class="empty muted">开始回放后显示实时报价</p>
  </div>
</template>

<script setup>
import { percent, tone, yuan } from '../api/market'

defineProps({
  quotes: { type: Array, default: () => [] },
  activeSymbol: { type: String, default: '' }
})
defineEmits(['select'])
</script>

<style scoped>
.board { display: flex; flex-direction: column; }
.row {
  display: grid;
  grid-template-columns: 1.2fr 0.8fr 0.8fr 1.4fr;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border: none;
  background: transparent;
  text-align: left;
  width: 100%;
}
.head {
  color: var(--color-text-muted);
  font-size: 12px;
  border-bottom: 1px solid var(--color-border);
  padding-bottom: 6px;
}
.item { border-radius: var(--radius-sm); }
.item:hover { background: #f8fafc; }
.item.active { background: var(--color-primary-soft); }
.name { display: flex; flex-direction: column; line-height: 1.2; }
.name small { font-size: 11px; }
.right { text-align: right; }
.pct { font-weight: 600; }
.empty { padding: 16px 12px; font-size: 13px; }
.hide-sm { display: block; }
@media (max-width: 720px) {
  .hide-sm { display: none; }
  .row { grid-template-columns: 1.2fr 0.8fr 0.8fr; }
}
</style>