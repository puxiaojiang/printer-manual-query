<script>
import { initLocalDatabase, getLocalStats } from './utils/sqlite.js'
import { autoSyncOnLaunch, reportCurrentVersion } from './utils/sync.js'
import { startTelemetryAutoFlush, flushTelemetry } from './utils/telemetry.js'

export default {
  onLaunch() {
    this.bootstrap()
  },
  onHide() {
    // 退到后台时尽量把本地埋点发出去（失败保留队列）
    flushTelemetry().catch(() => undefined)
  },
  methods: {
    /**
     * 启动初始化（docs/01 §2.1）：
     * 1. 打开本地 SQLite（WAL/索引/FTS5，损坏自动重建）
     * 2. 后台检查离线库更新（自动更新开关 + 每日一次）
     * 3. 上报 App/离线库版本（失败静默）
     * 4. 启动埋点定时批量上报
     */
    async bootstrap() {
      try {
        await initLocalDatabase()
      } catch (error) {
        console.error('[ywt] 本地数据库初始化失败：', error)
        uni.showToast({ title: '本地库初始化失败，将使用在线查询', icon: 'none', duration: 2500 })
      }

      // 不阻塞首屏：延迟执行网络相关初始化
      setTimeout(async () => {
        try {
          const stats = await getLocalStats()
          if (stats && stats.version) {
            // 启动上报（失败不提示）
            reportCurrentVersion().catch(() => undefined)
          }
        } catch (error) {
          // ignore
        }
        startTelemetryAutoFlush()
        flushTelemetry().catch(() => undefined)
        autoSyncOnLaunch().catch(() => undefined)
      }, 600)
    },
  },
}
</script>

<style>
/* ============ 全局暖色设计 token（沿用旧首页信息层级与暖色基调） ============ */
page {
  --ink: #17140e;
  --ink-soft: #3a3327;
  --muted: #7a6f60;
  --paper: #f4efe1;
  --paper-deep: #eae2d2;
  --card: #fffdf8;
  --line: #e0d7c6;
  --amber: #c76a10;
  --amber-soft: #f8e8d2;
  --yellow: #f0c400;
  --teal: #0c7169;
  --teal-soft: #e7f1ee;
  --red: #a53f32;
  --red-soft: #fbebe7;

  background-color: #f8f5ee;
  color: var(--ink);
  font-family: 'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', system-ui, -apple-system, sans-serif;
  font-size: 28rpx;
  line-height: 1.6;
  -webkit-font-smoothing: antialiased;
}

view,
text,
input,
button,
textarea {
  box-sizing: border-box;
}

/* 通用容器 */
.ywt-page {
  min-height: 100vh;
  padding: 24rpx 28rpx calc(48rpx + env(safe-area-inset-bottom));
  background:
    radial-gradient(circle at 6% 0%, rgba(12, 113, 105, 0.1), transparent 34%),
    radial-gradient(circle at 96% 10%, rgba(199, 106, 16, 0.09), transparent 30%),
    linear-gradient(180deg, #faf7f0 0%, #f4efe1 52%, #efe9dc 100%);
}

.ywt-card {
  background: var(--card);
  border: 1rpx solid var(--line);
  border-radius: 24rpx;
  box-shadow: 0 12rpx 32rpx rgba(58, 51, 39, 0.06);
}

.ywt-kicker {
  font-size: 20rpx;
  letter-spacing: 4rpx;
  color: var(--amber);
  font-weight: 700;
  text-transform: uppercase;
}

.ywt-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8rpx;
  border: none;
  border-radius: 999rpx;
  padding: 0 32rpx;
  height: 76rpx;
  font-size: 28rpx;
  font-weight: 600;
  background: var(--ink);
  color: #fffdf7;
}

.ywt-btn::after {
  border: none;
}

.ywt-btn--ghost {
  background: transparent;
  color: var(--ink);
  border: 1rpx solid var(--line);
}

.ywt-btn--amber {
  background: var(--amber);
  color: #fffdf7;
}

.ywt-btn--small {
  height: 60rpx;
  padding: 0 24rpx;
  font-size: 24rpx;
}

.ywt-muted {
  color: var(--muted);
}

.ywt-mono {
  font-family: 'Cascadia Code', 'Consolas', 'SFMono-Regular', Menlo, monospace;
}
</style>
