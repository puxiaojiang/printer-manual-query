<template>
  <div class="empty-state">
    <div class="empty-icon">
      <el-icon :size="26"><component :is="icon" /></el-icon>
    </div>
    <h4>{{ title }}</h4>
    <p v-if="description">{{ description }}</p>
    <div v-if="$slots.default" class="empty-actions">
      <slot />
    </div>
  </div>
</template>

<script setup>
defineProps({
  title: { type: String, default: '暂无数据' },
  description: { type: String, default: '' },
  icon: { type: String, default: 'WarningFilled' },
})
</script>

<style scoped>
.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 40px 20px;
  background: var(--card);
  border: 1px dashed var(--line);
  border-radius: 10px;
}

.empty-icon {
  width: 52px;
  height: 52px;
  border-radius: 50%;
  background: var(--cream-2);
  color: var(--warn);
  display: flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 12px;
}

h4 {
  margin: 0;
  font-size: 14.5px;
  font-weight: 800;
  color: var(--ink);
}

p {
  margin: 7px 0 0;
  max-width: 560px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
}

.empty-actions {
  margin-top: 14px;
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: center;
}
</style>
