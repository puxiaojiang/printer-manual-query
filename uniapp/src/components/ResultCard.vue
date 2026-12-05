<template>
  <view v-if="hasContent" class="result-card">
    <!-- 顶部：品牌/机型/代码 + 来源标识 -->
    <view class="card-top">
      <view class="badges">
        <text v-if="card.brand" class="badge badge-brand">{{ card.brand }}</text>
        <text v-if="card.model" class="badge">{{ card.model }}</text>
        <text v-if="displayCode" class="badge badge-code">{{ displayCode }}</text>
      </view>
      <view class="top-right">
        <text v-if="pending" class="status status-ai">AI 生成 · 待管理员审核</text>
        <text v-else-if="showSource" class="status status-source">{{ sourceText }}</text>
      </view>
    </view>

    <text v-if="card.title" class="card-title">{{ card.title }}</text>

    <!-- 安全提示（保留 safety_notes） -->
    <view v-if="safetyNotes.length" class="safety">
      <text class="safety-mark">!</text>
      <view class="safety-body">
        <text v-for="(note, index) in safetyNotes" :key="`safety-${index}`" class="safety-line">{{ note }}</text>
      </view>
    </view>

    <!-- AI 待审核提示 -->
    <view v-if="pending" class="ai-note">
      <text class="ai-note-title">AI 生成 · 待管理员审核</text>
      <text class="ai-note-text">内容尚未进入正式库，仅供排查参考；涉及配件更换请先核对机型与实物。</text>
    </view>

    <!-- 01 故障说明 -->
    <view class="section">
      <view class="section-head">
        <text class="section-mark">01</text>
        <text class="section-title">故障说明</text>
      </view>
      <text class="summary">{{ summaryText }}</text>
      <view v-if="causes.length" class="causes">
        <text class="causes-label">可能原因</text>
        <view class="cause-list">
          <text v-for="(cause, index) in causes" :key="`cause-${index}`" class="cause">{{ cause }}</text>
        </view>
      </view>
    </view>

    <!-- 02 排查步骤 -->
    <view class="section">
      <view class="section-head">
        <text class="section-mark">02</text>
        <text class="section-title">排查步骤</text>
      </view>
      <view v-if="steps.length" class="step-list">
        <view v-for="(step, index) in steps" :key="`step-${index}`" class="step">
          <text class="step-no">{{ index + 1 }}</text>
          <text class="step-text">{{ step }}</text>
        </view>
      </view>
      <text v-else class="empty-line">暂无排查步骤，建议按手册目录或联系技术支持。</text>
    </view>

    <!-- 03 配件信息 -->
    <view class="section">
      <view class="section-head">
        <text class="section-mark">03</text>
        <text class="section-title">配件信息</text>
      </view>
      <view v-if="parts.length" class="part-list">
        <view v-for="(part, index) in parts" :key="`part-${index}`" class="part">
          <view class="part-main">
            <text class="part-name">{{ part.name || '配件' }}</text>
            <text v-if="part.part_no" class="part-no">件号 {{ part.part_no }}</text>
          </view>
          <text v-if="part.note" class="part-note">{{ part.note }}</text>
        </view>
      </view>
      <text v-else class="empty-line">配件信息暂未收录，请按机型核对后再下单。</text>
    </view>

    <!-- 底部来源（不展示手册列表/匹配条数/预览链接） -->
    <view class="card-foot">
      <text class="foot-source">来源：{{ sourceText }}</text>
      <text v-if="updatedText" class="foot-time">更新 {{ updatedText }}</text>
    </view>
  </view>
</template>

<script setup>
import { computed } from 'vue'
import { sourceLabel, formatDateTime, isAiPending } from '../utils/util.js'

const props = defineProps({
  card: { type: Object, default: () => ({}) },
  /** 覆盖来源标识（如本地命中传 local） */
  source: { type: String, default: '' },
  /** 强制 AI 待审核标识（远端响应 review_status=pending / source=ai_fallback） */
  aiPending: { type: Boolean, default: false },
  showSource: { type: Boolean, default: true },
})

