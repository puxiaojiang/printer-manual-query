<template>
  <div class="pie-wrap" :class="{ compact }">
    <div class="pie" :style="pieStyle" role="img" :aria-label="ariaLabel">
      <div class="pie-hole" :style="holeStyle">
        <div class="pie-total">{{ totalText }}</div>
        <div class="pie-label">{{ centerLabel }}</div>
      </div>
    </div>
    <div class="pie-legend">
      <div v-for="item in rows" :key="item.label" class="legend-row">
        <i class="dot" :style="{ background: item.color }"></i>
        <span class="label" :title="item.label">{{ item.label }}</span>
        <span class="val">{{ formatNumber(item.value) }}</span>
        <span class="pct">{{ item.pct }}</span>
      </div>
      <div v-if="!rows.length" class="legend-empty">暂无数据</div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { formatCompact, formatNumber } from '@/utils/format'

const PALETTE = ['#f0c400', '#17140e', '#2f7d32', '#b26a00', '#c62828', '#9c9078', '#6e6248']

const props = defineProps({
  data: { type: Array, default: () => [] },
  size: { type: Number, default: 156 },
  thickness: { type: Number, default: 20 },
  centerLabel: { type: String, default: '总计' },
  compact: { type: Boolean, default: false },
})

const rows = computed(() => {
  const list = (props.data || []).map((item, index) => ({
    label: String(item.label || item.name || item.source || '未知'),
    value: Number(item.value ?? item.count) || 0,
    color: item.color || PALETTE[index % PALETTE.length],
  }))
  const total = list.reduce((sum, item) => sum + item.value, 0)
  return list.map((item) => ({
    ...item,
    pct: total ? `${((item.value / total) * 100).toFixed(1)}%` : '0%',
  }))
})

const total = computed(() => rows.value.reduce((sum, item) => sum + item.value, 0))
const totalText = computed(() => formatCompact(total.value))
const ariaLabel = computed(() => rows.value.map((item) => `${item.label} ${item.value}`).join('，'))

const pieStyle = computed(() => {
  const width = props.size
  const height = props.size
  if (!total.value) {
    return {
      width: `${width}px`,
      height: `${height}px`,
      background: 'var(--cream-2)',
    }
  }
  let cursor = 0
  const stops = rows.value.map((item) => {
    const start = cursor
    cursor += (item.value / total.value) * 100
    return `${item.color} ${start.toFixed(3)}% ${cursor.toFixed(3)}%`
  })
  return {
    width: `${width}px`,
    height: `${height}px`,
    background: `conic-gradient(${stops.join(', ')})`,
  }
})

const holeStyle = computed(() => ({
  inset: `${props.thickness}px`,
}))
</script>

<style scoped>
.pie-wrap {
  display: flex;
  align-items: center;
  gap: 20px;
  min-width: 0;
}

.pie {
  position: relative;
  flex: 0 0 auto;
  border-radius: 50%;
  box-shadow: inset 0 0 0 1px rgba(23, 20, 14, 0.06);
}

.pie-hole {
  position: absolute;
  background: var(--card);
  border-radius: 50%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  box-shadow: 0 0 0 1px var(--line);
}

.pie-total {
  font-size: 19px;
  font-weight: 800;
  letter-spacing: -0.4px;
  font-variant-numeric: tabular-nums;
}

.pie-label {
  font-size: 10.5px;
  color: var(--muted);
  margin-top: 1px;
}

.pie-legend {
  flex: 1 1 auto;
  min-width: 0;
  display: grid;
  gap: 6px;
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.pie-wrap.compact .pie-legend {
  grid-template-columns: minmax(0, 1fr);
}

.legend-row {
  display: grid;
  grid-template-columns: 9px minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  min-width: 0;
}

.legend-row .dot {
  width: 9px;
  height: 9px;
  border-radius: 2px;
}

.legend-row .label {
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.legend-row .val {
  color: var(--ink);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.legend-row .pct {
  color: var(--muted);
  font-size: 11px;
  min-width: 42px;
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.legend-empty {
  color: var(--muted);
  font-size: 12px;
  padding: 12px 0;
}
</style>
