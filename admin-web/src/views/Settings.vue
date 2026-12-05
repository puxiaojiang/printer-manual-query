<template>
  <div class="page">
    <PageHeader
      title="系统设置"
      subtitle="慢查询阈值、日志保留天数与告警阈值支持运行时修改（system_settings），保存后立即生效；环境变量可在部署时锁定默认值。"
    >
      <el-button size="small" :icon="RefreshLeft" :loading="loading" @click="loadSettings">重新加载</el-button>
      <el-button size="small" type="primary" :icon="Check" :loading="saving" @click="saveSettings">
        保存设置
      </el-button>
    </PageHeader>

    <div class="grid-main-side">
      <div class="card" v-loading="loading">
        <div class="card-head">
          <h3>监控与告警阈值</h3>
          <span class="hint" v-if="updatedAt">上次更新：{{ updatedBy || '—' }} · {{ formatDateTime(updatedAt) }}</span>
        </div>

        <el-form label-position="top" class="settings-form">
          <div class="form-section-title">查询与日志</div>
          <div class="form-grid-2">
            <el-form-item>
              <template #label>
                慢查询阈值 <span class="env-tag">SLOW_QUERY_THRESHOLD_MS</span>
              </template>
              <el-input-number
                v-model="form.slow_query_threshold_ms"
                :min="100"
                :max="60000"
                :step="100"
                :precision="0"
                controls-position="right"
                style="width: 100%"
              />
              <div class="field-hint">
                监控面板慢查询列表与告警按此阈值动态计算（默认 1200 ms，范围 100–60000）。
              </div>
            </el-form-item>

            <el-form-item>
              <template #label>
                日志保留天数 <span class="env-tag">LOG_RETENTION_DAYS</span>
              </template>
              <el-input-number
                v-model="form.log_retention_days"
                :min="1"
                :max="3650"
                :step="1"
                :precision="0"
                controls-position="right"
                style="width: 100%"
              />
              <div class="field-hint">
                定时任务按批删除超过保留期的 search_logs（默认 30 天）；已审核 AI 记录长期保留。
              </div>
            </el-form-item>
          </div>

          <div class="form-section-title">告警阈值（窗口 {{ form.alert_window_minutes }} 分钟，由 ALERT_WINDOW_MINUTES 控制）</div>
          <div class="form-grid-2">
            <el-form-item>
              <template #label>
                AI 失败率阈值 <span class="env-tag">ALERT_AI_FAILURE_RATE</span>
              </template>
              <el-input-number
                v-model="aiFailurePercent"
                :min="0"
                :max="100"
                :step="1"
                :precision="0"
                controls-position="right"
                style="width: 100%"
              />
              <div class="field-hint">窗口内 AI 失败数 / AI 调用总数超过该比例时告警（默认 20%）。</div>
            </el-form-item>

            <el-form-item>
              <template #label>
                慢请求突增倍数 <span class="env-tag">ALERT_SLOW_SURGE_FACTOR</span>
              </template>
              <el-input-number
                v-model="form.alert_slow_surge_factor"
                :min="1"
                :max="20"
                :step="0.1"
                :precision="1"
                controls-position="right"
                style="width: 100%"
              />
              <div class="field-hint">当前窗口慢请求数 ≥ 上一窗口 × 倍数时告警（默认 2.0）。</div>
            </el-form-item>

            <el-form-item>
              <template #label>
                AI 兜底突增倍数 <span class="env-tag">ALERT_AI_VOLUME_SURGE_FACTOR</span>
              </template>
              <el-input-number
                v-model="form.alert_ai_volume_surge_factor"
                :min="1"
                :max="20"
                :step="0.1"
                :precision="1"
                controls-position="right"
                style="width: 100%"
              />
              <div class="field-hint">AI 兜底量相对上一窗口的突增倍数阈值（默认 3.0）。</div>
            </el-form-item>
          </div>

          <div class="form-section-title">缓存 TTL（只读，由环境变量控制）</div>
          <div class="ttl-readonly">
            <div class="ttl-chip">
              <span>稳定库</span><b>{{ formatTtl(form.cache_ttl_stable) }}</b>
              <code>CACHE_TTL_STABLE</code>
            </div>
            <div class="ttl-chip">
              <span>AI 结果</span><b>{{ formatTtl(form.cache_ttl_ai) }}</b>
              <code>CACHE_TTL_AI</code>
            </div>
            <div class="ttl-chip">
              <span>负结果</span><b>{{ formatTtl(form.cache_ttl_negative) }}</b>
              <code>CACHE_TTL_NEGATIVE</code>
            </div>
          </div>

          <div class="save-row">
            <el-button :disabled="saving" @click="loadSettings">放弃修改</el-button>
            <el-button type="primary" :loading="saving" @click="saveSettings">保存设置</el-button>
            <span class="muted small">保存后立即生效（后端缓存 30 秒刷新）</span>
          </div>
        </el-form>
      </div>

      <div class="right-col">
        <div class="card">
          <div class="card-head">
            <h3>依赖健康状态</h3>
            <el-button link type="primary" size="small" :loading="healthLoading" @click="loadHealth">
              刷新
            </el-button>
          </div>
          <div v-if="health" class="health-list">
            <div v-for="item in health.list" :key="item.key" class="health-row">
              <span class="health-name">{{ item.label }}</span>
              <span class="health-detail" :title="item.detail">{{ item.detail || '—' }}</span>
              <StatusTag :status="item.status" />
            </div>
          </div>
          <div v-else class="muted small health-empty">健康检查不可用（后端未启动或 /health 未实现）</div>
          <div class="health-tip">
            后端 health 接口会返回 PG / Redis / 旧引擎 / AI 熔断态；旧引擎未配置时状态为
            not_configured，不影响审核与离线库等新功能。
          </div>
        </div>

        <div class="card env-card">
          <div class="card-head">
            <h3>环境变量覆盖说明</h3>
            <span class="hint">部署时优先</span>
          </div>
          <p class="env-note">
            配置优先级：<b>环境变量</b> → 后台系统设置（白名单键）→ 代码默认值（见
            <code>docs/08 §9</code>）。修改环境变量需重启后端；本页保存的设置写入
            <code>system_settings</code>，立即生效。
          </p>
          <el-table :data="envRows" size="small" class="env-table">
            <el-table-column prop="name" label="环境变量" width="164">
              <template #default="{ row }"><span class="mono tiny">{{ row.name }}</span></template>
            </el-table-column>
            <el-table-column prop="def" label="默认" width="62">
              <template #default="{ row }"><span class="mono tiny">{{ row.def }}</span></template>
            </el-table-column>
            <el-table-column prop="desc" label="说明" min-width="96" show-overflow-tooltip />
            <el-table-column label="运行时" width="52" align="center">
              <template #default="{ row }">
                <el-icon v-if="row.editable" class="text-ok"><CircleCheckFilled /></el-icon>
                <span v-else class="muted tiny">—</span>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </div>
    </div>

    <div class="card warning-card">
      <div class="card-head"><h3>变更影响提示</h3></div>
      <ul class="impact-list">
        <li>调低慢查询阈值会显著增加慢查询列表和告警条数，建议结合 P95 与旧引擎耗时逐步调整。</li>
        <li>缩短日志保留天数会提前清理 search_logs；清理任务每 6 小时执行一次并写入 audit_events。</li>
        <li>AI 失败率阈值过低可能导致告警频繁，建议先观察一周基线再调整。</li>
        <li>缓存 TTL 变更需重启后端（环境变量），运行时修改不会影响已写入键的剩余 TTL。</li>
      </ul>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Check, RefreshLeft } from '@element-plus/icons-vue'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { settingsApi } from '@/api/settings'
