<template>
  <view class="ywt-page result-page">
    <view class="result-top">
      <text class="ywt-kicker">RESULT</text>
      <text class="query-text">{{ queryText || '查询结果' }}</text>
      <view class="query-meta">
        <text v-if="result && result.source" class="meta-chip">{{ sourceText }}</text>
        <text v-if="result && result.elapsedMs != null" class="meta-time ywt-mono">{{ result.elapsedMs }} ms</text>
        <text v-if="result && result.localHit && !result.networkError" class="meta-local">本地命中 · 未发网络请求</text>
        <text v-if="result && result.cached" class="meta-chip">缓存</text>
      </view>
    </view>

    <view v-if="loading" class="loading-box ywt-card">
      <text class="loading-text">正在查询…</text>
      <text class="loading-sub">先查本地故障库，未命中再联网</text>
    </view>

    <template v-else>
      <view v-if="result && result.networkError" class="notice notice-warn">
        <text class="notice-title">网络不可用</text>
        <text class="notice-text">{{ result.error }}</text>
      </view>

      <view v-else-if="result && !result.ok" class="notice">
        <text class="notice-title">{{ result.aiFailed ? '暂无相关资料' : '没有找到匹配的故障说明' }}</text>
        <text class="notice-text">{{ result.message || result.error || '把查询缩成「品牌 + 机型 + 代码」通常最准。' }}</text>
      </view>

      <view v-else-if="result && result.cards.length" class="card-list">
        <ResultCard
          v-for="(card, index) in result.cards"
          :key="card.id || index"
          :card="card"
          :source="result.source"
          :ai-pending="result.aiPending"
        />
        <view v-if="result.aiPending" class="pending-tip">
          <text class="pending-tip-text">AI 生成内容需管理员审核通过后才会进入正式库与离线库，请谨慎操作。</text>
        </view>
      </view>

      <view v-else class="notice">
        <text class="notice-title">暂无相关资料</text>
        <text class="notice-text">可以补充品牌、机型、故障代码后再查。</text>
      </view>
    </template>

    <view class="result-actions">
      <view class="ywt-btn ywt-btn--ghost" @tap="retry">重新查询</view>
      <view class="ywt-btn" @tap="goHome">返回首页</view>
    </view>

    <text class="result-foot">
      结果仅展示故障说明、排查步骤、配件信息；不展示手册列表与预览链接。操作前请核对机型并遵循安全提示。
    </text>
  </view>
</template>

<script setup>
import { computed, ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { config } from '../../config.js'
import ResultCard from '../../components/ResultCard.vue'
import { performSearch } from '../../utils/search-flow.js'
import { searchLocalCards } from '../../utils/sqlite.js'
import { searchRemote } from '../../utils/api.js'
import { trackSearch } from '../../utils/telemetry.js'
import { addHistoryEntry, recordCommonModelsFromQuery } from '../../utils/storage.js'
import { sourceLabel } from '../../utils/util.js'

const queryText = ref('')
const loading = ref(false)
const result = ref(null)

const sourceText = computed(() => {
  if (!result.value) return ''
  if (result.value.localHit) return '本地库'
  return sourceLabel(result.value.source)
})

async function runSearch(query) {
  const text = String(query || '').trim()
  if (!text) return
  queryText.value = text
  loading.value = true
  try {
    result.value = await performSearch(
      {
        localSearch: (q) => searchLocalCards(q, { limit: config.searchLimit }),
        remoteSearch: searchRemote,
        trackSearch,
        limit: config.searchLimit,
      },
      text
    )
    if (result.value.source && result.value.source !== 'invalid') {
      addHistoryEntry(text, result.value.source)
      recordCommonModelsFromQuery(text)
    }
  } catch (error) {
    result.value = {
      ok: false,
      source: 'none',
      cards: [],
      elapsedMs: 0,
      localHit: false,
      networkError: true,
      error: `查询失败：${error && error.message ? error.message : error}`,
    }
  } finally {
    loading.value = false
  }
}

onLoad((options = {}) => {
  let query = options.q || ''
  try {
    query = decodeURIComponent(query)
  } catch (e) {
    // 已解码时忽略
  }
  query = String(query || '').trim()
  if (query) runSearch(query)
})

function retry() {
  if (queryText.value) runSearch(queryText.value)
}

function goHome() {
  uni.reLaunch({ url: '/pages/index/index' })
}
</script>

<style lang="scss" scoped>
.result-page {
  padding-top: 24rpx;
}

.result-top {
  padding: 8rpx 8rpx 26rpx;
}

.query-text {
  display: block;
  margin-top: 12rpx;
  font-size: 40rpx;
  font-weight: 800;
  color: var(--ink);
  line-height: 1.4;
  word-break: break-all;
}

.query-meta {
  margin-top: 16rpx;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12rpx;
}

.meta-chip {
  padding: 6rpx 16rpx;
  border-radius: 999rpx;
  background: var(--teal-soft);
  color: var(--teal);
  font-size: 21rpx;
  font-weight: 600;
}

.meta-time {
  font-size: 20rpx;
  color: var(--muted);
}

.meta-local {
  font-size: 20rpx;
  color: var(--teal);
}

.loading-box {
  padding: 40rpx 30rpx;
  text-align: center;
}

.loading-text {
  display: block;
  font-size: 28rpx;
  font-weight: 700;
  color: var(--ink);
}

.loading-sub {
  display: block;
  margin-top: 8rpx;
  font-size: 22rpx;
  color: var(--muted);
}

.notice {
  padding: 30rpx;
  border-radius: 24rpx;
  background: var(--card);
  border: 1rpx solid var(--line);
  margin-bottom: 24rpx;
}

.notice-warn {
  background: var(--amber-soft);
  border-color: #efd2a8;
}

.notice-title {
  display: block;
  font-size: 32rpx;
  font-weight: 800;
  color: var(--ink);
}

.notice-text {
  display: block;
  margin-top: 12rpx;
  font-size: 25rpx;
  line-height: 1.8;
  color: var(--ink-soft);
}

.pending-tip {
  padding: 4rpx 8rpx 16rpx;
}

.pending-tip-text {
  font-size: 21rpx;
  line-height: 1.6;
  color: var(--muted);
}

.result-actions {
  margin-top: 30rpx;
  display: flex;
  gap: 18rpx;
}

.result-actions .ywt-btn {
  flex: 1;
}

.result-foot {
  display: block;
  margin-top: 28rpx;
  padding: 0 8rpx;
  font-size: 20rpx;
  line-height: 1.75;
  color: #9a8d7a;
}
</style>
