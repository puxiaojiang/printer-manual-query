<template>
  <div class="page">
    <PageHeader
      title="搜索日志"
      subtitle="新链路全量埋点：来源、成功与否、耗时、缓存、限流、APP 与离线库版本；支持按条件导出 CSV。"
    >
      <el-button size="small" :icon="Refresh" :loading="loading" @click="loadList">刷新</el-button>
      <el-button size="small" type="primary" :icon="Download" :loading="exporting" @click="exportCsv">
        导出 CSV
      </el-button>
    </PageHeader>

    <div class="card filter-card">
      <div class="toolbar">
        <el-select v-model="filters.source" size="small" style="width: 132px">
          <el-option label="全部来源" value="all" />
          <el-option label="本地命中 local" value="local" />
          <el-option label="缓存命中 cache" value="cache" />
          <el-option label="数据库命中 database" value="database" />
          <el-option label="AI 兜底 ai_fallback" value="ai_fallback" />
          <el-option label="AI 失败 ai_failed" value="ai_failed" />
          <el-option label="无结果 none" value="none" />
        </el-select>
        <el-select v-model="filters.success" size="small" style="width: 120px">
          <el-option label="全部结果" value="all" />
          <el-option label="成功" value="true" />
          <el-option label="失败" value="false" />
        </el-select>
        <el-input
          v-model="filters.q"
          size="small"
          clearable
          class="wide"
          placeholder="查询词 / 品牌 / 机型 / 代码 / 设备ID / 用户"
          @keyup.enter="applyFilters"
        />
        <el-date-picker
          v-model="filters.dateRange"
          type="daterange"
          size="small"
          value-format="YYYY-MM-DD"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          style="width: 240px"
          @change="applyFilters"
        />
        <el-button size="small" type="primary" :icon="Search" @click="applyFilters">查询</el-button>
        <el-button size="small" @click="resetFilters">重置</el-button>
        <span class="spacer"></span>
        <span class="muted small">共 {{ formatNumber(total) }} 条日志</span>
      </div>
    </div>

    <div class="card table-card">
      <el-table v-loading="loading" :data="rows" size="small" row-key="id" max-height="620">
        <el-table-column type="expand">
          <template #default="{ row }">
            <div class="expand-grid">
              <div class="kv"><div class="k">request_id</div><div class="v mono">{{ row.request_id || '—' }}</div></div>
              <div class="kv"><div class="k">归一化查询</div><div class="v">{{ row.normalized_query || row.query || '—' }}</div></div>
              <div class="kv"><div class="k">品牌 / 机型 / 代码</div><div class="v">{{ [row.brand, row.model, row.code].filter(Boolean).join(' / ') || '—' }}</div></div>
              <div class="kv"><div class="k">来源明细</div><div class="v">{{ row.source_detail || '—' }}</div></div>
              <div class="kv"><div class="k">AI 调用</div><div class="v">{{ row.ai_attempted ? (row.ai_ok ? '已调用 / 成功' : '已调用 / 失败') : '未调用' }}<span v-if="row.ai_error" class="text-bad">（{{ row.ai_error }}）</span></div></div>
              <div class="kv"><div class="k">限流原因</div><div class="v">{{ row.throttle_reason || '—' }}</div></div>
              <div class="kv"><div class="k">客户端 IP</div><div class="v">{{ row.client_ip || '—' }}</div></div>
              <div class="kv"><div class="k">设备 / 用户</div><div class="v">{{ row.device_id || '—' }} / {{ row.username || '匿名' }}</div></div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="时间" width="138">
          <template #default="{ row }">{{ formatDateTime(row.created_at, true) }}</template>
        </el-table-column>
        <el-table-column label="查询词" min-width="180">
          <template #default="{ row }">
            <span class="query-text" :title="row.query">{{ truncate(row.query, 30) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="来源" width="138">
          <template #default="{ row }">
            <div class="source-cell">
              <SourceTag :source="row.source" />
              <span class="source-detail">{{ row.source_detail || '—' }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="结果" width="72" align="center">
          <template #default="{ row }">
            <span class="badge" :class="row.success ? 'green' : 'red'">
              <span class="dot"></span>{{ row.success ? '成功' : '失败' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="耗时" width="84" align="right">
          <template #default="{ row }">
            <span :class="row.elapsed_ms > slowThreshold ? 'text-warn strong' : ''">
              {{ formatNumber(row.elapsed_ms) }} ms
            </span>
          </template>
        </el-table-column>
        <el-table-column label="缓存" width="52" align="center">
          <template #default="{ row }">
            <el-icon v-if="row.cached" class="text-ok"><CircleCheckFilled /></el-icon>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="限流" width="54" align="center">
          <template #default="{ row }">
            <span v-if="row.throttled" class="badge red">限流</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="APP / 离线库" width="126">
          <template #default="{ row }">
            <div class="version-cell">
              <span>{{ row.app_version || '—' }}</span>
              <span class="muted small">{{ row.offline_version || '未上报' }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="platform" label="平台" width="68" />
        <el-table-column label="用户" width="78">
          <template #default="{ row }">{{ row.username || '匿名' }}</template>
        </el-table-column>
        <template #empty>
          <el-empty description="当前筛选条件下暂无搜索日志" :image-size="76" />
        </template>
      </el-table>

      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[20, 50, 100, 200]"
        background
        layout="total, sizes, prev, pager, next, jumper"
        @size-change="onPageSizeChange"
        @current-change="loadList"
      />
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Download, Refresh, Search } from '@element-plus/icons-vue'
import PageHeader from '@/components/PageHeader.vue'
import SourceTag from '@/components/SourceTag.vue'
import { logsApi } from '@/api/logs'
import { settingsApi } from '@/api/settings'
import { normalizePaged, normalizeSearchLog, normalizeSettings } from '@/utils/normalize'
import {
  dateRangeToParams,
  downloadBlob,
  formatDateTime,
  formatNumber,
  truncate,
} from '@/utils/format'
import { normalizeExportName } from '@/utils/normalize'

const filters = reactive({ source: 'all', success: 'all', q: '', dateRange: [] })
const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(50)
const loading = ref(false)
const exporting = ref(false)
const slowThreshold = ref(1200)

function buildParams(includePage = true) {
  const range = dateRangeToParams(filters.dateRange)
  const params = {
    source: filters.source === 'all' ? '' : filters.source,
    success: filters.success === 'all' ? '' : filters.success,
    q: filters.q.trim(),
    date_from: range.date_from,
    date_to: range.date_to,
  }
  if (includePage) {
    params.page = page.value
    params.page_size = pageSize.value
  }
  return params
}

async function loadList() {
  loading.value = true
  try {
    const data = await logsApi.list(buildParams())
    const paged = normalizePaged(data, normalizeSearchLog)
    rows.value = paged.items
    total.value = paged.total
  } catch (err) {
    rows.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

async function loadThreshold() {
  try {
    const data = await settingsApi.get({ silent: true })
    slowThreshold.value = normalizeSettings(data).slow_query_threshold_ms
  } catch (err) {
    /* 使用默认阈值 */
  }
}

function applyFilters() {
  page.value = 1
  loadList()
}

function resetFilters() {
  filters.source = 'all'
  filters.success = 'all'
  filters.q = ''
  filters.dateRange = []
  page.value = 1
  loadList()
}

function onPageSizeChange() {
  page.value = 1
  loadList()
}

async function exportCsv() {
  if (exporting.value) return
  exporting.value = true
  try {
    const blob = await logsApi.exportCsv(buildParams(false))
    downloadBlob(blob, normalizeExportName('搜索日志'))
    ElMessage.success('CSV 已开始下载（UTF-8 BOM，可用 Excel 打开）')
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    exporting.value = false
  }
}

onMounted(() => {
  loadList()
  loadThreshold()
})
</script>

<style scoped>
.filter-card {
  margin-bottom: 14px;
  padding: 12px 14px;
}

.table-card {
  padding: 12px 14px 10px;
}

.query-text {
  font-weight: 600;
  color: var(--ink);
}

.source-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.source-detail {
  font-size: 10px;
  color: var(--muted);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.version-cell {
  display: flex;
  flex-direction: column;
  gap: 1px;
  line-height: 1.35;
}

.small {
  font-size: 11px;
}

.tiny {
  font-size: 10.5px;
}

.expand-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px 18px;
  padding: 10px 22px 14px;
  background: #fbf8ef;
}

.expand-grid .k {
  font-size: 10.5px;
  color: var(--muted);
  margin-bottom: 3px;
}

.expand-grid .v {
  font-size: 12px;
  color: var(--ink);
  word-break: break-all;
}

@media (max-width: 1180px) {
  .expand-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
