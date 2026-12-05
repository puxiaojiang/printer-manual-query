<template>
  <div class="page dashboard">
    <PageHeader
      title="观测面板"
      subtitle="新链路请求来源、热门搜索、异常与响应耗时、客户端版本分布（旧 Web / 旧 APK 不经过新后端，单独口径）"
    >
      <el-radio-group v-model="rangeType" size="small" @change="onRangeChange">
        <el-radio-button value="today">今日</el-radio-button>
        <el-radio-button value="week">本周</el-radio-button>
        <el-radio-button value="custom">自选</el-radio-button>
      </el-radio-group>
      <el-date-picker
        v-if="rangeType === 'custom'"
        v-model="customRange"
        type="daterange"
        size="small"
        range-separator="至"
        start-placeholder="开始日期"
        end-placeholder="结束日期"
        value-format="YYYY-MM-DD"
        style="width: 240px"
        @change="load"
      />
      <el-button size="small" :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
      <el-button
        size="small"
        type="primary"
        :icon="Download"
        :loading="exporting"
        @click="exportLogs"
      >
        导出日志
      </el-button>
    </PageHeader>

    <div v-if="loading && !overview" class="card skeleton-card" v-loading="true"></div>

    <EmptyState
      v-else-if="error && !overview"
      title="后端未启动或观测接口不可用"
      :description="`无法从 ${apiBaseUrl}/monitor/overview 获取数据：${error}。可先启动 FastAPI 后端（默认 127.0.0.1:8000），或在 VITE_USE_MOCK=true 下浏览演示数据。`"
      icon="DataLine"
    >
      <el-button type="primary" :icon="Refresh" @click="load">重新加载</el-button>
      <el-button @click="$router.push('/settings')">查看系统设置</el-button>
    </EmptyState>

    <div v-else-if="overview" v-loading="loading" class="page-stack">
      <!-- 告警条 -->
      <div class="card alerts-card">
        <div class="card-head">
          <h3>实时告警</h3>
          <span class="hint">
            窗口 {{ settingsWindow }} · 数据更新于
            {{ overview.generatedAt ? formatDateTime(overview.generatedAt) : lastUpdatedText }}
          </span>
        </div>
        <AlertBar :alerts="overview.alerts" />
      </div>

      <!-- KPI -->
      <div class="grid-kpi">
        <StatCard
          label="总请求量"
          :value="overview.kpis.total_requests"
          unit="次"
          hint="所选区间"
          :delta="deltaText(overview.kpis.total_delta)"
          accent="ink"
          sub="新链路埋点统计"
        />
        <StatCard
          label="今日搜索"
          :value="overview.kpis.today_searches"
          unit="次"
          hint="自然日"
          :delta="deltaText(overview.kpis.today_delta)"
          accent="yellow"
          sub="含本地命中上报"
        />
        <StatCard
          label="缓存命中率"
          :value="formatPercent(overview.kpis.cache_hit_rate)"
          hint="Redis"
          :delta="deltaText(overview.kpis.cache_hit_rate_delta)"
          accent="ok"
          :sub="`来源=缓存 ${formatNumber(sourceCount('cache'))} 次`"
        />
        <StatCard
          label="AI 兜底数"
          :value="overview.kpis.ai_fallback_count"
          unit="次"
          hint="待审核"
          :delta="deltaText(overview.kpis.ai_delta)"
          accent="warn"
          :sub="`AI 失败 ${formatNumber(overview.anomalies.ai_failed)} 次`"
        />
      </div>

      <!-- 热门搜索 + 来源/异常 -->
      <div class="grid-main-side">
        <div class="card top-card">
          <div class="card-head">
            <h3>热门搜索 TOP20</h3>
            <span class="hint">按查询词归一化聚合 · 单位：次</span>
          </div>
          <SvgBarChart :items="topQueryItems" :max-items="20" :label-width="196" colorful />
        </div>

        <div class="right-stack">
          <div class="card">
            <div class="card-head">
              <h3>来源分布</h3>
              <span class="hint">六类来源口径</span>
            </div>
            <CssPieChart
              :data="sourcePieData"
              :size="146"
              :thickness="19"
              center-label="请求总数"
              compact
            />
          </div>

          <div class="card">
            <div class="card-head">
              <h3>异常统计</h3>
              <span class="hint">所选区间累计</span>
            </div>
            <div class="anomaly-grid">
              <div v-for="item in anomalyItems" :key="item.label" class="anomaly-item">
                <span class="anomaly-bar" :style="{ background: item.color }"></span>
                <div class="anomaly-body">
                  <div class="anomaly-value">{{ formatNumber(item.value) }}</div>
                  <div class="anomaly-label">{{ item.label }}</div>
                </div>
                <span class="anomaly-hint">{{ item.hint }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 响应耗时 + 客户端 -->
      <div class="grid-main-side">
        <div class="card">
          <div class="card-head">
            <h3>响应耗时</h3>
            <span class="hint">
              慢查询阈值 {{ formatNumber(overview.latency.slow_threshold_ms) }} ms（可在系统设置修改）
            </span>
          </div>

          <div class="latency-kpis">
            <div class="latency-item">
              <div class="latency-label">平均</div>
              <div class="latency-value">{{ formatNumber(overview.latency.avg_ms) }}<small>ms</small></div>
            </div>
            <div class="latency-item">
              <div class="latency-label">P50</div>
              <div class="latency-value">{{ formatNumber(overview.latency.p50_ms) }}<small>ms</small></div>
            </div>
            <div class="latency-item">
              <div class="latency-label">P95</div>
              <div class="latency-value warn">{{ formatNumber(overview.latency.p95_ms) }}<small>ms</small></div>
            </div>
            <div class="latency-item">
              <div class="latency-label">超阈值次数</div>
              <div class="latency-value">{{ formatNumber(overview.latency.slow_count) }}<small>次</small></div>
            </div>
          </div>

          <div class="divider"></div>
          <div class="mini-list-title">
            <span>慢查询列表（Top {{ Math.min(overview.latency.slow_queries.length, 8) }}）</span>
            <el-button link type="primary" size="small" @click="$router.push('/logs')">查看搜索日志</el-button>
          </div>

          <div v-if="overview.latency.slow_queries.length" class="mini-table">
            <div v-for="item in slowPreview" :key="item.id" class="mini-row">
              <span class="mini-query" :title="item.query">{{ shortQuery(item.query, 26) }}</span>
              <SourceTag :source="item.source" />
              <span class="mini-duration">{{ formatNumber(item.elapsed_ms) }} ms</span>
            </div>
          </div>
          <div v-else class="mini-empty">
            暂无慢查询记录：所选区间内没有超过 {{ formatNumber(overview.latency.slow_threshold_ms) }} ms 的请求。
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <h3>客户端</h3>
            <span class="hint">在线判定窗口 10 分钟</span>
          </div>

          <div class="client-online">
            <div>
              <div class="online-value">{{ formatNumber(overview.clients.online) }}<small>台</small></div>
              <div class="online-label">当前在线客户端</div>
            </div>
            <div class="online-side">
              <div class="online-side-value">{{ formatNumber(overview.clients.total) }}</div>
              <div class="online-side-label">上报设备总数</div>
            </div>
          </div>

          <div class="divider"></div>
          <div class="mini-list-title"><span>APP 版本分布</span><span class="muted">设备数</span></div>
          <div class="version-lines">
            <div v-for="item in appVersionRows" :key="item.version" class="version-line">
              <span class="version-name">{{ item.version }}</span>
              <span class="version-track"><i :style="{ width: item.width }"></i></span>
              <span class="version-count">{{ formatNumber(item.count) }}</span>
            </div>
            <div v-if="!appVersionRows.length" class="mini-empty">暂无 APP 版本上报</div>
          </div>

          <div class="mini-list-title stacked-title">
            <span>离线库版本分布</span>
            <el-button link type="primary" size="small" @click="$router.push('/offline')">
              版本管理
            </el-button>
          </div>
          <StackedBar :items="offlineVersionItems" empty-text="暂无离线库版本上报" />
        </div>
      </div>

      <!-- 请求趋势 -->
      <div class="card">
        <div class="card-head">
          <h3>请求趋势（近 7 天）</h3>
          <span class="hint">按天聚合 · 折线为请求量，深色线为 AI 兜底量</span>
        </div>
        <SvgLineChart
          :labels="trendLabels"
          :series="trendSeries"
          :height="228"
          empty-text="暂无趋势数据（后端未返回 trend 字段）"
        />
      </div>

      <!-- 口径说明 -->
      <div class="card footnote-card">
        <div class="card-head"><h3>数据口径</h3><span class="hint">与 docs/01 §7、docs/02 §6 对齐</span></div>
        <div class="footnote-grid">
          <div>
            <b>来源标识</b>
            <p>
              local=APP 本地命中；cache=Redis 命中；database=PG 故障库或旧引擎命中；ai_fallback=AI 兜底成功（待审核）；
              ai_failed=AI 超时/报错/熔断；none=无任何数据来源。
            </p>
          </div>
          <div>
            <b>旧客户端口径</b>
            <p>
              旧 Web / 旧 APK 不经过新后端，其请求量由旧 <code>accounts.activity</code> 与旧看板统计，本面板不混算；
              旧后台入口见「旧后台兼容」。
            </p>
          </div>
          <div>
            <b>阈值与清理</b>
            <p>
              慢查询阈值、日志保留天数与告警阈值均可在「系统设置」运行时修改；环境变量可在部署时锁定默认值。
            </p>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Download, Refresh } from '@element-plus/icons-vue'