const hasContent = computed(() => {
  const card = props.card || {}
  return Boolean(
    String(card.fault_summary || '').trim() ||
      (Array.isArray(card.steps) && card.steps.length) ||
      (Array.isArray(card.parts) && card.parts.length) ||
      (Array.isArray(card.causes) && card.causes.length) ||
      String(card.title || '').trim()
  )
})

const pending = computed(() => props.aiPending || isAiPending(props.card))

const sourceText = computed(() => sourceLabel(props.source || (props.card && props.card.source)))

const displayCode = computed(() => {
  const card = props.card || {}
  return String(card.code || card.code_key || '').trim()
})

const summaryText = computed(() => {
  const summary = String((props.card && props.card.fault_summary) || '').trim()
  return summary || '暂无故障说明。'
})

const causes = computed(() => {
  const list = props.card && props.card.causes
  return Array.isArray(list) ? list.map((item) => String(item)).filter(Boolean) : []
})

const steps = computed(() => {
  const list = props.card && props.card.steps
  return Array.isArray(list) ? list.map((item) => String(item)).filter(Boolean) : []
})

const parts = computed(() => {
  const list = props.card && props.card.parts
  if (!Array.isArray(list)) return []
  return list
    .filter((part) => part && (part.name || part.part_no || part.note))
    .map((part) => ({
      name: String(part.name || '').trim(),
      part_no: String(part.part_no || part.partNo || '').trim(),
      note: String(part.note || '').trim(),
    }))
})

const safetyNotes = computed(() => {
  const list = props.card && props.card.safety_notes
  return Array.isArray(list) ? list.map((item) => String(item)).filter(Boolean) : []
})

const updatedText = computed(() => {
  const value = props.card && props.card.updated_at
  if (!value) return ''
  const text = formatDateTime(value)
  return text ? text.slice(0, 10) : ''
})
</script>

<style lang="scss" scoped>
.result-card {
  position: relative;
  background: var(--card);
  border: 1rpx solid var(--line);
  border-radius: 28rpx;
  padding: 30rpx 30rpx 24rpx;
  margin-bottom: 26rpx;
  box-shadow: 0 14rpx 36rpx rgba(58, 51, 39, 0.07);
}

.card-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16rpx;
}

.badges {
  display: flex;
  flex-wrap: wrap;
  gap: 10rpx;
}

.badge {
  display: inline-flex;
  align-items: center;
  height: 42rpx;
  padding: 0 16rpx;
  border-radius: 999rpx;
  background: var(--paper);
  border: 1rpx solid var(--line);
  color: var(--ink-soft);
  font-size: 22rpx;
  font-family: 'Cascadia Code', 'Consolas', monospace;
}

.badge-brand {
  background: var(--amber-soft);
  border-color: #efd2a8;
  color: #8a4a0b;
  font-weight: 700;
}

.badge-code {
  background: var(--teal-soft);
  border-color: #c8ded8;
  color: var(--teal);
  font-weight: 700;
}

.top-right {
  flex: none;
  padding-top: 2rpx;
}

.status {
  display: inline-block;
  padding: 6rpx 14rpx;
  border-radius: 10rpx;
  font-size: 20rpx;
  line-height: 1.4;
}

.status-source {
  background: var(--teal-soft);
  color: var(--teal);
}

.status-ai {
  background: var(--amber-soft);
  color: #8a4a0b;
  border: 1rpx dashed #d9a45c;
  font-weight: 600;
}

.card-title {
  display: block;
  margin-top: 20rpx;
  font-size: 36rpx;
  font-weight: 800;
  line-height: 1.4;
  color: var(--ink);
  letter-spacing: 0.5rpx;
}

.safety {
  margin-top: 20rpx;
  display: flex;
  gap: 14rpx;
  padding: 18rpx 20rpx;
  border-radius: 16rpx;
  background: var(--red-soft);
  border-left: 6rpx solid var(--red);
}

.safety-mark {
  flex: none;
  width: 32rpx;
  height: 32rpx;
  margin-top: 2rpx;
  border-radius: 50%;
  background: var(--red);
  color: #fff;
  font-size: 22rpx;
  font-weight: 800;
  line-height: 32rpx;
  text-align: center;
}

