<template>
  <div class="json-shell">
    <div v-if="title || copyable" class="json-head">
      <span class="json-title">{{ title }}</span>
      <el-button v-if="copyable" link size="small" class="copy-btn" @click="copy">
        <el-icon><CopyDocument /></el-icon>
        <span>复制</span>
      </el-button>
    </div>
    <pre class="json-block" :style="{ maxHeight }">{{ text || '（空）' }}</pre>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { ElMessage } from 'element-plus'
import { safeJson } from '@/utils/format'

const props = defineProps({
  value: { type: [Object, Array, String, Number, Boolean], default: null },
  title: { type: String, default: '' },
  maxHeight: { type: String, default: '280px' },
  copyable: { type: Boolean, default: true },
})

const text = computed(() => {
  if (props.value === null || props.value === undefined || props.value === '') return ''
  if (typeof props.value === 'object') return safeJson(props.value)
  const asText = String(props.value)
  try {
    return safeJson(JSON.parse(asText))
  } catch (err) {
    return asText
  }
})

async function copy() {
  const content = text.value
  if (!content) return
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(content)
    } else {
      const textarea = document.createElement('textarea')
      textarea.value = content
      textarea.style.position = 'fixed'
      textarea.style.opacity = '0'
      document.body.appendChild(textarea)
      textarea.select()
      document.execCommand('copy')
      document.body.removeChild(textarea)
    }
    ElMessage.success('已复制到剪贴板')
  } catch (err) {
    ElMessage.error('复制失败，请手动选择文本复制')
  }
}
</script>

<style scoped>
.json-shell {
  min-width: 0;
}

.json-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.json-title {
  font-size: 11.5px;
  font-weight: 700;
  color: var(--muted);
}

.copy-btn {
  margin-left: auto;
  color: var(--yellow-deep);
}

.copy-btn .el-icon {
  margin-right: 3px;
}
</style>
