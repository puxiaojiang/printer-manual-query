<template>
  <div class="stat-card" :class="`accent-${accent}`">
    <div class="stat-top">
      <span class="stat-label">{{ label }}</span>
      <span v-if="hint" class="stat-hint">{{ hint }}</span>
    </div>
    <div class="stat-value">
      {{ displayValue }}<small v-if="unit">{{ unit }}</small>
    </div>
    <div class="stat-bottom">
      <span v-if="deltaText" class="delta" :class="deltaClass">
        <span class="arrow">{{ deltaUp ? '▲' : '▼' }}</span>{{ deltaText }}
      </span>
      <span v-if="sub" class="sub">{{ sub }}</span>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { formatNumber } from '@/utils/format'

const props = defineProps({
  label: { type: String, required: true },
  value: { type: [String, Number], default: 0 },
  unit: { type: String, default: '' },
  sub: { type: String, default: '' },
  hint: { type: String, default: '' },
  delta: { type: [String, Number], default: '' },
  accent: { type: String, default: 'yellow' },
})

const displayValue = computed(() => {
  if (typeof props.value === 'number') return formatNumber(props.value)
  return props.value === null || props.value === undefined || props.value === '' ? '—' : props.value
})

const deltaText = computed(() => {
  if (props.delta === '' || props.delta === null || props.delta === undefined) return ''
  if (typeof props.delta === 'string') return props.delta
  const num = Number(props.delta)
  if (!Number.isFinite(num)) return ''
  return `${num > 0 ? '+' : ''}${(num * 100).toFixed(1)}%`
})

const deltaUp = computed(() => {
  if (typeof props.delta === 'number') return props.delta >= 0
  return String(props.delta).startsWith('+')
})

const deltaClass = computed(() => (deltaUp.value ? 'up' : 'down'))
</script>

<style scoped>
.stat-card {
  position: relative;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 10px;
  box-shadow: var(--shadow);
  padding: 15px 16px 13px;
  overflow: hidden;
  min-width: 0;
}

.stat-card::after {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 4px;
  background: var(--yellow);
}

.stat-card.accent-ink::after {
  background: var(--ink);
}

.stat-card.accent-ok::after {
  background: var(--ok);
}

.stat-card.accent-warn::after {
  background: var(--warn);
}

.stat-card.accent-bad::after {
  background: var(--bad);
}

.stat-top {
  display: flex;
  align-items: center;
  gap: 8px;
}

.stat-label {
  font-size: 12px;
  color: var(--muted);
  letter-spacing: 0.4px;
}

.stat-hint {
  margin-left: auto;
  font-size: 11px;
  color: var(--muted);
  background: var(--cream-2);
  border-radius: 999px;
  padding: 2px 8px;
}

.stat-value {
  margin-top: 7px;
  font-size: 29px;
  font-weight: 800;
  line-height: 1.1;
  letter-spacing: -0.5px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.stat-value small {
  margin-left: 4px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--muted);
  letter-spacing: 0;
}

.stat-bottom {
  margin-top: 6px;
  min-height: 16px;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 11.5px;
  color: var(--muted);
}

.delta {
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 3px;
}

.delta.up {
  color: var(--ok);
}

.delta.down {
  color: var(--warn);
}

.arrow {
  font-size: 9px;
}
</style>
