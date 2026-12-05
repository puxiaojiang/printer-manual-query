<template>
  <view class="ywt-page settings-page">
    <!-- 账号 -->
    <view class="section ywt-card">
      <view class="section-head">
        <text class="section-title">账号</text>
        <text class="section-tag">{{ tokenReady ? '已登录' : '未登录' }}</text>
      </view>

      <template v-if="user">
        <view class="user-row">
          <view class="user-avatar">{{ avatarText }}</view>
          <view class="user-info">
            <text class="user-name">{{ user.display_name || user.username }}</text>
            <text class="user-role">{{ roleText }}</text>
          </view>
          <view class="ywt-btn ywt-btn--small ywt-btn--ghost" @tap="onLogout">退出</view>
        </view>
        <text class="field-hint">已绑定旧系统账号，问题查询将关联账号与设备版本。</text>
      </template>

      <template v-else>
        <text class="field-hint">使用旧系统（印维通）账号密码登录，用于绑定设备与问题追踪；不登录也可使用设备免登录查询。</text>
        <view class="form-row">
          <text class="form-label">账号</text>
          <input v-model="username" class="form-input" type="text" placeholder="旧系统用户名" placeholder-class="input-placeholder" />
        </view>
        <view class="form-row">
          <text class="form-label">密码</text>
          <input v-model="password" class="form-input" password type="text" placeholder="密码" placeholder-class="input-placeholder" />
        </view>
        <view class="section-actions">
          <view class="ywt-btn ywt-btn--amber" :class="{ 'is-busy': loggingIn }" @tap="onLogin">
            {{ loggingIn ? '登录中…' : '登录' }}
          </view>
        </view>
      </template>

      <view class="device-line">
        <text class="device-label">设备号</text>
        <text class="device-value ywt-mono">{{ deviceId }}</text>
      </view>
    </view>

    <!-- 离线故障库 -->
    <view class="section ywt-card">
      <view class="section-head">
        <text class="section-title">离线故障库</text>
        <text class="section-tag">{{ stats.ftsAvailable ? 'FTS5 就绪' : 'LIKE 模式' }}</text>
      </view>

      <view class="kv-list">
        <view class="kv-row">
          <text class="kv-key">当前版本</text>
          <text class="kv-value ywt-mono">{{ stats.version || '未同步' }}</text>
        </view>
        <view class="kv-row">
          <text class="kv-key">故障卡数量</text>
          <text class="kv-value">{{ cardCountText }}</text>
        </view>
        <view class="kv-row">
          <text class="kv-key">上次同步</text>
          <text class="kv-value">{{ lastSyncText }}</text>
        </view>
        <view class="kv-row">
          <text class="kv-key">本地命中率口径</text>
          <text class="kv-value">本地命中不发起网络请求</text>
        </view>
      </view>

      <view v-if="syncSummary.lastError" class="error-box">
        <text class="error-title">上次同步失败</text>
        <text class="error-text">{{ syncSummary.lastError }}</text>
      </view>

      <view v-if="progress" class="sync-progress">
        <view class="sync-progress-head">
          <text class="sync-progress-text">{{ progress.message || phaseText }}</text>
          <text class="sync-progress-percent ywt-mono">{{ progress.percent || 0 }}%</text>
        </view>
        <view class="progress-track">
          <view class="progress-fill" :style="{ width: `${Math.max(2, progress.percent || 0)}%` }" />
        </view>
        <text class="sync-phase">阶段：{{ phaseText }}</text>
      </view>

      <view v-if="updateInfo" class="update-box" :class="{ 'update-box--new': updateInfo.updateAvailable }">
        <text class="update-title">
          {{ updateInfo.updateAvailable ? `发现新版本 ${updateInfo.latestVersion}` : '离线库已是最新版本' }}
        </text>
        <text v-if="updateInfo.required && updateInfo.updateAvailable" class="update-required">服务端标记为必须更新</text>
      </view>

      <view class="switch-row">
        <view class="switch-text">
          <text class="switch-title">自动更新</text>
          <text class="switch-sub">启动时检查，每日最多一次；建议保持开启</text>
        </view>
        <switch :checked="settings.autoUpdate" color="#0C7169" @change="onAutoUpdateChange" />
      </view>

      <view class="section-actions">
        <view class="ywt-btn ywt-btn--ghost" :class="{ 'is-busy': checking }" @tap="onCheckUpdate">
          {{ checking ? '检查中…' : '检查更新' }}
        </view>
        <view class="ywt-btn ywt-btn--amber" :class="{ 'is-busy': syncing }" @tap="onSyncNow">
          {{ syncing ? '更新中…' : updateInfo && updateInfo.updateAvailable ? '立即更新' : '同步离线库' }}
        </view>
      </view>

      <view class="danger-row">
        <view class="ywt-btn ywt-btn--small ywt-btn--ghost danger-btn" @tap="onRebuild">清理本地库并重建</view>
        <text class="danger-hint">本地库损坏或版本异常时使用；会清空本地故障卡，需重新同步。</text>
      </view>

      <view v-if="recentLogs.length" class="log-list">
        <text class="log-title">最近同步记录</text>
        <view v-for="log in recentLogs" :key="log.id" class="log-item">
          <text class="log-status" :class="{ 'log-status--error': log.status !== 'success' && log.status !== 'db_rebuilt' }">{{ log.status }}</text>
          <text class="log-detail">{{ log.detail || '-' }}</text>
        </view>
      </view>
    </view>

    <!-- 本地数据 -->
    <view class="section ywt-card">
      <view class="section-head">
        <text class="section-title">本地数据与埋点</text>
        <text class="section-tag">{{ pendingTelemetry }} 条待上报</text>
      </view>

      <view class="switch-row">
        <view class="switch-text">
          <text class="switch-title">匿名使用统计</text>
          <text class="switch-sub">仅上报来源/耗时/版本，不含个人信息；失败保留在本地</text>
        </view>
        <switch :checked="settings.telemetryEnabled" color="#0C7169" @change="onTelemetryChange" />
      </view>

      <view class="action-grid">
        <view class="ywt-btn ywt-btn--small ywt-btn--ghost" @tap="onClearHistory">清空搜索历史</view>
        <view class="ywt-btn ywt-btn--small ywt-btn--ghost" @tap="onFlushTelemetry">立即上报埋点</view>
      </view>
    </view>

    <!-- 网络 -->
    <view class="section ywt-card">
      <view class="section-head">
        <text class="section-title">服务地址</text>
        <text class="section-tag">调试</text>
      </view>
      <text class="field-hint">正式环境请保持默认配置；本地联调时可临时改为 FastAPI 地址（修改后会清除设备 Token 并重新注册）。</text>
      <input
        v-model="apiBaseInput"
        class="form-input api-input ywt-mono"
        type="text"
        placeholder="https://manual-api.example.com"
        placeholder-class="input-placeholder"
      />
      <view class="action-grid">
        <view class="ywt-btn ywt-btn--small ywt-btn--amber" @tap="onSaveApiBase">保存地址</view>
        <view class="ywt-btn ywt-btn--small ywt-btn--ghost" @tap="onResetApiBase">恢复默认</view>
      </view>
    </view>

    <!-- 关于 -->
    <view class="section ywt-card about-card">
      <view class="section-head">
        <text class="section-title">关于</text>
        <text class="section-tag">v{{ appVersion }}</text>
      </view>
      <text class="about-title">印维通 {{ appVersion }}</text>
      <text class="about-text">
        本地 SQLite 优先：命中本地故障库时不发起网络请求；未命中才调用新接口（设备 Token）。
        离线库仅包含管理员审核通过的正式故障卡，AI 生成内容会标注「待管理员审核」，审核通过后才会进入离线库。
      </text>
      <view class="kv-list">
        <view class="kv-row">
          <text class="kv-key">接口契约版本</text>
          <text class="kv-value ywt-mono">{{ contractVersion }}</text>
        </view>
        <view class="kv-row">
          <text class="kv-key">同步校验</text>
          <text class="kv-value">manifest HMAC-SHA256 + 分块 MD5</text>
        </view>
        <view class="kv-row">
          <text class="kv-key">平台</text>
          <text class="kv-value">{{ platformText }}</text>
        </view>
      </view>
      <text class="about-warn">安全提示：拆装定影器等高热/高压部件前务必断电；配件件号请以机型实物核对为准。</text>
    </view>
  </view>
