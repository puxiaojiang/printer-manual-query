<template>
  <div class="stacked-bar">
    <div v-if="rows.length" class="stacked-legend">
      <span v-for="row in rows" :key="row.label" class="legend-item">
        <i :style="{ background: row.color }"></i>
        <span class="label">{{ row.label }}</span>
        <b>{{ formatNumber(row.value) }}</b>
        <span class="pct">{{ row.pct }}</span>
      </span>
    </div>
    <svg
      v-if="total > 0"
      viewBox="0 0 100 16"
      preserveAspectRatio="none"
      class="stacked-svg"
      role="img"
      :aria-label="ariaLabel"
    >
      <g v-for="row in rows" :key="row.label">
        <rect
          :x="row.offset"
          y="0"
          :width="row.width"
          height="16"
          :fill="row.color"
          rx="2"
        >
          <title>{{ row.label }}：{{ formatNumber(row.value) }}（{{ row.pct }}）</title>
        </rect>
      </g>
    </svg>
    <div v-else class="stacked-empty">{{ emptyText }}</div>
    <div v-if="rows.length" class="stacked-scale">
      <span>0</span>
      <span>{{ totalLabel }}</span>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { formatCompact, formatNumber } from '@/utils/format'

const PALETTE = ['#17140e', '#c9a227', '#f0c400', '#2f7d32', '#b26a00', '#6e6248', '#c62828']

const props = defineProps({
  items: { type: Array, default: () => [] },
  emptyText: { type: String, default: '暂无分布数据' },
})

const rows = computed(() => {
  const list = (props.items || []).map((item, index) => ({
    label: String(item.label ?? item.version ?? item.name ?? '未知'),
    value: Number(item.value ?? item.count) || 0,
    color: item.color || PALETTE[index % PALETTE.length],
  }))
  const total = list.reduce((sum, item) => sum + item.value, 0)
  let offset = 0
  return list.map((item) => {
    const width = total ? (item.value / total) * 100 : 0
    const row = {
      ...item,
      width,
      offset,
      pct: total ? `${((item.value / total) * 100).toFixed(1)}%` : '0%',
    }
    offset += width
    return row
  })
})

const total = computed(() => rows.value.reduce((sum, row) => sum + row.value, 0))
const totalLabel = computed(() => formatCompact(total.value))
const ariaLabel = computed(() => rows.value.map((row) => `${row.label} ${row.pct}`).join('，'))
</script>

<style scoped>
.stacked-bar {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.stacked-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: var(--muted);
}

.legend-item i {
  width: 9px;
  height: 9px;
  border-radius: 2px;
}

.legend-item .label {
  color: var(--ink);
}

.legend-item b {
  font-weight: 700;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.legend-item .pct {
  color: var(--muted);
  font-size: 11px;
}

.stacked-svg {
  display: block;
  width: 100%;
  height: 16px;
  border-radius: 4px;
  background: var(--cream-2);
}

.stacked-scale {
  display: flex;
  justify-content: space-between;
  font-size: 10.5px;
  color: var(--muted);
  margin-top: -4px;
}

.stacked-empty {
  color: var(--muted);
  font-size: 12.5px;
  padding: 16px 0;
  text-align: center;
}
</style>