.safety-body {
  display: flex;
  flex-direction: column;
  gap: 4rpx;
}

.safety-line {
  font-size: 24rpx;
  line-height: 1.6;
  color: #7c3026;
}

.ai-note {
  margin-top: 20rpx;
  padding: 18rpx 20rpx;
  border-radius: 16rpx;
  background: var(--amber-soft);
  border: 1rpx dashed #d9a45c;
  display: flex;
  flex-direction: column;
  gap: 6rpx;
}

.ai-note-title {
  font-size: 24rpx;
  font-weight: 700;
  color: #8a4a0b;
}

.ai-note-text {
  font-size: 22rpx;
  line-height: 1.6;
  color: #7a5a2c;
}

.section {
  margin-top: 30rpx;
  padding-top: 26rpx;
  border-top: 1rpx solid var(--line);
}

.section-head {
  display: flex;
  align-items: center;
  gap: 12rpx;
  margin-bottom: 16rpx;
}

.section-mark {
  font-family: 'Cascadia Code', 'Consolas', monospace;
  font-size: 20rpx;
  font-weight: 700;
  letter-spacing: 1rpx;
  color: var(--amber);
}

.section-title {
  font-size: 28rpx;
  font-weight: 800;
  color: var(--ink);
  letter-spacing: 2rpx;
}

.summary {
  display: block;
  font-size: 27rpx;
  line-height: 1.85;
  color: var(--ink-soft);
  word-break: break-all;
}

.causes {
  margin-top: 18rpx;
}

.causes-label {
  display: block;
  font-size: 22rpx;
  color: var(--muted);
  margin-bottom: 10rpx;
  letter-spacing: 1rpx;
}

.cause-list {
  display: flex;
  flex-wrap: wrap;
  gap: 10rpx;
}

.cause {
  padding: 8rpx 16rpx;
  border-radius: 10rpx;
  background: var(--paper);
  border: 1rpx solid var(--line);
  font-size: 23rpx;
  color: var(--ink-soft);
}

.step-list {
  display: flex;
  flex-direction: column;
  gap: 14rpx;
}

.step {
  display: flex;
  gap: 16rpx;
  align-items: flex-start;
}

.step-no {
  flex: none;
  width: 40rpx;
  height: 40rpx;
  margin-top: 2rpx;
  border-radius: 12rpx;
  background: var(--ink);
  color: #fffdf7;
  font-size: 22rpx;
  font-weight: 700;
  line-height: 40rpx;
  text-align: center;
  font-family: 'Cascadia Code', 'Consolas', monospace;
}

.step-text {
  flex: 1;
  font-size: 26rpx;
  line-height: 1.75;
  color: var(--ink-soft);
  word-break: break-all;
}

.part-list {
  display: flex;
  flex-direction: column;
  gap: 14rpx;
}

.part {
  padding: 16rpx 18rpx;
  border-radius: 14rpx;
  background: #fbf7ee;
  border: 1rpx solid var(--line);
}

.part-main {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12rpx;
}

.part-name {
  font-size: 26rpx;
  font-weight: 700;
  color: var(--ink);
}

.part-no {
  font-family: 'Cascadia Code', 'Consolas', monospace;
  font-size: 22rpx;
  color: var(--teal);
  background: var(--teal-soft);
  padding: 4rpx 12rpx;
  border-radius: 8rpx;
}

.part-note {
  display: block;
  margin-top: 8rpx;
  font-size: 22rpx;
  line-height: 1.6;
  color: var(--muted);
}

.empty-line {
  display: block;
  font-size: 24rpx;
  color: var(--muted);
  line-height: 1.7;
}

.card-foot {
  margin-top: 28rpx;
  padding-top: 18rpx;
  border-top: 1rpx dashed var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16rpx;
}

.foot-source {
  font-size: 21rpx;
  color: var(--muted);
}

.foot-time {
  font-size: 21rpx;
  color: #a89b89;
  font-family: 'Cascadia Code', 'Consolas', monospace;
}
</style>
