<template>
  <div v-if="appStore.mockEnabled" class="mock-banner">
    <span class="mock-tag">演示数据</span>
    <span class="mock-text">
      当前展示内置演示数据（{{ reason }}）。审核、发布、编辑、缓存刷新等操作仅在本页内存中模拟，不会写入真实数据库。
    </span>
    <div class="mock-actions">
      <el-button size="small" plain @click="retry">尝试连接后端</el-button>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useAppStore } from '@/stores/app'

const appStore = useAppStore()
const reason = computed(() => appStore.mockReason || '后端未启动或 VITE_USE_MOCK=true')

function retry() {
  window.location.reload()
}
</script>

<style scoped>
.mock-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  background: #fdf3c9;
  border: 1px solid #ecd987;
  border-left: 4px solid var(--yellow-deep);
  border-radius: 8px;
  padding: 9px 14px;
  margin-bottom: 14px;
}

.mock-tag {
  flex: 0 0 auto;
  background: var(--ink);
  color: var(--yellow);
  border-radius: 4px;
  padding: 3px 8px;
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.5px;
}

.mock-text {
  flex: 1 1 420px;
  font-size: 11.5px;
  color: #7a5f00;
  line-height: 1.5;
}

.mock-actions {
  margin-left: auto;
}
</style>