import { systemApi } from '@/api/auth'
import { normalizeHealth, normalizeSettings } from '@/utils/normalize'
import { formatDateTime } from '@/utils/format'

const loading = ref(false)
const saving = ref(false)
const healthLoading = ref(false)
const health = ref(null)
const updatedAt = ref('')
const updatedBy = ref('')

const form = reactive({
  slow_query_threshold_ms: 1200,
  log_retention_days: 30,
  alert_ai_failure_rate: 0.2,
  alert_slow_surge_factor: 2,
  alert_ai_volume_surge_factor: 3,
  alert_window_minutes: 30,
  cache_ttl_stable: 604800,
  cache_ttl_ai: 1800,
  cache_ttl_negative: 300,
})

const aiFailurePercent = computed({
  get() {
    return Math.round(Number(form.alert_ai_failure_rate || 0) * 1000) / 10
  },
  set(value) {
    const num = Number(value)
    form.alert_ai_failure_rate = Number.isFinite(num) ? Number((num / 100).toFixed(4)) : 0.2
  },
})

const envRows = [
  { name: 'SLOW_QUERY_THRESHOLD_MS', def: '1200', desc: '慢查询阈值（ms）', editable: true },
  { name: 'LOG_RETENTION_DAYS', def: '30', desc: 'search_logs 保留天数', editable: true },
  { name: 'ALERT_AI_FAILURE_RATE', def: '0.2', desc: 'AI 失败率告警阈值', editable: true },
  { name: 'ALERT_SLOW_SURGE_FACTOR', def: '2.0', desc: '慢请求突增倍数', editable: true },
  { name: 'ALERT_AI_VOLUME_SURGE_FACTOR', def: '3.0', desc: 'AI 兜底量突增倍数', editable: true },
  { name: 'ALERT_WINDOW_MINUTES', def: '30', desc: '告警统计窗口（分钟）', editable: false },
  { name: 'CACHE_TTL_STABLE', def: '604800', desc: '稳定库 / 旧库结果 TTL（秒）', editable: false },
  { name: 'CACHE_TTL_AI', def: '1800', desc: 'AI 兜底结果 TTL（秒）', editable: false },
  { name: 'CACHE_TTL_NEGATIVE', def: '300', desc: '负结果缓存 TTL（秒）', editable: false },
  { name: 'LOG_CLEANUP_INTERVAL_SECONDS', def: '21600', desc: '日志清理任务间隔（6h）', editable: false },
]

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