import PageHeader from '@/components/PageHeader.vue'
import StatCard from '@/components/StatCard.vue'
import CssPieChart from '@/components/CssPieChart.vue'
import SvgBarChart from '@/components/SvgBarChart.vue'
import SvgLineChart from '@/components/SvgLineChart.vue'
import StackedBar from '@/components/StackedBar.vue'
import AlertBar from '@/components/AlertBar.vue'
import EmptyState from '@/components/EmptyState.vue'
import SourceTag from '@/components/SourceTag.vue'
import { monitorApi } from '@/api/monitor'
import { apiBase } from '@/api/client'
import { normalizeOverview, normalizeExportName, shortQuery } from '@/utils/normalize'
import {
  dateRangeToParams,
  downloadBlob,
  formatDateTime,
  formatNumber,
  formatPercent,
} from '@/utils/format'

const apiBaseUrl = apiBase()

const rangeType = ref('today')
const customRange = ref([])
const loading = ref(false)
const exporting = ref(false)
const error = ref('')
const overview = ref(null)
const lastUpdated = ref(null)
const settingsWindow = '告警窗口 30 分钟'

const lastUpdatedText = computed(() =>
  lastUpdated.value ? formatDateTime(lastUpdated.value) : '—',
)

const params = computed(() => {
  if (rangeType.value === 'custom') {
    const range = dateRangeToParams(customRange.value)
    if (range.date_from && range.date_to) {
      return { range: 'custom', from: range.date_from, to: range.date_to }
    }
  }
  return { range: rangeType.value === 'custom' ? 'week' : rangeType.value }
})

