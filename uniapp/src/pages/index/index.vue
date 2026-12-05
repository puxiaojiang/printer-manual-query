<template>
  <view class="ywt-page home-page">
    <!-- 顶部品牌区 -->
    <view class="home-header">
      <view class="brand-block">
        <image class="brand-logo" src="/static/logo.svg" mode="aspectFit" />
        <view class="brand-text">
          <text class="brand-name">印维通</text>
          <text class="brand-sub">本地故障库 · 先查本机</text>
        </view>
      </view>
      <view class="header-actions">
        <view class="head-btn" @tap="goHistory">
          <text class="head-btn-icon">⌕</text>
          <text class="head-btn-text">历史</text>
        </view>
        <view class="head-btn" @tap="goSettings">
          <text class="head-btn-icon">⚙</text>
          <text class="head-btn-text">设置</text>
        </view>
      </view>
    </view>

    <!-- 离线状态条 + 版本 + 更新入口 -->
    <view class="offline-bar" @tap="goSettings">
      <view class="offline-left">
        <view :class="['dot', localReady ? 'dot-ok' : 'dot-warn']" />
        <text class="offline-status">{{ localReady ? '本地库就绪' : '本地库未初始化' }}</text>
        <text class="offline-version ywt-mono">{{ versionLabel }}</text>
      </view>
      <view class="offline-right">
        <text v-if="cardCountText" class="offline-count">{{ cardCountText }}</text>
        <text v-if="updateAvailable" class="update-badge">有新版本</text>
        <text v-else class="update-link">更新 ›</text>
      </view>
    </view>

    <!-- 同步进度（有同步任务时显示） -->
    <view v-if="syncProgress" class="sync-tip">
      <view class="sync-tip-head">
        <text class="sync-tip-text">{{ syncProgress.message || '正在同步离线库…' }}</text>
        <text class="sync-tip-percent ywt-mono">{{ syncProgress.percent || 0 }}%</text>
      </view>
      <view class="progress-track">
        <view class="progress-fill" :style="{ width: `${Math.max(2, syncProgress.percent || 0)}%` }" />
      </view>
    </view>

    <!-- 搜索区 -->
    <view class="hero">
      <text class="ywt-kicker">LOCAL FIRST</text>
      <text class="hero-title">查故障，先查本机。</text>
      <text class="hero-sub">本地 SQLite 优先 · 未收录再联网 · 断网也能查</text>

      <view class="search-bar">
        <input
          v-model="queryInput"
          class="search-input"
          type="text"
          confirm-type="search"
          maxlength="150"
          placeholder="品牌 / 机型 / 故障代码 / 现象"
          placeholder-class="search-placeholder"
          :disabled="searching"
          @confirm="onSubmit"
        />
        <view v-if="queryInput" class="search-clear" @tap="clearQuery">×</view>
        <button class="search-btn" :disabled="searching" @tap="onSubmit">
          {{ searching ? '查询中' : '搜索' }}
        </button>
      </view>

      <view class="example-row">
        <text class="example-label">试着搜：</text>
        <text v-for="example in examples" :key="example" class="example-chip" @tap="searchExample(example)">
          {{ example }}
        </text>
      </view>
    </view>

    <!-- 结果区 -->
    <view v-if="searched" class="result-area">
      <view class="result-head">
        <view class="result-head-left">
          <text class="result-source">{{ sourceText }}</text>
          <text v-if="result && result.elapsedMs != null" class="result-time ywt-mono">{{ result.elapsedMs }} ms</text>
          <text v-if="result && result.localHit" class="result-local-tag">本地命中 · 未发网络请求</text>
        </view>
        <text class="result-reset" @tap="resetSearch">重新输入</text>
      </view>

      <!-- 网络失败提示 -->
      <view v-if="result && result.networkError" class="notice notice-warn">
        <text class="notice-title">网络不可用</text>
        <text class="notice-text">{{ result.error }}</text>
        <view class="notice-actions">
          <view class="ywt-btn ywt-btn--small ywt-btn--ghost" @tap="retrySearch">重试</view>
          <view class="ywt-btn ywt-btn--small" @tap="goSettings">离线库设置</view>
        </view>
      </view>

      <!-- 无资料 / AI 失败 -->
      <view v-else-if="result && !result.ok" class="notice notice-empty">
        <text class="notice-title">{{ emptyTitle }}</text>
        <text class="notice-text">{{ emptyText }}</text>
        <view class="notice-actions">
          <view class="ywt-btn ywt-btn--small ywt-btn--ghost" @tap="resetSearch">换写法再搜</view>
        </view>
      </view>

      <view v-else-if="result && result.cards.length" class="card-list">
        <ResultCard
          v-for="(card, index) in result.cards"
          :key="card.id || index"
          :card="card"
          :source="result.source"
          :ai-pending="result.aiPending"
        />
        <view v-if="result.aiPending" class="pending-foot">
          <text class="pending-foot-text">AI 生成内容需管理员审核通过后才会进入正式库与离线库。</text>
        </view>
      </view>

      <view v-else-if="result && result.ok" class="notice notice-empty">
        <text class="notice-title">暂无相关资料</text>
        <text class="notice-text">本地库与资料库都没有匹配内容。把查询缩成「品牌 + 机型 + 代码」通常最准。</text>
      </view>

      <view v-if="result && result.localError" class="local-error">
        <text class="local-error-text">本地库查询异常：{{ result.localError }}（已尝试联网查询）</text>
      </view>
    </view>

    <!-- 首页信息层级：品牌 / 机型 / 最近查询 -->
    <view v-else class="home-blocks">
      <view class="home-block ywt-card">
        <view class="block-head">
          <text class="block-title">常用品牌</text>
          <text class="block-sub">{{ brands.length }} 个品牌快捷入口</text>
        </view>
        <view class="brand-grid">
          <text v-for="brand in brands" :key="brand" class="brand-chip" @tap="quickSearch(brand)">{{ brand }}</text>
        </view>
      </view>

      <view class="home-block ywt-card">
        <view class="block-head">
          <text class="block-title">常用机型</text>
          <text class="block-sub">按查询频次排序</text>
        </view>
        <view v-if="commonModels.length" class="model-grid">
          <view v-for="item in commonModels" :key="item.model" class="model-chip" @tap="quickSearch(item.model)">
            <text class="model-name">{{ item.model }}</text>
            <text class="model-count">{{ item.count }} 次</text>
          </view>
        </view>
        <text v-else class="block-empty">查过几次之后，常用机型和故障代码会排在这里。</text>
      </view>

      <view class="home-block ywt-card">
        <view class="block-head">
          <text class="block-title">最近查询</text>
          <text class="block-link" @tap="goHistory">全部 ›</text>
        </view>
        <view v-if="recentHistory.length" class="recent-list">
          <view v-for="item in recentHistory" :key="`${item.query}-${item.at}`" class="recent-item" @tap="quickSearch(item.query)">
            <text class="recent-query">{{ item.query }}</text>
            <text class="recent-meta">{{ sourceLabelText(item.source) }} · {{ relativeTime(item.at) }}</text>
          </view>
        </view>
        <text v-else class="block-empty">还没有查询记录。先从上面的搜索框查一个故障代码。</text>
      </view>

      <view class="home-block offline-card ywt-card" @tap="goSettings">
        <view class="offline-card-left">
          <text class="block-title">离线故障库</text>
          <text class="offline-card-meta">
            版本 {{ versionLabel }} · {{ cardCountText || '尚未同步' }}
          </text>
          <text class="offline-card-meta">
            {{ lastSyncText }}
          </text>
        </view>
        <view class="ywt-btn ywt-btn--small ywt-btn--amber">更新 / 设置</view>
      </view>

      <text class="home-foot">
        本地库仅包含管理员审核通过的正式故障卡；AI 生成内容会标注「待审核」，审核通过后才会进入离线库。
      </text>
    </view>
  </view>
