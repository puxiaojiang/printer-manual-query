<template>
  <div class="page">
    <PageHeader
      title="缓存管理"
      subtitle="Redis 缓存命中统计、按查询词/品牌/机型失效与全量刷新；键名脱敏展示，避免泄露原始查询。"
    >
      <el-button size="small" :icon="Refresh" :loading="loading" @click="refreshAll">刷新</el-button>
    </PageHeader>

    <div class="grid-kpi stats-row">
      <StatCard label="缓存命中率" :value="formatPercent(stats.hit_rate)" accent="ok" hint="累计" :sub="`命中 ${formatNumber(stats.hits)} 次`" />
      <StatCard label="缓存键数量" :value="stats.keys" unit="个" accent="ink" :sub="`未命中 ${formatNumber(stats.misses)} 次`" />
      <StatCard label="内存占用" :value="formatBytes(stats.memory_used)" accent="yellow" sub="估算值（字符串序列化长度）" />
      <StatCard label="稳定库 TTL" :value="formatTtl(stats.ttl_policy.stable)" accent="warn" sub="旧库 / 正式库结果" />
      <StatCard label="AI 结果 TTL" :value="formatTtl(stats.ttl_policy.ai)" accent="bad" sub="待审核短缓存" />
    </div>

    <div class="grid-main-side">
      <div class="card">
        <div class="card-head">
          <h3>缓存刷新</h3>
          <span class="hint">失效后下次请求将重新查库 / 调用 AI</span>
        </div>

        <div class="refresh-form">
          <div class="form-row">
            <label>查询词</label>
            <el-input
              v-model="refreshForm.query"
              size="small"
              clearable
              placeholder="例如：惠普 M706 报 59（按规范化查询命中）"
              @keyup.enter="refreshByCondition"
            />
          </div>
          <div class="form-row two">
            <div>
              <label>品牌</label>
              <el-input v-model="refreshForm.brand" size="small" clearable placeholder="如：惠普" />
            </div>
            <div>
              <label>机型</label>
              <el-input v-model="refreshForm.model" size="small" clearable placeholder="如：M706" />
            </div>
          </div>
          <div class="refresh-actions">
            <el-button size="small" type="primary" :loading="refreshing" @click="refreshByCondition">
              失效匹配缓存
            </el-button>
            <el-button size="small" type="danger" plain :loading="refreshing" @click="refreshAllKeys">
              全量刷新
            </el-button>
            <el-button size="small" @click="resetRefreshForm">重置</el-button>
          </div>
          <p class="form-hint">
            「全量刷新」会清空当前环境所有 `mh:v2:*` 键（多环境以 CACHE_KEY_PREFIX 隔离），生产操作请避开高峰。
            失效操作会写入审计事件。
          </p>
        </div>

        <div v-if="lastResult" class="refresh-result">
          <el-alert
            :title="lastResult.message || `已失效 ${lastResult.invalidated} 个缓存键`"
            type="success"
            :closable="false"
            show-icon
          />
          <div v-if="lastResult.keys.length" class="invalidated-keys">
            <div class="invalidated-head">失效键（脱敏，最多 10 个）</div>
            <div v-for="key in lastResult.keys.slice(0, 10)" :key="key" class="invalidated-key mono">
              {{ key }}
            </div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <h3>TTL 策略</h3>
          <span class="hint">来自后端运行时配置</span>
        </div>
        <div class="ttl-list">
          <div class="ttl-item">
            <span class="ttl-label">稳定库 / 旧库结果</span>
            <span class="ttl-value">{{ formatTtl(stats.ttl_policy.stable) }}</span>
            <span class="ttl-env mono">CACHE_TTL_STABLE</span>
          </div>
          <div class="ttl-item">
            <span class="ttl-label">AI 兜底结果（pending 短缓存）</span>
            <span class="ttl-value">{{ formatTtl(stats.ttl_policy.ai) }}</span>
            <span class="ttl-env mono">CACHE_TTL_AI</span>
          </div>
          <div class="ttl-item">
            <span class="ttl-label">负结果缓存</span>
            <span class="ttl-value">{{ formatTtl(stats.ttl_policy.negative) }}</span>
            <span class="ttl-env mono">CACHE_TTL_NEGATIVE</span>
          </div>
        </div>
        <div class="divider"></div>
        <p class="muted small ttl-note">
          审核通过 / 故障卡编辑 / 离线发布后，后端会自动失效关联缓存，无需手工全量刷新；
          手工刷新用于运营排障或缓存污染修复。
        </p>
      </div>
    </div>

    <div class="card table-card">
      <div class="card-head">
        <h3>缓存键列表</h3>
        <span class="hint">脱敏展示 · 最多 200 条</span>
      </div>
      <div class="toolbar keys-toolbar">
        <el-input
          v-model="keyPattern"
          size="small"
          clearable
          class="wide"
          placeholder="匹配模式，如：mh:v2:search:* 或 品牌/机型关键词"
          @keyup.enter="loadKeys"
        />
        <el-button size="small" type="primary" :icon="Search" :loading="keysLoading" @click="loadKeys">
          查询
        </el-button>
        <el-button size="small" @click="resetKeyPattern">重置</el-button>
        <span class="spacer"></span>
        <span class="muted small">返回 {{ keys.length }} 个键</span>
      </div>

      <el-table v-loading="keysLoading" :data="keys" size="small" row-key="key" max-height="420">
        <el-table-column label="键（脱敏）" min-width="320">
          <template #default="{ row }">
            <span class="mono tiny key-text">{{ row.key }}</span>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="100">
          <template #default="{ row }">
            <span class="badge gray">{{ row.type || 'cache' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="TTL" width="120">
          <template #default="{ row }">{{ formatTtl(row.ttl_seconds) }}</template>
        </el-table-column>
        <el-table-column label="大小" width="100" align="right">
          <template #default="{ row }">{{ row.size_bytes ? formatBytes(row.size_bytes) : '—' }}</template>
        </el-table-column>
        <el-table-column label="创建时间" width="156">
          <template #default="{ row }">{{ row.created_at ? formatDateTime(row.created_at) : '—' }}</template>
        </el-table-column>
        <template #empty>
          <el-empty description="当前匹配条件下暂无缓存键" :image-size="76" />
        </template>
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh, Search } from '@element-plus/icons-vue'
import PageHeader from '@/components/PageHeader.vue'
import StatCard from '@/components/StatCard.vue'
import { cacheApi } from '@/api/cache'
import { normalizeCacheKey, normalizeCacheStats } from '@/utils/normalize'
import { formatBytes, formatDateTime, formatNumber, formatPercent } from '@/utils/format'

const stats = ref({
  hits: 0,
  misses: 0,
  hit_rate: 0,
  keys: 0,
  memory_used: 0,
  ttl_policy: { stable: 604800, ai: 1800, negative: 300 },
})
const loading = ref(false)
const keys = ref([])
const keysLoading = ref(false)
const keyPattern = ref('')
const refreshForm = reactive({ query: '', brand: '', model: '' })
const refreshing = ref(false)
const lastResult = ref(null)

function formatTtl(seconds) {
  const num = Number(seconds)
  if (!Number.isFinite(num) || num <= 0) return '—'
  if (num >= 86400) {
    const days = num / 86400
    return `${Number.isInteger(days) ? days : days.toFixed(1)} 天`
  }
  if (num >= 3600) {
    const hours = num / 3600
    return `${Number.isInteger(hours) ? hours : hours.toFixed(1)} 小时`
  }
  if (num >= 60) return `${Math.round(num / 60)} 分钟`
  return `${Math.round(num)} 秒`
}

async function loadStats() {
  loading.value = true
  try {
    const data = await cacheApi.stats({ silent: true })
    stats.value = normalizeCacheStats(data)
  } catch (err) {
    /* 统计失败不阻塞键列表 */
  } finally {
    loading.value = false
  }
}

async function loadKeys() {
  keysLoading.value = true
  try {
    const data = await cacheApi.keys({ pattern: keyPattern.value.trim() }, { silent: true })
    const items = data && (data.items || data.keys || data.data || [])
    keys.value = (Array.isArray(items) ? items : []).map(normalizeCacheKey).filter((item) => item.key)
  } catch (err) {
    keys.value = []
  } finally {
    keysLoading.value = false
  }
}

async function refreshAll() {
  await Promise.all([loadStats(), loadKeys()])
}

async function refreshByCondition() {
  if (refreshing.value) return
  const payload = {
    query: refreshForm.query.trim(),
    brand: refreshForm.brand.trim(),
    model: refreshForm.model.trim(),
  }
  if (!payload.query && !payload.brand && !payload.model) {
    ElMessage.warning('请填写查询词、品牌或机型后再刷新')
    return
  }
  await doRefresh(payload)
}

async function refreshAllKeys() {
  if (refreshing.value) return
  try {
    await ElMessageBox.confirm(
      '确认全量刷新缓存？将失效当前环境所有 mh:v2:* 键，可能造成短时间查询变慢（后续请求会回源重算）。',
      '全量刷新缓存',
      { confirmButtonText: '确认全量刷新', cancelButtonText: '取消', type: 'warning' },
    )
  } catch (err) {
    return
  }
  await doRefresh({ all: true })
}

async function doRefresh(payload) {
  refreshing.value = true
  try {
    const data = await cacheApi.refresh(payload)
    const invalidated = Number((data && (data.invalidated ?? data.invalidated_count)) || 0)
    const keyList = Array.isArray(data && data.keys) ? data.keys : []
    lastResult.value = {
      invalidated,
      keys: keyList,
      message: (data && data.message) || `已失效 ${invalidated} 个缓存键`,
    }
    ElMessage.success(`缓存刷新完成，失效 ${invalidated} 个键`)
    resetRefreshForm(true)
    await refreshAll()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    refreshing.value = false
  }
}

function resetRefreshForm(keepResult = false) {
  refreshForm.query = ''
  refreshForm.brand = ''
  refreshForm.model = ''
  if (!keepResult) lastResult.value = null
}

function resetKeyPattern() {
  keyPattern.value = ''
  loadKeys()
}

onMounted(refreshAll)
</script>

<style scoped>
.stats-row {
  margin-bottom: 14px;
}

.table-card {
  padding: 14px 14px 10px;
}

.refresh-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.form-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.form-row.two {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.form-row label {
  font-size: 11.5px;
  color: var(--muted);
  font-weight: 600;
}

.refresh-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 2px;
}

.form-hint {
  margin: 0;
  font-size: 10.5px;
  color: var(--muted);
  line-height: 1.6;
}

.refresh-result {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.invalidated-keys {
  background: var(--cream);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 9px 11px;
}

.invalidated-head {
  font-size: 10.5px;
  color: var(--muted);
  font-weight: 700;
  margin-bottom: 4px;
}

.invalidated-key {
  font-size: 10.5px;
  color: var(--ink);
  padding: 1px 0;
  word-break: break-all;
}

.ttl-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.ttl-item {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 4px 12px;
  align-items: baseline;
  padding-bottom: 9px;
  border-bottom: 1px dashed #efe7d3;
}

.ttl-item:last-child {
  border-bottom: none;
  padding-bottom: 0;
}

.ttl-label {
  font-size: 12px;
  color: var(--ink);
}

.ttl-value {
  font-size: 13px;
  font-weight: 800;
  color: var(--yellow-deep);
  font-variant-numeric: tabular-nums;
}

.ttl-env {
  grid-column: 1 / -1;
  font-size: 10px;
  color: var(--muted);
}

.ttl-note {
  margin: 0;
  line-height: 1.65;
}

.keys-toolbar {
  margin-bottom: 12px;
  padding-bottom: 12px;
  border-bottom: 1px dashed var(--line);
}

.key-text {
  color: var(--ink);
  word-break: break-all;
}

.small {
  font-size: 11px;
}
</style>
