<template>
  <span class="badge" :class="meta.badge" :title="meta.title">
    <span class="dot"></span>{{ meta.label }}
  </span>
</template>

<script setup>
import { computed } from 'vue'

const META = {
  local: { label: '本地命中', badge: 'green', title: 'APP 本地 SQLite 命中' },
  cache: { label: '缓存命中', badge: 'yellow', title: 'Redis 缓存命中' },
  database: { label: '数据库命中', badge: 'ink', title: 'PG 故障库 / 旧引擎命中' },
  ai_fallback: { label: 'AI 兜底', badge: 'orange', title: 'AI 生成，待人工审核' },
  ai_failed: { label: 'AI 失败', badge: 'red', title: 'AI 超时 / 报错 / 熔断' },
  none: { label: '无结果', badge: 'gray', title: '暂无相关资料' },
}

const props = defineProps({
  source: { type: String, default: '' },
})

const meta = computed(
  () => META[props.source] || { label: props.source || '未知来源', badge: 'gray', title: props.source },
)
</script>