</template>

<script setup>
import { computed, onUnmounted, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { config, COMMON_BRANDS } from '../../config.js'
import ResultCard from '../../components/ResultCard.vue'
import { performSearch } from '../../utils/search-flow.js'
import { searchLocalCards, getLocalStats } from '../../utils/sqlite.js'
import { searchRemote } from '../../utils/api.js'
import { trackSearch } from '../../utils/telemetry.js'
import {
  addHistoryEntry,
  listHistory,
  listCommonModels,
  recordCommonModelsFromQuery,
  getSyncState,
  getOfflineVersion,
  getLocalCardCount,
} from '../../utils/storage.js'
import { checkForUpdates, onSyncProgress } from '../../utils/sync.js'
import { formatRelativeTime, sourceLabel } from '../../utils/util.js'

const queryInput = ref('')
const searching = ref(false)
const searched = ref(false)
const result = ref(null)
const localStats = ref({ version: '', cardCount: 0, ftsAvailable: false, lastSyncAt: '' })
const updateInfo = ref({ updateAvailable: false, latestVersion: '' })
const historyItems = ref([])
const commonModels = ref([])
const syncProgress = ref(null)
const checkingUpdate = ref(false)

const brands = COMMON_BRANDS
const examples = ['惠普 M706 59', '理光 SC542', '兄弟 E030']

let unsubscribeProgress = null
let lastUpdateCheckAt = 0

const localReady = computed(() => Boolean(localStats.value.version) || Number(localStats.value.cardCount) > 0)
const versionLabel = computed(() => localStats.value.version || getOfflineVersion() || '未同步')
const cardCountText = computed(() => {
  const count = Number(localStats.value.cardCount) || getLocalCardCount() || 0
  return count > 0 ? `${count.toLocaleString()} 条` : ''
})
const updateAvailable = computed(() => Boolean(updateInfo.value.updateAvailable))
const recentHistory = computed(() => historyItems.value.slice(0, 5))
const lastSyncText = computed(() => {
  const lastSyncAt = localStats.value.lastSyncAt || getSyncState().lastSyncAt
  if (!lastSyncAt) return '尚未同步过离线库'
  return `上次同步 ${formatRelativeTime(lastSyncAt)}`
})
const sourceText = computed(() => {
  if (!result.value) return '查询结果'
  if (result.value.localHit) return '本地库命中'
  return sourceLabel(result.value.source)
})
const emptyTitle = computed(() => {
  if (result.value && result.value.aiFailed) return '暂无相关资料'
  return '没有找到匹配的故障说明'
})
const emptyText = computed(() => {
  if (result.value && result.value.message) return result.value.message
  return '把查询缩成「品牌 + 机型 + 代码」通常最准，例如「惠普 M706 59」。'
})

function sourceLabelText(source) {
  return sourceLabel(source)
}

function relativeTime(time) {
  return formatRelativeTime(time)
}

async function refreshLocalState() {
  try {
    const stats = await getLocalStats()
    localStats.value = stats
  } catch (error) {
    console.warn('[ywt] 读取本地库统计失败', error)
  }
}

function refreshHomeData() {
  historyItems.value = listHistory()
  commonModels.value = listCommonModels()
}

async function refreshUpdateBadge() {
  if (checkingUpdate.value) return
  if (Date.now() - lastUpdateCheckAt < 10 * 60 * 1000) return
  checkingUpdate.value = true
  lastUpdateCheckAt = Date.now()
  try {
    const info = await checkForUpdates()
    updateInfo.value = {
      updateAvailable: Boolean(info.updateAvailable),
      latestVersion: info.latestVersion || '',
      required: Boolean(info.required),
    }
  } catch (error) {
    // 离线/未登录时静默失败，不影响搜索
  } finally {
    checkingUpdate.value = false
  }
}

onShow(() => {
  refreshLocalState()
  refreshHomeData()
  refreshUpdateBadge()
})

async function doSearch(rawQuery) {
  const text = String(rawQuery == null ? queryInput.value : rawQuery).trim()
  if (!text) {
    uni.showToast({ title: '请输入品牌、机型或故障代码', icon: 'none' })
    return
  }
  if (searching.value) return
  queryInput.value = text
  searching.value = true
  searched.value = true
  result.value = null

  try {
    const searchResult = await performSearch(
      {
        localSearch: (query) => searchLocalCards(query, { limit: config.searchLimit }),
        remoteSearch: searchRemote,
        trackSearch,
        limit: config.searchLimit,
      },
      text
    )
    result.value = searchResult
    if (searchResult.source && searchResult.source !== 'invalid') {
      addHistoryEntry(text, searchResult.source)
      recordCommonModelsFromQuery(text)
      refreshHomeData()
      refreshLocalState()
    }
  } catch (error) {
    result.value = {
      ok: false,
      source: 'none',
      cards: [],
      localHit: false,
      remoteCalls: 0,
      elapsedMs: 0,
      error: `查询失败：${error && error.message ? error.message : error}`,
      networkError: true,
    }
  } finally {
    searching.value = false
  }
}

function onSubmit() {
  doSearch()
}

function quickSearch(text) {
  queryInput.value = ''
  doSearch(text)
}

function searchExample(example) {
  doSearch(example)
}

function retrySearch() {
  const text = result.value && result.value.query ? result.value.query : queryInput.value
  doSearch(text)
}

function resetSearch() {
  searched.value = false
  result.value = null
  queryInput.value = ''
}

function clearQuery() {
  queryInput.value = ''
}

function goHistory() {
  uni.navigateTo({ url: '/pages/history/history' })
}

function goSettings() {
  uni.navigateTo({ url: '/pages/settings/settings' })
}

unsubscribeProgress = onSyncProgress((event) => {
  syncProgress.value = event
  if (event.phase === 'done' || event.phase === 'error') {
    setTimeout(() => {
      syncProgress.value = null
    }, 4000)
    refreshLocalState()
    if (event.phase === 'done') {
      updateInfo.value = { ...updateInfo.value, updateAvailable: false }
    }
  }
})

onUnmounted(() => {
  if (typeof unsubscribeProgress === 'function') unsubscribeProgress()
})
</script>

<style lang="scss" scoped>
.home-page {
  padding-top: 20rpx;
}

.home-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20rpx;
}