</template>

<script setup>
import { computed, onUnmounted, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { config, getPublicConfigInfo } from '../../config.js'
import {
  getLocalStats,
  clearLocalCache,
  getRecentSyncLogs,
} from '../../utils/sqlite.js'
import {
  performSync,
  checkForUpdates,
  getSyncSummary,
  onSyncProgress,
} from '../../utils/sync.js'
import {
  loginWithPassword,
  logout,
  getCachedUser,
  hasValidToken,
  getApiBaseUrl,
  setApiBaseUrl,
} from '../../utils/api.js'
import {
  getSettings,
  saveSettings,
  getDeviceId,
  getPlatform,
  clearHistory,
  clearStoredToken,
} from '../../utils/storage.js'
import { flushTelemetry, getPendingTelemetryCount } from '../../utils/telemetry.js'
import { formatDateTime, formatRelativeTime } from '../../utils/util.js'

const stats = ref({ cardCount: 0, version: '', lastSyncAt: '', ftsAvailable: true })
const syncSummary = ref(getSyncSummary())
const settings = ref(getSettings())
const user = ref(getCachedUser())
const tokenReady = ref(hasValidToken())
const username = ref('')
const password = ref('')
const loggingIn = ref(false)
const syncing = ref(false)
const checking = ref(false)
const progress = ref(null)
const updateInfo = ref(null)
const recentLogs = ref([])
const pendingTelemetry = ref(getPendingTelemetryCount())
const deviceId = ref(getDeviceId())
const apiBaseInput = ref(getApiBaseUrl())
const publicConfig = getPublicConfigInfo()

const appVersion = config.version
const contractVersion = publicConfig.contractVersion
const platformValue = getPlatform()
const platformLabel = { android: 'Android', ios: 'iOS', h5: 'H5 预览' }
const platformText = platformLabel[platformValue] || platformValue

const avatarText = computed(() => {
  const name = (user.value && (user.value.display_name || user.value.username)) || '师'
  return String(name).slice(0, 1)
})

const roleText = computed(() => {
  const role = user.value && user.value.role
  if (role === 'admin') return '管理员'
  if (role === 'viewer') return '只读'
  return '普通用户'
})

const cardCountText = computed(() => {
  const count = Number(stats.value.cardCount) || 0
  return count > 0 ? `${count.toLocaleString()} 张` : '0 张'
})

const lastSyncText = computed(() => {
  const time = stats.value.lastSyncAt || syncSummary.value.lastSyncAt
  if (!time) return '尚未同步'
  return `${formatRelativeTime(time)}（${formatDateTime(time)}）`
})

const PHASE_LABELS = {
  checking: '检查版本',
  manifest: '校验 manifest',
  download: '下载分块',
  verify: '校验/解压',
  apply: '应用数据',
  done: '完成',
  error: '失败',
}
const phaseText = computed(() => {
  if (!progress.value) return ''
  return PHASE_LABELS[progress.value.phase] || progress.value.phase || ''
})

let unsubscribeProgress = null
unsubscribeProgress = onSyncProgress((event) => {
  progress.value = event
  if (event.phase === 'done') {
    syncing.value = false
    setTimeout(() => {
      progress.value = null
    }, 4000)
    loadAll()
  } else if (event.phase === 'error') {
    syncing.value = false
  }
})

async function loadAll() {
  try {
    stats.value = await getLocalStats()
  } catch (error) {
    // ignore
  }
  syncSummary.value = getSyncSummary()
  settings.value = getSettings()
  user.value = getCachedUser()
  tokenReady.value = hasValidToken()
  deviceId.value = getDeviceId()
  pendingTelemetry.value = getPendingTelemetryCount()
  try {
    recentLogs.value = (await getRecentSyncLogs(5)).slice(0, 5)
  } catch (error) {
    recentLogs.value = []
  }
}

onShow(loadAll)

async function onLogin() {
  if (loggingIn.value) return
  loggingIn.value = true
  try {
    const response = await loginWithPassword(username.value, password.value)
    user.value = response.user || { username: username.value }
    tokenReady.value = true
    password.value = ''
    uni.showToast({ title: '登录成功', icon: 'none' })
    loadAll()
  } catch (error) {
    uni.showModal({
      title: '登录失败',
      content: String(error && error.message ? error.message : error),
      showCancel: false,
    })
  } finally {
    loggingIn.value = false
  }
}

function onLogout() {
  uni.showModal({
    title: '退出登录',
    content: '退出后将清除本机登录状态，确定继续吗？',
    success: async (res) => {
      if (!res.confirm) return
      await logout()
      user.value = null
      tokenReady.value = false
      uni.showToast({ title: '已退出', icon: 'none' })
    },
  })
}

function onAutoUpdateChange(event) {
  settings.value = saveSettings({ autoUpdate: Boolean(event.detail.value) })
}

function onTelemetryChange(event) {
  settings.value = saveSettings({ telemetryEnabled: Boolean(event.detail.value) })
}

async function onCheckUpdate() {
  if (checking.value) return
  checking.value = true
  try {
    const info = await checkForUpdates()
    updateInfo.value = {
      updateAvailable: Boolean(info.updateAvailable),
      latestVersion: info.latestVersion,
      required: Boolean(info.required),
    }
    uni.showToast({
      title: info.updateAvailable ? `发现新版本 ${info.latestVersion}` : '已是最新版本',
      icon: 'none',
    })
  } catch (error) {
    uni.showToast({ title: `检查失败：${error && error.message ? error.message : error}`, icon: 'none' })
  } finally {
    checking.value = false
  }
}

async function onSyncNow() {
  if (syncing.value) return
  syncing.value = true
  progress.value = { phase: 'checking', percent: 1, message: '准备同步…' }
  try {
    const result = await performSync({ manual: true })
    if (result.updated) {
      uni.showToast({ title: `离线库已更新至 ${result.version}`, icon: 'none' })
    } else {
      uni.showToast({ title: result.message || '已是最新版本', icon: 'none' })
    }
    loadAll()
  } catch (error) {
    uni.showModal({
      title: '离线库更新失败',
      content: String(error && error.message ? error.message : error),
      showCancel: false,
    })
  } finally {
    syncing.value = false
  }
}

function onRebuild() {
  uni.showModal({
    title: '清理本地库并重建',
    content: '将清空本机离线故障卡（不影响服务器数据），需要重新同步。确定继续吗？',
    confirmText: '清理',
    confirmColor: '#A53F32',
    success: async (res) => {
      if (!res.confirm) return
      try {
        await clearLocalCache()
        updateInfo.value = null
        syncSummary.value = getSyncSummary()
        await loadAll()
        uni.showToast({ title: '本地库已清理', icon: 'none' })
      } catch (error) {
        uni.showToast({ title: '清理失败', icon: 'none' })
      }
    },
  })
}

function onClearHistory() {
  uni.showModal({
    title: '清空搜索历史',
    content: '清空后不可恢复，确定继续吗？',
    success: (res) => {
      if (res.confirm) {
        clearHistory()
        uni.showToast({ title: '已清空', icon: 'none' })
      }
    },
  })
}

async function onFlushTelemetry() {
  const result = await flushTelemetry({ force: true })
  pendingTelemetry.value = getPendingTelemetryCount()
  uni.showToast({
    title: result.sent > 0 ? `已上报 ${result.sent} 条` : '暂无可上报数据',
    icon: 'none',
  })
}

function onSaveApiBase() {
  const value = String(apiBaseInput.value || '').trim()
  setApiBaseUrl(value)
  clearStoredToken()
  tokenReady.value = false
  apiBaseInput.value = getApiBaseUrl()
  uni.showToast({ title: '服务地址已保存，将重新注册设备', icon: 'none' })
}

function onResetApiBase() {
  setApiBaseUrl('')
  clearStoredToken()
  tokenReady.value = false
  apiBaseInput.value = getApiBaseUrl()
  uni.showToast({ title: '已恢复默认地址', icon: 'none' })
}

onUnmounted(() => {
  if (typeof unsubscribeProgress === 'function') unsubscribeProgress()
})
</script>

<style lang="scss" scoped>
.settings-page {
  padding-top: 24rpx;
  display: flex;
  flex-direction: column;
  gap: 24rpx;
}

.section {
  padding: 28rpx;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16rpx;
  margin-bottom: 18rpx;
}

.section-title {
  font-size: 30rpx;
  font-weight: 800;
  color: var(--ink);
  letter-spacing: 1rpx;
}

.section-tag {
  font-size: 19rpx;
  color: var(--teal);
  background: var(--teal-soft);
  padding: 4rpx 12rpx;
  border-radius: 999rpx;
}

.user-row {
  display: flex;
  align-items: center;
  gap: 18rpx;
  margin-bottom: 10rpx;
}

.user-avatar {
  flex: none;
  width: 76rpx;
  height: 76rpx;
  border-radius: 50%;
  background: var(--ink);
  color: var(--yellow);
  font-size: 32rpx;
  font-weight: 800;
  line-height: 76rpx;
  text-align: center;
}

.user-info {
  flex: 1;
  min-width: 0;
}

.user-name {
  display: block;
  font-size: 29rpx;
  font-weight: 700;
  color: var(--ink);
}

.user-role {
  display: block;
  margin-top: 2rpx;
  font-size: 21rpx;
  color: var(--muted);
}

.form-row {
  display: flex;
  align-items: center;
  gap: 16rpx;
  padding: 16rpx 0;
  border-bottom: 1rpx dashed var(--line);
}

.form-label {
  flex: none;
  width: 88rpx;
  font-size: 24rpx;
  color: var(--muted);
}

.form-input {
  flex: 1;
  min-width: 0;
  height: 62rpx;
  font-size: 26rpx;
  color: var(--ink);
}

.input-placeholder {
  color: #b6ab9b;
  font-size: 24rpx;
}

.field-hint {
  display: block;
  font-size: 21rpx;
  line-height: 1.75;
  color: var(--muted);
  margin-bottom: 10rpx;
}

.section-actions {
  margin-top: 22rpx;
  display: flex;
  gap: 16rpx;
}

.section-actions .ywt-btn {
  flex: 1;
}

.is-busy {
  opacity: 0.65;
}

.device-line {
  margin-top: 22rpx;
  padding-top: 18rpx;
  border-top: 1rpx dashed var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16rpx;
}

.device-label {
  font-size: 22rpx;
  color: var(--muted);
}

.device-value {
  font-size: 21rpx;
  color: var(--ink-soft);
}

.kv-list {
  display: flex;
  flex-direction: column;
  gap: 2rpx;
}

.kv-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20rpx;
  padding: 14rpx 0;
  border-bottom: 1rpx dashed var(--line);
}

