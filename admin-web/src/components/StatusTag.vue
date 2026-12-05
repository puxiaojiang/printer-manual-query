<template>
  <span class="badge" :class="meta.badge">
    <span class="dot"></span>{{ meta.label }}
  </span>
</template>

<script setup>
import { computed } from 'vue'

const META = {
  pending: { label: '待审核', badge: 'orange' },
  approved: { label: '已通过', badge: 'green' },
  rejected: { label: '已驳回', badge: 'red' },
  superseded: { label: '已替代', badge: 'gray' },
  draft: { label: '草稿', badge: 'gray' },
  published: { label: '已发布', badge: 'green' },
  archived: { label: '已归档', badge: 'gray' },
  active: { label: '正常', badge: 'green' },
  disabled: { label: '已禁用', badge: 'gray' },
  running: { label: '进行中', badge: 'yellow' },
  done: { label: '已完成', badge: 'green' },
  failed: { label: '失败', badge: 'red' },
  ok: { label: '正常', badge: 'green' },
  degraded: { label: '降级', badge: 'orange' },
  error: { label: '异常', badge: 'red' },
  not_configured: { label: '未配置', badge: 'gray' },
  unknown: { label: '未知', badge: 'gray' },
}

const props = defineProps({
  status: { type: String, default: '' },
  label: { type: String, default: '' },
})

const meta = computed(() => {
  const base = META[props.status] || { label: props.status || '未知', badge: 'gray' }
  return props.label ? { ...base, label: props.label } : base
})
</script>