.brand-block {
  display: flex;
  align-items: center;
  gap: 16rpx;
}

.brand-logo {
  width: 76rpx;
  height: 76rpx;
  border-radius: 20rpx;
  box-shadow: 6rpx 6rpx 0 rgba(12, 113, 105, 0.18);
}

.brand-text {
  display: flex;
  flex-direction: column;
}

.brand-name {
  font-size: 34rpx;
  font-weight: 800;
  letter-spacing: 2rpx;
  color: var(--ink);
}

.brand-sub {
  font-size: 20rpx;
  color: var(--muted);
  letter-spacing: 1rpx;
}

.header-actions {
  display: flex;
  gap: 12rpx;
}

.head-btn {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  width: 84rpx;
  height: 76rpx;
  border-radius: 20rpx;
  background: rgba(255, 253, 248, 0.82);
  border: 1rpx solid var(--line);
}

.head-btn-icon {
  font-size: 28rpx;
  line-height: 1.1;
  color: var(--ink);
}

.head-btn-text {
  font-size: 18rpx;
  color: var(--muted);
}

.offline-bar {
  margin-top: 22rpx;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16rpx;
  padding: 16rpx 22rpx;
  border-radius: 18rpx;
  background: rgba(255, 253, 248, 0.9);
  border: 1rpx solid var(--line);
}

