<template>
  <div class="line-chart">
    <svg
      v-if="hasData"
      :viewBox="`0 0 ${width} ${height}`"
      preserveAspectRatio="xMidYMid meet"
      role="img"
      :aria-label="ariaLabel"
    >
      <defs>
        <linearGradient :id="areaId" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" :stop-color="mainColor" stop-opacity="0.22" />
          <stop offset="100%" :stop-color="mainColor" stop-opacity="0.02" />
        </linearGradient>
      </defs>

      <!-- 横向网格与 Y 轴刻度 -->
      <g v-for="tick in ticks" :key="tick.value">
        <line
          :x1="pad.left"
          :x2="width - pad.right"
          :y1="tick.y"
          :y2="tick.y"
          stroke="var(--line)"
          stroke-dasharray="3 4"
          stroke-width="1"
        />
        <text :x="pad.left - 8" :y="tick.y + 4" class="axis-label" text-anchor="end">
          {{ tick.label }}
        </text>
      </g>

      <!-- 面积（仅第一条序列） -->
      <path v-if="areas[0]" :d="areas[0]" :fill="`url(#${areaId})`" stroke="none" />

      <!-- 折线 -->
      <g v-for="(serie, index) in seriesData" :key="serie.name">
        <polyline
          :points="serie.points"
          :stroke="serie.color"
          fill="none"
          :stroke-width="index === 0 ? 2.4 : 1.8"
          stroke-linejoin="round"
          stroke-linecap="round"
        />
        <circle
          v-for="point in serie.dots"
          :key="`${serie.name}-${point.index}`"
          :cx="point.x"
          :cy="point.y"
          :r="index === 0 ? 3.2 : 2.4"
          :fill="serie.color"
          stroke="var(--card)"
          stroke-width="1.5"
        >
          <title>{{ point.label }} · {{ serie.name }}：{{ point.display }}</title>
        </circle>
      </g>

      <!-- X 轴标签 -->
      <text
        v-for="item in xLabels"
        :key="`x-${item.index}`"
        :x="item.x"
        :y="height - 6"
        class="axis-label"
        text-anchor="middle"
      >
        {{ item.label }}
      </text>
    </svg>
    <div v-else class="line-empty">{{ emptyText }}</div>

    <div v-if="hasData && seriesData.length" class="line-legend">
      <span v-for="serie in seriesData" :key="serie.name" class="legend-item">
        <i :style="{ background: serie.color }"></i>{{ serie.name }}
      </span>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { formatCompact, formatNumber } from '@/utils/format'

const PALETTE = ['#c9a227', '#17140e', '#2f7d32', '#b26a00', '#c62828']

const props = defineProps({
  labels: { type: Array, default: () => [] },
  series: { type: Array, default: () => [] },
  height: { type: Number, default: 210 },
  width: { type: Number, default: 640 },
  ySuffix: { type: String, default: '' },
  emptyText: { type: String, default: '暂无趋势数据' },
  compactY: { type: Boolean, default: true },
})

const pad = { top: 18, right: 16, bottom: 24, left: 46 }

const normalizedSeries = computed(() =>
  (props.series || []).map((serie, index) => ({
    name: serie.name || `序列 ${index + 1}`,
    values: (serie.values || []).map((value) => Number(value) || 0),
    color: serie.color || PALETTE[index % PALETTE.length],
  })),
)

const hasData = computed(
  () =>
    normalizedSeries.value.length > 0 &&
    normalizedSeries.value.some((serie) => serie.values.length > 0),
)

const allValues = computed(() => normalizedSeries.value.flatMap((serie) => serie.values))
const rawMax = computed(() => Math.max(1, ...allValues.value))
const yMax = computed(() => {
  const max = rawMax.value
  const power = Math.pow(10, Math.floor(Math.log10(max)))
  const normalized = max / power
  let nice = 1
  if (normalized > 5) nice = 10
  else if (normalized > 2) nice = 5
  else if (normalized > 1) nice = 2
  return nice * power
})

const plotWidth = computed(() => props.width - pad.left - pad.right)
const plotHeight = computed(() => props.height - pad.top - pad.bottom)

const pointCount = computed(() => Math.max(1, ...normalizedSeries.value.map((serie) => serie.values.length)))

const xAt = (index) => {
  if (pointCount.value <= 1) return pad.left + plotWidth.value / 2
  return pad.left + (index / (pointCount.value - 1)) * plotWidth.value
}

const yAt = (value) => pad.top + plotHeight.value * (1 - Math.min(1, value / yMax.value))

const ticks = computed(() => {
  const result = []
  for (let i = 0; i <= 4; i += 1) {
    const value = (yMax.value / 4) * i
    result.push({
      value,
      y: yAt(value),
      label: props.compactY && value >= 1000 ? formatCompact(value) : formatNumber(value),
    })
  }
  return result
})

const seriesData = computed(() =>
  normalizedSeries.value.map((serie) => {
    const dots = serie.values.map((value, index) => ({
      index,
      x: xAt(index),
      y: yAt(value),
      label: props.labels[index] || '',
      display: `${formatNumber(value)}${props.ySuffix}`,
    }))
    return {
      ...serie,
      dots,
      points: dots.map((dot) => `${dot.x},${dot.y}`).join(' '),
    }
  }),
)

const areas = computed(() => {
  const first = seriesData.value[0]
  if (!first || !first.dots.length) return []
  const baseline = pad.top + plotHeight.value
  const points = first.dots.map((dot) => `${dot.x},${dot.y}`).join(' L ')
  return [`M ${first.dots[0].x},${baseline} L ${points} L ${first.dots[first.dots.length - 1].x},${baseline} Z`]
})

const xLabels = computed(() => {
  const labels = props.labels || []
  if (!labels.length) return []
  const maxLabels = 7
  const step = Math.max(1, Math.ceil(labels.length / maxLabels))
  return labels
    .map((label, index) => ({ label, index }))
    .filter((item) => item.index % step === 0 || item.index === labels.length - 1)
    .map((item) => ({ ...item, x: xAt(item.index) }))
})

const mainColor = computed(
  () =>
    (props.series && props.series[0] && props.series[0].color) ||
    PALETTE[0],
)

const areaId = `line-area-${Math.random().toString(36).slice(2, 9)}`
const ariaLabel = computed(() => (props.series || []).map((serie) => serie.name).join('，'))
</script>

<style scoped>
.line-chart {
  width: 100%;
  min-width: 0;
}

svg {
  display: block;
  width: 100%;
  height: auto;
  overflow: visible;
}

.axis-label {
  font-size: 10.5px;
  fill: var(--muted);
  font-family: var(--el-font-family);
}

.line-legend {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
  margin-top: 6px;
  padding-left: 46px;
  font-size: 11.5px;
  color: var(--muted);
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.legend-item i {
  width: 14px;
  height: 3px;
  border-radius: 2px;
}

.line-empty {
  padding: 40px 8px;
  text-align: center;
  color: var(--muted);
  font-size: 12.5px;
}
</style>