const sourcePieData = computed(() => {
  if (!overview.value) return []
  return overview.value.sources.map((item) => ({
    label: item.label,
    value: item.count,
    color: item.color,
  }))
})

function sourceCount(source) {
  if (!overview.value) return 0
  const found = overview.value.sources.find((item) => item.source === source)
  return found ? found.count : 0
}

const topQueryItems = computed(() => {
  if (!overview.value) return []
  return overview.value.topQueries.map((item) => ({ label: item.query, value: item.count }))
})

const anomalyItems = computed(() => {
  if (!overview.value) return []
  const anomalies = overview.value.anomalies
  return [
    { label: 'AI 失败', value: anomalies.ai_failed, color: '#c62828', hint: '超时 / 报错 / 熔断' },
    { label: '接口报错', value: anomalies.api_errors, color: '#b26a00', hint: 'success=false' },
    { label: '请求超时', value: anomalies.timeouts, color: '#6e6248', hint: '≥10s 或 AI timeout' },
    { label: '触发限流', value: anomalies.throttled, color: '#c9a227', hint: '设备 / IP / AI 额度' },
  ]
})

const slowPreview = computed(() => {
  if (!overview.value) return []
  return overview.value.latency.slow_queries.slice(0, 8)
})

const appVersionRows = computed(() => {
  if (!overview.value) return []
  const list = overview.value.clients.app_versions.slice(0, 5)
  const max = Math.max(1, ...list.map((item) => item.count))
  return list.map((item) => ({
    ...item,
    width: `${Math.max(4, Math.round((item.count / max) * 100))}%`,
  }))
})

const offlineVersionItems = computed(() => {
  if (!overview.value) return []
  return overview.value.clients.offline_versions.slice(0, 6).map((item, index) => ({
    label: item.version || '未上报',
    value: item.count,
    color: ['#17140e', '#c9a227', '#f0c400', '#2f7d32', '#b26a00', '#6e6248'][index % 6],
  }))
})

const trendLabels = computed(() => (overview.value ? overview.value.trend.map((item) => item.date) : []))
const trendSeries = computed(() => {
  if (!overview.value || !overview.value.trend.length) return []
  return [
    {
      name: '请求量',
      values: overview.value.trend.map((item) => item.requests),
      color: '#c9a227',
    },
    {
      name: 'AI 兜底',
      values: overview.value.trend.map((item) => item.ai_fallback),
      color: '#17140e',
    },
  ]
})

function deltaText(value) {
  if (value === null || value === undefined || value === '') return ''
  const num = Number(value)
  if (!Number.isFinite(num)) return ''
  return `${num > 0 ? '+' : ''}${(num * 100).toFixed(1)}%`
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const data = await monitorApi.overview(params.value)
    overview.value = normalizeOverview(data)
    lastUpdated.value = new Date()
  } catch (err) {
    error.value = (err && err.message) || '请求失败'
  } finally {
    loading.value = false
  }
}