.kv-row:last-child {
  border-bottom: none;
}

.kv-key {
  flex: none;
  font-size: 23rpx;
  color: var(--muted);
}

.kv-value {
  flex: 1;
  text-align: right;
  font-size: 24rpx;
  color: var(--ink-soft);
  word-break: break-all;
}

.error-box {
  margin-top: 16rpx;
  padding: 16rpx 18rpx;
  border-radius: 14rpx;
  background: var(--red-soft);
  border-left: 6rpx solid var(--red);
}

.error-title {
  display: block;
  font-size: 22rpx;
  font-weight: 700;
  color: #7c3026;
}

.error-text {
  display: block;
  margin-top: 6rpx;
  font-size: 21rpx;
  line-height: 1.6;
  color: #8b3b30;
}

.sync-progress {
  margin-top: 18rpx;
  padding: 18rpx;
  border-radius: 16rpx;
  background: var(--amber-soft);
  border: 1rpx solid #efd2a8;
}

.sync-progress-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12rpx;
  margin-bottom: 12rpx;
}

.sync-progress-text {
  font-size: 22rpx;
  color: #7a5a2c;
}

.sync-progress-percent {
  font-size: 22rpx;
  font-weight: 700;
  color: #8a4a0b;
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

.sync-phase {
  display: block;
  margin-top: 10rpx;
  font-size: 20rpx;
  color: #9a7a4a;
}

.update-box {
  margin-top: 18rpx;
  padding: 16rpx 18rpx;
  border-radius: 14rpx;
  background: var(--paper);
  border: 1rpx solid var(--line);
}

.update-box--new {
  background: var(--teal-soft);
  border-color: #c8ded8;
}

.update-title {
  display: block;
  font-size: 23rpx;
  font-weight: 600;
  color: var(--ink-soft);
}

.update-required {
  display: block;
  margin-top: 4rpx;
  font-size: 20rpx;
  color: var(--red);
}

.switch-row {
  margin-top: 20rpx;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20rpx;
  padding-top: 18rpx;
  border-top: 1rpx dashed var(--line);
}

.switch-text {
  flex: 1;
  min-width: 0;
}

.switch-title {
  display: block;
  font-size: 25rpx;
  font-weight: 600;
  color: var(--ink);
}

.switch-sub {
  display: block;
  margin-top: 4rpx;
  font-size: 20rpx;
  line-height: 1.6;
  color: var(--muted);
}

.danger-row {
  margin-top: 22rpx;
  display: flex;
  align-items: center;
  gap: 16rpx;
}

.danger-btn {
  flex: none;
  color: var(--red);
  border-color: #e3c3bc;
}

.danger-hint {
  flex: 1;
  font-size: 19rpx;
  line-height: 1.6;
  color: var(--muted);
}

.log-list {
  margin-top: 22rpx;
  padding-top: 18rpx;
  border-top: 1rpx dashed var(--line);
}

.log-title {
  display: block;
  font-size: 23rpx;
  font-weight: 700;
  color: var(--ink-soft);
  margin-bottom: 10rpx;
}

.log-item {
  display: flex;
  gap: 12rpx;
  padding: 8rpx 0;
}

.log-status {
  flex: none;
  font-size: 19rpx;
  color: var(--teal);
  font-family: 'Cascadia Code', 'Consolas', monospace;
}

.log-status--error {
  color: var(--red);
}

.log-detail {
  flex: 1;
  font-size: 19rpx;
  line-height: 1.6;
  color: var(--muted);
  word-break: break-all;
}

.action-grid {
  display: flex;
  gap: 16rpx;
  margin-top: 20rpx;
}

.action-grid .ywt-btn {
  flex: 1;
}

.api-input {
  height: 70rpx;
  padding: 0 20rpx;
  border: 1rpx solid var(--line);
  border-radius: 14rpx;
  background: #fbf7ee;
}

.about-title {
  display: block;
  font-size: 28rpx;
  font-weight: 800;
  color: var(--ink);
}

.about-text {
  display: block;
  margin-top: 10rpx;
  font-size: 22rpx;
  line-height: 1.8;
  color: var(--ink-soft);
}

.about-warn {
  display: block;
  margin-top: 18rpx;
  padding: 14rpx 16rpx;
  border-radius: 12rpx;
  background: var(--red-soft);
  font-size: 21rpx;
  line-height: 1.7;
  color: #7c3026;
}
</style>
