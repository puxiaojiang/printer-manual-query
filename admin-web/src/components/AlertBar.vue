<template>
  <div class="alert-list" :class="{ compact }">
    <div v-if="!alerts.length" class="alert-clear">
      <span class="clear-dot"></span>
      <span>{{ clearText }}</span>
    </div>
    <div v-for="alert in alerts" :key="alert.id" class="alert-item" :class="`level-${alert.level}`">
      <span class="alert-icon">{{ alert.level === 'error' ? '!' : alert.level === 'warning' ? '!' : 'i' }}</span>
      <div class="alert-body">
        <div class="alert-title">
          {{ alert.title }}
          <span v-if="alert.value !== null && alert.threshold !== null" class="alert-meta">
            当前 {{ formatMetric(alert.value) }} / 阈值 {{ formatMetric(alert.threshold) }}
          </span>
        </div>
        <div class="alert-message">{{ alert.message }}</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { formatNumber, formatPercent } from '@/utils/format'

defineProps({
  alerts: { type: Array, default: () => [] },
  clearText: {
    type: String,
    default: '当前运行正常，暂无触发告警（AI 失败率 / 慢请求突增 / 兜底暴涨均低于阈值）',
  },
  compact: { type: Boolean, default: false },
})

function formatMetric(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return '—'
  if (Math.abs(num) <= 1) return formatPercent(num, 1)
  return formatNumber(num, num < 10 && !Number.isInteger(num) ? 2 : 0)
}
</script>

<style scoped>
.alert-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.alert-clear {
  display: flex;
  align-items: center;
  gap: 9px;
  background: #f1f6ec;
  border: 1px solid #d8e5cf;
  color: var(--ok);
  border-radius: 8px;
  padding: 10px 14px;
  font-size: 12px;
  font-weight: 600;
}

.clear-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--ok);
  box-shadow: 0 0 0 3px rgba(46, 125, 50, 0.15);
  flex: 0 0 auto;
}

.alert-item {
  display: flex;
  gap: 10px;
  border-radius: 8px;
  padding: 10px 14px;
  border: 1px solid transparent;
  border-left-width: 4px;
}

.alert-item.level-error {
  background: #fdf0ee;
  border-color: #f0cbc5;
  border-left-color: var(--bad);
}

.alert-item.level-warning {
  background: #fdf5e4;
  border-color: #efdcae;
  border-left-color: var(--warn);
}

.alert-item.level-info {
  background: #eef3f6;
  border-color: #d5e0e7;
  border-left-color: var(--info);
}

.alert-item.level-success {
  background: #f1f6ec;
  border-color: #d8e5cf;
  border-left-color: var(--ok);
}

.alert-icon {
  flex: 0 0 auto;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 900;
  color: #fff;
  margin-top: 1px;
}

.level-error .alert-icon {
  background: var(--bad);
}

.level-warning .alert-icon {
  background: var(--warn);
}

.level-info .alert-icon {
  background: var(--info);
}

.level-success .alert-icon {
  background: var(--ok);
}

.alert-body {
  min-width: 0;
}

.alert-title {
  font-size: 12.5px;
  font-weight: 800;
  color: var(--ink);
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
}

.alert-meta {
  font-size: 11px;
  font-weight: 600;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.alert-message {
  margin-top: 3px;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.5;
}

.alert-list.compact .alert-message {
  font-size: 11px;
}
</style>