function applySettings(data) {
  const normalized = normalizeSettings(data)
  Object.keys(form).forEach((key) => {
    if (normalized[key] !== undefined) form[key] = normalized[key]
  })
  updatedAt.value = normalized.updated_at || ''
  updatedBy.value = normalized.updated_by || ''
}

async function loadSettings() {
  loading.value = true
  try {
    const data = await settingsApi.get()
    applySettings(data)
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    loading.value = false
  }
}

async function loadHealth() {
  healthLoading.value = true
  try {
    const data = await systemApi.health({ silent: true })
    health.value = normalizeHealth(data)
  } catch (err) {
    health.value = null
  } finally {
    healthLoading.value = false
  }
}

async function saveSettings() {
  if (saving.value) return
  const payload = {
    slow_query_threshold_ms: Number(form.slow_query_threshold_ms),
    log_retention_days: Number(form.log_retention_days),
    alert_ai_failure_rate: Number(form.alert_ai_failure_rate),
    alert_slow_surge_factor: Number(form.alert_slow_surge_factor),
    alert_ai_volume_surge_factor: Number(form.alert_ai_volume_surge_factor),
  }
  if (!Number.isFinite(payload.slow_query_threshold_ms) || payload.slow_query_threshold_ms < 100) {
    ElMessage.warning('慢查询阈值需 ≥ 100 ms')
    return
  }
  if (!Number.isFinite(payload.log_retention_days) || payload.log_retention_days < 1) {
    ElMessage.warning('日志保留天数需 ≥ 1 天')
    return
  }
  if (payload.alert_ai_failure_rate < 0 || payload.alert_ai_failure_rate > 1) {
    ElMessage.warning('AI 失败率阈值需在 0–100% 之间')
    return
  }
  saving.value = true
  try {
    const data = await settingsApi.update(payload)
    if (data && (data.settings || data.slow_query_threshold_ms !== undefined)) {
      applySettings(data)
    }
    updatedAt.value = new Date().toISOString()
    updatedBy.value = '当前管理员'
    ElMessage.success('设置已保存并立即生效')
    loadHealth()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  await loadSettings()
  // 自动降级演示数据后再拉一次健康检查，避免首次并发请求时后端未连接导致的空态
  loadHealth()
})
</script>

<style scoped>
.settings-form {
  max-width: 760px;
}

.form-section-title {
  font-size: 11.5px;
  font-weight: 800;
  letter-spacing: 0.6px;
  color: var(--muted);
  text-transform: uppercase;
  margin: 6px 0 12px;
  padding-bottom: 6px;
  border-bottom: 1px dashed var(--line);
}

.form-grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 18px;
}

.env-tag {
  display: inline-block;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 9.5px;
  font-weight: 600;
  color: var(--muted);
  background: var(--cream-2);
  border-radius: 3px;
  padding: 1px 5px;
  margin-left: 6px;
  vertical-align: 1px;
}

.field-hint {
  font-size: 10.5px;
  color: var(--muted);
  line-height: 1.6;
  margin-top: 4px;
}

.ttl-readonly {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 18px;
}

.ttl-chip {
  display: flex;
  flex-direction: column;
  gap: 2px;
  background: var(--cream);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 8px 12px;
  min-width: 130px;
  font-size: 10.5px;
  color: var(--muted);
}

.ttl-chip b {
  font-size: 14px;
  color: var(--ink);
}

.ttl-chip code {
  font-size: 9px;
  color: var(--muted);
}

.save-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  border-top: 1px solid var(--line);
  padding-top: 16px;
}

.right-col {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}

.health-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.health-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}

.health-name {
  flex: 0 0 82px;
  font-weight: 600;
  color: var(--ink);
}

.health-detail {
  flex: 1 1 auto;
  min-width: 0;
  color: var(--muted);
  font-size: 10.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.health-empty {
  padding: 10px 0;
}

.health-tip {
  margin-top: 10px;
  font-size: 10.5px;
  color: var(--muted);
  line-height: 1.6;
  border-top: 1px dashed var(--line);
  padding-top: 9px;
}

.env-note {
  margin: 0 0 10px;
  font-size: 11px;
  color: var(--muted);
  line-height: 1.65;
}

.env-note code {
  background: var(--cream-2);
  border-radius: 3px;
  padding: 0 4px;
  font-size: 10px;
}

.env-table {
  font-size: 11px;
}

.tiny {
  font-size: 10px;
}

.warning-card {
  margin-top: 14px;
  background: #fbf8ef;
}

.impact-list {
  margin: 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.6;
}

.small {
  font-size: 10.5px;
}

@media (max-width: 1180px) {
  .form-grid-2 {
    grid-template-columns: 1fr;
  }
}
</style>
