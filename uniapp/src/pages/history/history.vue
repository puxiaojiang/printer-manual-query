<template>
  <view class="ywt-page history-page">
    <view class="history-head">
      <view>
        <text class="ywt-kicker">HISTORY</text>
        <text class="history-title">搜索历史</text>
        <text class="history-sub">只保存在本机，最多 {{ limit }} 条</text>
      </view>
      <view v-if="items.length" class="ywt-btn ywt-btn--small ywt-btn--ghost" @tap="onClear">清空</view>
    </view>

    <view v-if="items.length" class="history-list ywt-card">
      <view v-for="(item, index) in items" :key="`${item.query}-${item.at}-${index}`" class="history-item" @tap="openItem(item)">
        <view class="history-item-main">
          <text class="history-query">{{ item.query }}</text>
          <view class="history-meta">
            <text class="history-source">{{ sourceText(item.source) }}</text>
            <text class="history-time">{{ formatRelativeTime(item.at) }}</text>
          </view>
        </view>
        <text class="history-arrow">›</text>
      </view>
    </view>

    <view v-else class="empty-box ywt-card">
      <text class="empty-mark">⌕</text>
      <text class="empty-title">还没有查询记录</text>
      <text class="empty-text">查过的品牌、机型和故障代码会保存在这台手机上，点击即可再次查询。</text>
      <view class="ywt-btn ywt-btn--amber" @tap="goHome">去搜索</view>
    </view>

    <text v-if="items.length" class="history-foot">历史记录仅存本地，不会上传服务器；清除后不可恢复。</text>
  </view>
</template>

<script setup>
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { config } from '../../config.js'
import { listHistory, clearHistory } from '../../utils/storage.js'
import { formatRelativeTime, sourceLabel } from '../../utils/util.js'

const items = ref([])
const limit = config.historyLimit

function load() {
  items.value = listHistory()
}

function sourceText(source) {
  return sourceLabel(source)
}

onShow(load)

function openItem(item) {
  uni.navigateTo({ url: `/pages/result/result?q=${encodeURIComponent(item.query)}` })
}

function onClear() {
  uni.showModal({
    title: '清空搜索历史',
    content: '清空后不可恢复，确定继续吗？',
    confirmText: '清空',
    confirmColor: '#C76A10',
    success: (res) => {
      if (res.confirm) {
        clearHistory()
        load()
        uni.showToast({ title: '已清空', icon: 'none' })
      }
    },
  })
}

function goHome() {
  uni.reLaunch({ url: '/pages/index/index' })
}
</script>

<style lang="scss" scoped>
.history-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20rpx;
  padding: 12rpx 8rpx 26rpx;
}

.history-title {
  display: block;
  margin-top: 10rpx;
  font-size: 40rpx;
  font-weight: 800;
  color: var(--ink);
}

.history-sub {
  display: block;
  margin-top: 6rpx;
  font-size: 21rpx;
  color: var(--muted);
}

.history-list {
  padding: 4rpx 26rpx;
}

.history-item {
  display: flex;
  align-items: center;
  gap: 16rpx;
  padding: 24rpx 0;
  border-bottom: 1rpx dashed var(--line);
}

.history-item:last-child {
  border-bottom: none;
}

.history-item-main {
  flex: 1;
  min-width: 0;
}

.history-query {
  display: block;
  font-size: 28rpx;
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.history-meta {
  margin-top: 8rpx;
  display: flex;
  align-items: center;
  gap: 12rpx;
}

.history-source {
  padding: 2rpx 10rpx;
  border-radius: 6rpx;
  background: var(--teal-soft);
  color: var(--teal);
  font-size: 18rpx;
}

.history-time {
  font-size: 20rpx;
  color: var(--muted);
}

.history-arrow {
  flex: none;
  font-size: 36rpx;
  color: #c2b6a3;
}

.empty-box {
  padding: 60rpx 40rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
}

.empty-mark {
  width: 96rpx;
  height: 96rpx;
  line-height: 96rpx;
  border-radius: 50%;
  border: 2rpx solid var(--line);
  color: var(--amber);
  font-size: 44rpx;
  text-align: center;
}

.empty-title {
  margin-top: 24rpx;
  font-size: 30rpx;
  font-weight: 800;
  color: var(--ink);
}

.empty-text {
  margin-top: 12rpx;
  margin-bottom: 28rpx;
  font-size: 23rpx;
  line-height: 1.8;
  color: var(--muted);
}

.history-foot {
  display: block;
  margin-top: 24rpx;
  text-align: center;
  font-size: 20rpx;
  color: #9a8d7a;
}
</style>