.offline-left {
  display: flex;
  align-items: center;
  gap: 12rpx;
  flex-wrap: wrap;
}

.dot {
  width: 14rpx;
  height: 14rpx;
  border-radius: 50%;
}

.dot-ok {
  background: var(--teal);
  box-shadow: 0 0 0 6rpx rgba(12, 113, 105, 0.12);
}

.dot-warn {
  background: var(--amber);
  box-shadow: 0 0 0 6rpx rgba(199, 106, 16, 0.12);
}

.offline-status {
  font-size: 23rpx;
  font-weight: 600;
  color: var(--ink-soft);
}

.offline-version {
  font-size: 21rpx;
  color: var(--teal);
}

.offline-right {
  display: flex;
  align-items: center;
  gap: 12rpx;
  flex: none;
}

.offline-count {
  font-size: 20rpx;
  color: var(--muted);
}

.update-badge {
  padding: 6rpx 14rpx;
  border-radius: 999rpx;
  background: var(--amber);
  color: #fffdf7;
  font-size: 20rpx;
  font-weight: 700;
}

.update-link {
  font-size: 22rpx;
  color: var(--muted);
}

.sync-tip {
  margin-top: 18rpx;
  padding: 18rpx 22rpx;
  border-radius: 18rpx;
  background: var(--amber-soft);
  border: 1rpx solid #efd2a8;
}

