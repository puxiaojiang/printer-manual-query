<template>
  <div class="bar-chart">
    <svg
      v-if="rows.length"
      :viewBox="`0 0 ${width} ${height}`"
      preserveAspectRatio="xMidYMin meet"
      role="img"
      :aria-label="ariaLabel"
    >
      <g v-for="(item, index) in rows" :key="`${item.label}-${index}`">
        <text
          x="0"
          :y="index * rowHeight + rowHeight / 2 + 4"
          class="bar-label"
          :title="item.rawLabel"
        >
          {{ item.label }}
        </text>
        <rect
          :x="labelWidth"
          :y="index * rowHeight + (rowHeight - barHeight) / 2"
          :width="trackWidth"
          :height="barHeight"
          rx="3"
          fill="var(--cream-2)"
        />
        <rect
          :x="labelWidth"
          :y="index * rowHeight + (rowHeight - barHeight) / 2"
          :width="item.width"
          :height="barHeight"
          rx="3"
          :fill="item.color"
        >
          <title>{{ item.rawLabel }}：{{ item.valueText }}</title>
        </rect>
        <text
          :x="labelWidth + Math.max(item.width, 3) + 7"
          :y="index * rowHeight + rowHeight / 2 + 4"
          class="bar-value"
        >
          {{ item.valueText }}
        </text>
      </g>
    </svg>
    <div v-else class="bar-empty">{{ emptyText }}</div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { formatCompact, formatNumber, truncate } from '@/utils/format'

const props = defineProps({
  items: { type: Array, default: () => [] },
  color: { type: String, default: 'var(--yellow-deep)' },
  width: { type: Number, default: 560 },
  rowHeight: { type: Number, default: 25 },
  barHeight: { type: Number, default: 13 },
  maxItems: { type: Number, default: 20 },
  labelWidth: { type: Number, default: 176 },
  emptyText: { type: String, default: '暂无数据' },
  colorful: { type: Boolean, default: false },
})

const PALETTE = ['#f0c400', '#c9a227', '#b26a00', '#2f7d32', '#17140e', '#6e6248', '#c62828']

const list = computed(() =>
  (props.items || [])
    .map((item) => ({
      label: String(item.label ?? item.query ?? item.version ?? item.name ?? ''),
      value: Number(item.value ?? item.count) || 0,
    }))
    .slice(0, props.maxItems),
)

const visibleMax = computed(() => Math.max(1, ...list.value.map((item) => item.value)))
const trackWidth = computed(() => Math.max(40, props.width - props.labelWidth - 72))

const rows = computed(() =>
  list.value.map((item, index) => ({
    rawLabel: item.label,
    label: truncate(item.label, 16),
    value: item.value,
    valueText: item.value >= 10000 ? formatCompact(item.value) : formatNumber(item.value),
    width: Math.max(2, (item.value / visibleMax.value) * trackWidth.value),
    color: props.colorful ? PALETTE[index % PALETTE.length] : props.color,
  })),
)

const height = computed(() => Math.max(30, rows.value.length * props.rowHeight))
const ariaLabel = computed(() => rows.value.map((item) => `${item.rawLabel} ${item.value}`).join('，'))
</script>

<style scoped>
.bar-chart {
  width: 100%;
  min-width: 0;
}

svg {
  display: block;
  width: 100%;
  height: auto;
  overflow: visible;
}

.bar-label {
  font-size: 11.5px;
  fill: var(--muted);
  font-family: var(--el-font-family);
}

.bar-value {
  font-size: 11px;
  fill: var(--ink);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  font-family: var(--el-font-family);
}

.bar-empty {
  padding: 26px 8px;
  text-align: center;
  color: var(--muted);
  font-size: 12.5px;
}
</style>