async function exportLogs() {
  if (exporting.value) return
  exporting.value = true
  try {
    const blob = await monitorApi.exportCsv(params.value)
    downloadBlob(blob, normalizeExportName('运维日志'))
    ElMessage.success('CSV 已开始下载（UTF-8 BOM）')
  } catch (err) {
    /* 错误提示已由 API client 统一弹出 */
  } finally {
    exporting.value = false
  }
}

function onRangeChange(value) {
  if (value === 'custom') {
    const end = new Date()
    const start = new Date()
    start.setDate(start.getDate() - 6)
    const pad = (num) => String(num).padStart(2, '0')
    const fmt = (date) =>
      `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
    if (!customRange.value || customRange.value.length !== 2) {
      customRange.value = [fmt(start), fmt(end)]
      return // watch(customRange) 会触发加载
    }
  }
  load()
}

watch(customRange, () => {
  if (rangeType.value === 'custom' && customRange.value && customRange.value.length === 2) {
    load()
  }
})

onMounted(load)
</script>

<style scoped>
.skeleton-card {
  height: 260px;
}

.alerts-card {
  padding-bottom: 12px;
}

.right-stack {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}

.top-card {
  min-height: 100%;
}

.anomaly-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.anomaly-item {
  display: flex;
  align-items: center;
  gap: 9px;
  background: var(--cream);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px 11px;
  min-width: 0;
}

.anomaly-bar {
  width: 4px;
  align-self: stretch;
  border-radius: 2px;
  flex: 0 0 auto;
}

.anomaly-body {
  min-width: 0;
}

.anomaly-value {
  font-size: 18px;
  font-weight: 800;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
}

.anomaly-label {
  font-size: 11px;
  color: var(--muted);
  margin-top: 2px;
}

.anomaly-hint {
  margin-left: auto;
  font-size: 9.5px;
  color: var(--muted);
  text-align: right;
  line-height: 1.35;
  max-width: 76px;
}

.latency-kpis {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.latency-item {
  background: var(--cream);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px 12px;
}

.latency-label {
  font-size: 11px;
  color: var(--muted);
}

.latency-value {
  margin-top: 4px;
  font-size: 21px;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  line-height: 1.15;
}

.latency-value small {
  font-size: 10.5px;
  color: var(--muted);
  font-weight: 600;
  margin-left: 2px;
}

.latency-value.warn {
  color: var(--warn);
}

.mini-list-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11.5px;
  color: var(--muted);
  font-weight: 700;
  margin-bottom: 8px;
}

.mini-table {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.mini-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 5px 4px;
  border-bottom: 1px dashed #efe7d3;
  font-size: 12px;
}

.mini-row:last-child {
  border-bottom: none;
}

.mini-query {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ink);
}

.mini-duration {
  flex: 0 0 auto;
  font-weight: 700;
  color: var(--warn);
  font-variant-numeric: tabular-nums;
  font-size: 11.5px;
}

.mini-empty {
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.6;
  padding: 8px 0;
}

.client-online {
  display: flex;
  align-items: flex-end;
  gap: 18px;
}

.online-value {
  font-size: 34px;
  font-weight: 800;
  line-height: 1;
  letter-spacing: -1px;
  font-variant-numeric: tabular-nums;
}

.online-value small {
  font-size: 12px;
  color: var(--muted);
  margin-left: 3px;
  letter-spacing: 0;
  font-weight: 600;
}

.online-label {
  font-size: 11px;
  color: var(--muted);
  margin-top: 5px;
}

.online-side {
  margin-left: auto;
  text-align: right;
}

.online-side-value {
  font-size: 18px;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
}

.online-side-label {
  font-size: 10.5px;
  color: var(--muted);
  margin-top: 2px;
}

.version-lines {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.version-line {
  display: flex;
  align-items: center;
  gap: 9px;
  font-size: 11.5px;
}

.version-name {
  flex: 0 0 74px;
  color: var(--ink);
  font-weight: 600;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
}

.version-track {
  flex: 1 1 auto;
  height: 7px;
  border-radius: 4px;
  background: var(--cream-2);
  overflow: hidden;
}

.version-track > i {
  display: block;
  height: 100%;
  background: var(--yellow);
  border-radius: 4px;
}

.version-count {
  flex: 0 0 40px;
  text-align: right;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.stacked-title {
  margin-top: 16px;
}

.footnote-card {
  background: #fbf8ef;
}

.footnote-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 18px;
}

.footnote-grid b {
  font-size: 11.5px;
  color: var(--ink);
}

.footnote-grid p {
  margin: 5px 0 0;
  font-size: 11px;
  line-height: 1.7;
  color: var(--muted);
}

.footnote-grid code {
  background: var(--cream-2);
  border-radius: 3px;
  padding: 0 4px;
  font-size: 10.5px;
}

@media (max-width: 1180px) {
  .footnote-grid {
    grid-template-columns: 1fr;
  }

  .latency-kpis {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