.sync-tip-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12rpx;
  margin-bottom: 12rpx;
}

.sync-tip-text {
  font-size: 22rpx;
  color: #7a5a2c;
}

.sync-tip-percent {
  font-size: 22rpx;
  color: #8a4a0b;
  font-weight: 700;
}

.progress-track {
  height: 10rpx;
  border-radius: 999rpx;
  background: rgba(199, 106, 16, 0.18);
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  border-radius: 999rpx;
  background: var(--amber);
  transition: width 0.2s ease;
}

.hero {
  margin-top: 30rpx;
  padding: 30rpx 28rpx 26rpx;
  border-radius: 30rpx;
  background: linear-gradient(135deg, #fffdf8 0%, #fbf6ea 100%);
  border: 1rpx solid var(--line);
  box-shadow: 0 18rpx 44rpx rgba(58, 51, 39, 0.07);
}

.hero-title {
  display: block;
  margin-top: 12rpx;
  font-size: 48rpx;
  font-weight: 800;
  letter-spacing: 1rpx;
  line-height: 1.3;
  color: var(--ink);
}

.hero-sub {
  display: block;
  margin-top: 8rpx;
  font-size: 24rpx;
  color: var(--muted);
  letter-spacing: 0.5rpx;
}

.search-bar {
  margin-top: 24rpx;
  display: flex;
  align-items: center;
  gap: 14rpx;
  padding: 10rpx 10rpx 10rpx 24rpx;
  border-radius: 999rpx;
  background: #fff;
  border: 2rpx solid var(--ink);
  box-shadow: 0 10rpx 24rpx rgba(23, 20, 14, 0.08);
}

.search-input {
  flex: 1;
  min-width: 0;
  height: 68rpx;
  font-size: 28rpx;
  color: var(--ink);
}

.search-placeholder {
  color: #b0a697;
  font-size: 26rpx;
}

.search-clear {
  flex: none;
  width: 44rpx;
  height: 44rpx;
  line-height: 42rpx;
  text-align: center;
  border-radius: 50%;
  background: var(--paper);
  color: var(--muted);
  font-size: 28rpx;
}

.search-btn {
  flex: none;
  margin: 0;
  width: 132rpx;
  height: 68rpx;
  line-height: 68rpx;
  border-radius: 999rpx;
  background: var(--ink);
  color: #fffdf7;
  font-size: 27rpx;
  font-weight: 700;
  text-align: center;
}

.search-btn::after {
  border: none;
}

.search-btn[disabled] {
  opacity: 0.65;
}

.example-row {
  margin-top: 20rpx;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10rpx;
}

.example-label {
  font-size: 20rpx;
  color: var(--muted);
  letter-spacing: 1rpx;
}

.example-chip {
  padding: 6rpx 14rpx;
  border-radius: 999rpx;
  border: 1rpx dashed #cfc4b1;
  font-size: 21rpx;
  color: #6d5f4c;
  font-family: 'Cascadia Code', 'Consolas', monospace;
}

.result-area {
  margin-top: 28rpx;
}

.result-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16rpx;
  margin-bottom: 20rpx;
}

.result-head-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12rpx;
}

.result-source {
  font-size: 27rpx;
  font-weight: 800;
  color: var(--ink);
  letter-spacing: 1rpx;
}

.result-time {
  font-size: 20rpx;
  color: var(--muted);
}

.result-local-tag {
  padding: 4rpx 12rpx;
  border-radius: 8rpx;
  background: var(--teal-soft);
  color: var(--teal);
  font-size: 19rpx;
  font-weight: 600;
}

.result-reset {
  flex: none;
  font-size: 23rpx;
  color: var(--amber);
}

.notice {
  padding: 28rpx;
  border-radius: 24rpx;
  border: 1rpx solid var(--line);
  background: var(--card);
  margin-bottom: 24rpx;
}

.notice-warn {
  background: var(--amber-soft);
  border-color: #efd2a8;
}

.notice-title {
  display: block;
  font-size: 30rpx;
  font-weight: 800;
  color: var(--ink);
}

.notice-text {
  display: block;
  margin-top: 10rpx;
  font-size: 24rpx;
  line-height: 1.75;
  color: var(--ink-soft);
}

.notice-actions {
  margin-top: 20rpx;
  display: flex;
  gap: 14rpx;
}

.pending-foot {
  padding: 4rpx 8rpx 12rpx;
}

.pending-foot-text {
  font-size: 21rpx;
  color: var(--muted);
  line-height: 1.6;
}

.local-error {
  padding: 14rpx 18rpx;
  border-radius: 14rpx;
  background: var(--red-soft);
  margin-bottom: 20rpx;
}

.local-error-text {
  font-size: 21rpx;
  color: #7c3026;
  line-height: 1.6;
}

.home-blocks {
  margin-top: 30rpx;
  display: flex;
  flex-direction: column;
  gap: 22rpx;
}

.home-block {
  padding: 26rpx;
}

.block-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16rpx;
  margin-bottom: 18rpx;
}

.block-title {
  font-size: 29rpx;
  font-weight: 800;
  color: var(--ink);
  letter-spacing: 1rpx;
}

.block-sub {
  font-size: 20rpx;
  color: var(--muted);
}

.block-link {
  font-size: 22rpx;
  color: var(--amber);
}

.block-empty {
  display: block;
  font-size: 23rpx;
  line-height: 1.7;
  color: var(--muted);
}

.brand-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 12rpx;
}

.brand-chip {
  padding: 12rpx 24rpx;
  border-radius: 14rpx;
  background: var(--paper);
  border: 1rpx solid var(--line);
  font-size: 24rpx;
  color: var(--ink-soft);
}

.brand-chip:active {
  background: var(--amber-soft);
  border-color: #e3bd8d;
}

.model-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 14rpx;
}

.model-chip {
  display: flex;
  align-items: baseline;
  gap: 10rpx;
  padding: 12rpx 20rpx;
  border-radius: 14rpx;
  background: #fbf7ee;
  border: 1rpx solid var(--line);
}

.model-name {
  font-size: 24rpx;
  font-weight: 700;
  color: var(--ink);
  font-family: 'Cascadia Code', 'Consolas', monospace;
}

.model-count {
  font-size: 19rpx;
  color: var(--muted);
}

.recent-list {
  display: flex;
  flex-direction: column;
}

.recent-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16rpx;
  padding: 18rpx 0;
  border-bottom: 1rpx dashed var(--line);
}

.recent-item:last-child {
  border-bottom: none;
  padding-bottom: 0;
}

.recent-query {
  flex: 1;
  min-width: 0;
  font-size: 26rpx;
  color: var(--ink-soft);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.recent-meta {
  flex: none;
  font-size: 20rpx;
  color: var(--muted);
}

.offline-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20rpx;
  background: linear-gradient(135deg, #17140e 0%, #2c261b 100%);
  border-color: #17140e;
}

.offline-card-left {
  flex: 1;
  min-width: 0;
}

.offline-card .block-title {
  color: #f8f2e2;
}

.offline-card-meta {
  display: block;
  margin-top: 8rpx;
  font-size: 21rpx;
  color: #bdb29e;
  line-height: 1.6;
}

.home-foot {
  display: block;
  padding: 6rpx 12rpx 18rpx;
  font-size: 20rpx;
  line-height: 1.75;
  color: #9a8d7a;
}
</style>
