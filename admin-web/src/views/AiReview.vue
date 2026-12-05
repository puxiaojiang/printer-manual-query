<template>
  <div class="page">
    <PageHeader
      title="AI 兜底审核"
      subtitle="AI 生成的故障卡默认 pending，必须人工审核通过后才写入正式库并失效相关缓存；驳回记录保留备查。"
    >
      <el-button size="small" :icon="Refresh" :loading="loading" @click="refreshAll">刷新</el-button>
    </PageHeader>

    <!-- 审核统计 -->
    <div class="grid-kpi stats-row">
      <StatCard label="待审核" :value="stats.pending" unit="条" accent="warn" hint="优先处理" />
      <StatCard label="已通过" :value="stats.approved" unit="条" accent="ok" sub="已写入正式库" />
      <StatCard label="已驳回" :value="stats.rejected" unit="条" accent="bad" sub="保留证据备查" />
      <StatCard label="今日新增" :value="stats.today_count" unit="条" accent="yellow" />
      <StatCard
        label="失败率"
        :value="formatPercent(stats.failure_rate)"
        accent="ink"
        hint="ai_failed / 总 AI 调用"
      />
    </div>

    <div class="card filter-card">
      <div class="toolbar">
        <el-select v-model="filters.status" size="small" style="width: 120px" @change="applyFilters">
          <el-option label="待审核" value="pending" />
          <el-option label="已通过" value="approved" />
          <el-option label="已驳回" value="rejected" />
          <el-option label="全部状态" value="all" />
        </el-select>
        <el-input
          v-model="filters.q"
          size="small"
          clearable
          placeholder="关键词（查询词/品牌/机型/代码）"
          style="width: 220px"
          @keyup.enter="applyFilters"
        />
        <el-input
          v-model="filters.brand"
          size="small"
          clearable
          placeholder="品牌"
          style="width: 128px"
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
          style="width: 220px"
          @change="applyFilters"
        />
        <el-button size="small" type="primary" :icon="Search" @click="applyFilters">查询</el-button>
        <el-button size="small" @click="resetFilters">重置</el-button>
        <span class="spacer"></span>
        <el-button
          size="small"
          type="success"
          plain
          :disabled="!selectedRows.length"
          @click="batchApprove"
        >
          批量通过（{{ selectedRows.length }}）
        </el-button>
      </div>
    </div>

    <div class="card table-card">
      <el-table
        ref="tableRef"
        v-loading="loading"
        :data="rows"
        size="small"
        row-key="id"
        max-height="560"
        highlight-current-row
        @selection-change="handleSelectionChange"
        @row-click="openDetail"
      >
        <el-table-column type="selection" width="42" :selectable="isSelectable" />
        <el-table-column label="查询词" min-width="210">
          <template #default="{ row }">
            <div class="query-cell">
              <span class="query-text" :title="row.query">{{ row.query || '—' }}</span>
              <div class="query-tags">
                <span v-if="row.brand" class="mini-tag">{{ row.brand }}</span>
                <span v-if="row.model" class="mini-tag">{{ row.model }}</span>
                <span v-if="row.code" class="mini-tag code">{{ row.code }}</span>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="模型" min-width="110" show-overflow-tooltip>
          <template #default="{ row }">{{ row.model_name || '—' }}</template>
        </el-table-column>
        <el-table-column label="耗时" width="92" align="right">
          <template #default="{ row }">
            <span :class="row.latency_ms > 3000 ? 'text-warn' : ''">
              {{ formatNumber(row.latency_ms) }} ms
            </span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="96" align="center">
          <template #default="{ row }"><StatusTag :status="row.status" /></template>
        </el-table-column>
        <el-table-column label="创建时间" width="152">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="188" fixed="right">
          <template #default="{ row }">
            <div class="row-actions" @click.stop>
              <el-button link type="primary" size="small" @click="openDetail(row)">查看</el-button>
              <template v-if="row.status === 'pending'">
                <el-button link type="success" size="small" @click="approve(row)">通过</el-button>
                <el-button link type="danger" size="small" @click="reject(row)">驳回</el-button>
              </template>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无 AI 兜底记录" :image-size="76" />
        </template>
      </el-table>

      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[10, 20, 50, 100]"
        background
        layout="total, sizes, prev, pager, next, jumper"
        @size-change="onPageSizeChange"
        @current-change="loadList"
      />
    </div>

    <!-- 详情抽屉 -->
    <el-drawer
      v-model="drawer.visible"
      size="760px"
      direction="rtl"
      :close-on-click-modal="true"
      destroy-on-close
    >
      <template #header>
        <div class="drawer-head">
          <span class="drawer-title">AI 兜底记录 #{{ drawer.record ? drawer.record.id : '—' }}</span>
          <StatusTag v-if="drawer.record" :status="drawer.record.status" />
        </div>
      </template>

      <div v-loading="detailLoading" class="drawer-body">
        <template v-if="drawer.record">
          <!-- 审核状态与操作 -->
          <div class="drawer-toolbar">
            <div class="toolbar-info">
              <span v-if="drawer.record.status === 'pending'" class="text-warn strong">
                待审核：通过后写入正式库 + 缓存失效
              </span>
              <span v-else class="muted">
                审核人：{{ drawer.record.reviewed_by || '—' }} · 时间：
                {{ formatDateTime(drawer.record.reviewed_at) }}
              </span>
            </div>
            <div class="toolbar-actions" v-if="drawer.record.status === 'pending'">
              <el-button size="small" :loading="saving" @click="saveEdits">保存编辑</el-button>
              <el-button size="small" type="success" :loading="acting" @click="approve(drawer.record)">
                审核通过
              </el-button>
              <el-button size="small" type="danger" plain @click="reject(drawer.record)">驳回</el-button>
            </div>
          </div>

          <el-alert
            v-if="drawer.record.review_note"
            :title="`审核备注：${drawer.record.review_note}`"
            type="info"
            :closable="false"
            show-icon
            class="review-note"
          />

          <!-- 原始查询与元信息 -->
          <section class="detail-section">
            <h4>原始查询</h4>
            <div class="query-box">{{ drawer.record.query || '—' }}</div>
            <div class="kv-grid meta-grid">
              <div class="kv"><div class="k">品牌</div><div class="v">{{ drawer.record.brand || '—' }}</div></div>
              <div class="kv"><div class="k">机型</div><div class="v">{{ drawer.record.model || '—' }}</div></div>
              <div class="kv"><div class="k">代码</div><div class="v">{{ drawer.record.code || '—' }}</div></div>
              <div class="kv"><div class="k">模型</div><div class="v">{{ drawer.record.model_name || '—' }}</div></div>
              <div class="kv"><div class="k">耗时</div><div class="v">{{ formatNumber(drawer.record.latency_ms) }} ms</div></div>
              <div class="kv">
                <div class="k">Token</div>
                <div class="v">
                  {{ formatNumber(drawer.record.prompt_tokens) }} +
                  {{ formatNumber(drawer.record.completion_tokens) }}
                </div>
              </div>
              <div class="kv"><div class="k">来源</div><div class="v">{{ drawer.record.provider || '—' }}</div></div>
              <div class="kv">
                <div class="k">创建时间</div><div class="v">{{ formatDateTime(drawer.record.created_at) }}</div>
              </div>
            </div>
          </section>

          <!-- 校验告警 -->
          <section class="detail-section">
            <h4>校验告警（幻觉过滤）</h4>
            <div v-if="warnings.length" class="warning-list">
              <div v-for="(warning, index) in warnings" :key="index" class="warning-item">
                <span class="warning-dot"></span>{{ warning.message }}
              </div>
            </div>
            <div v-else class="muted small">未发现校验告警</div>
          </section>

          <!-- AI 原文 JSON -->
          <section class="detail-section">
            <h4>AI 原文 JSON</h4>
            <JsonBlock :value="drawer.record.raw_response" title="raw_response" max-height="220px" />
          </section>

          <!-- 归一化内容编辑 -->
          <section class="detail-section">
            <div class="section-head">
              <h4>归一化内容{{ drawer.record.status === 'pending' ? '（可编辑）' : '（只读）' }}</h4>
              <span class="hint">通过时将以此内容写入正式库 fault_cards</span>
            </div>
            <el-form label-position="top" :disabled="drawer.record.status !== 'pending'">
              <el-form-item label="标题">
                <el-input v-model="editForm.title" maxlength="120" show-word-limit />
              </el-form-item>
              <el-form-item label="故障说明">
                <el-input v-model="editForm.fault_summary" type="textarea" :rows="4" maxlength="800" show-word-limit />
              </el-form-item>

              <el-form-item label="可能原因">
                <div class="list-editor">
                  <div v-for="(item, index) in editForm.causes" :key="`cause-${index}`" class="list-editor-row">
                    <el-input v-model="editForm.causes[index]" size="small" placeholder="可能原因" />
                    <el-button link type="danger" :icon="Delete" @click="editForm.causes.splice(index, 1)" />
                  </div>
                  <el-button link type="primary" size="small" @click="editForm.causes.push('')">
                    + 添加原因
                  </el-button>
                </div>
              </el-form-item>

              <el-form-item label="排查 / 维修步骤（有序）">
                <div class="list-editor">
                  <div v-for="(item, index) in editForm.steps" :key="`step-${index}`" class="list-editor-row">
                    <span class="step-index">{{ index + 1 }}</span>
                    <el-input v-model="editForm.steps[index]" size="small" placeholder="步骤内容" />
                    <el-button link type="danger" :icon="Delete" @click="editForm.steps.splice(index, 1)" />
                  </div>
                  <el-button link type="primary" size="small" @click="editForm.steps.push('')">
                    + 添加步骤
                  </el-button>
                </div>
              </el-form-item>

              <el-form-item label="配件信息">
                <div class="list-editor">
                  <div v-for="(part, index) in editForm.parts" :key="`part-${index}`" class="part-row">
                    <el-input v-model="editForm.parts[index].name" size="small" placeholder="配件名称" />
                    <el-input v-model="editForm.parts[index].part_no" size="small" placeholder="件号（未知留空）" />
                    <el-input v-model="editForm.parts[index].note" size="small" placeholder="备注" />
                    <el-button link type="danger" :icon="Delete" @click="editForm.parts.splice(index, 1)" />
                  </div>
                  <el-button
                    link
                    type="primary"
                    size="small"
                    @click="editForm.parts.push({ name: '', part_no: '', note: '' })"
                  >
                    + 添加配件
                  </el-button>
                </div>
              </el-form-item>

              <el-form-item label="安全提示">
                <div class="list-editor">
                  <div v-for="(item, index) in editForm.safety_notes" :key="`safety-${index}`" class="list-editor-row">
                    <el-input v-model="editForm.safety_notes[index]" size="small" placeholder="安全提示" />
                    <el-button link type="danger" :icon="Delete" @click="editForm.safety_notes.splice(index, 1)" />
                  </div>
                  <el-button link type="primary" size="small" @click="editForm.safety_notes.push('')">
                    + 添加安全提示
                  </el-button>
                </div>
              </el-form-item>

              <el-form-item label="置信度">
                <el-input-number
                  v-model="editForm.confidence"
                  :min="0"
                  :max="1"
                  :step="0.01"
                  :precision="2"
                  size="small"
                />
                <span class="muted small confidence-hint">0–1，低于 0.70 建议重点核实</span>
              </el-form-item>
            </el-form>

            <div v-if="drawer.record.status === 'pending'" class="drawer-actions">
              <el-button :loading="saving" @click="saveEdits">保存编辑（尚未入库）</el-button>
              <el-button type="success" :loading="acting" @click="approve(drawer.record)">审核通过</el-button>
              <el-button type="danger" plain @click="reject(drawer.record)">驳回</el-button>
            </div>
          </section>
        </template>
        <EmptyState
          v-else
          title="无法加载 AI 记录详情"
          :description="detailError || '请稍后重试'"
          icon="WarningFilled"
        >
          <el-button size="small" @click="drawer.visible = false">关闭</el-button>
        </EmptyState>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Delete, Refresh, Search } from '@element-plus/icons-vue'
import PageHeader from '@/components/PageHeader.vue'
import StatCard from '@/components/StatCard.vue'
import StatusTag from '@/components/StatusTag.vue'
import JsonBlock from '@/components/JsonBlock.vue'
import EmptyState from '@/components/EmptyState.vue'
import { aiReviewApi } from '@/api/aiReview'
import {
  normalizeAiDetail,
  normalizeAiRecord,
  normalizeAiStats,
  normalizePaged,
} from '@/utils/normalize'
import { dateRangeToParams, formatDateTime, formatNumber, formatPercent } from '@/utils/format'

const filters = reactive({
  status: 'pending',
  q: '',
  brand: '',
  dateRange: [],
})

const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const rows = ref([])
const loading = ref(false)
const stats = ref({ pending: 0, approved: 0, rejected: 0, today_count: 0, failure_rate: 0 })
const selectedRows = ref([])
const tableRef = ref(null)

const drawer = reactive({ visible: false, record: null })
const detailLoading = ref(false)
const detailError = ref('')
const saving = ref(false)
const acting = ref(false)

const editForm = reactive({
  title: '',
  fault_summary: '',
  causes: [],
  steps: [],
  parts: [],
  safety_notes: [],
  confidence: null,
})

const warnings = computed(() => (drawer.record ? drawer.record.validation_warnings || [] : []))

function buildParams() {
  const range = dateRangeToParams(filters.dateRange)
  return {
    status: filters.status === 'all' ? '' : filters.status,
    q: filters.q.trim(),
    brand: filters.brand.trim(),
    date_from: range.date_from,
    date_to: range.date_to,
    page: page.value,
    page_size: pageSize.value,
  }
}

async function loadList() {
  loading.value = true
  try {
    const data = await aiReviewApi.list(buildParams())
    const paged = normalizePaged(data, normalizeAiRecord)
    rows.value = paged.items
    total.value = paged.total
  } catch (err) {
    rows.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

async function loadStats() {
  try {
    const data = await aiReviewApi.stats({ silent: true })
    stats.value = normalizeAiStats(data)
  } catch (err) {
    /* 统计失败不阻塞列表 */
  }
}

async function refreshAll() {
  await Promise.all([loadList(), loadStats()])
}

function applyFilters() {
  page.value = 1
  loadList()
}

function resetFilters() {
  filters.status = 'pending'
  filters.q = ''
  filters.brand = ''
  filters.dateRange = []
  page.value = 1
  loadList()
}

function onPageSizeChange() {
  page.value = 1
  loadList()
}

function isSelectable(row) {
  return row.status === 'pending'
}

function handleSelectionChange(selection) {
  selectedRows.value = selection
}

function resetEditForm(payload) {
  const data = payload || {}
  editForm.title = data.title || ''
  editForm.fault_summary = data.fault_summary || ''
  editForm.causes = Array.isArray(data.causes) ? data.causes.slice() : []
  editForm.steps = Array.isArray(data.steps) ? data.steps.slice() : []
  editForm.parts = Array.isArray(data.parts)
    ? data.parts.map((part) => ({ ...part }))
    : []
  editForm.safety_notes = Array.isArray(data.safety_notes) ? data.safety_notes.slice() : []
  editForm.confidence = data.confidence === null || data.confidence === undefined ? null : Number(data.confidence)
}

async function openDetail(row) {
  drawer.visible = true
  drawer.record = row
  detailError.value = ''
  resetEditForm(row.payload)
  detailLoading.value = true
  try {
    const data = await aiReviewApi.detail(row.id, { silent: true })
    const record = normalizeAiDetail(data)
    drawer.record = record
    resetEditForm(record.payload)
  } catch (err) {
    detailError.value = (err && err.message) || '详情加载失败'
  } finally {
    detailLoading.value = false
  }
}

function payloadFromForm() {
  return {
    title: editForm.title.trim(),
    fault_summary: editForm.fault_summary.trim(),
    causes: editForm.causes.map((item) => String(item || '').trim()).filter(Boolean),
    steps: editForm.steps.map((item) => String(item || '').trim()).filter(Boolean),
    parts: editForm.parts
      .map((part) => ({
        name: String(part.name || '').trim(),
        part_no: String(part.part_no || '').trim(),
        note: String(part.note || '').trim(),
      }))
      .filter((part) => part.name || part.part_no),
    safety_notes: editForm.safety_notes.map((item) => String(item || '').trim()).filter(Boolean),
    confidence: editForm.confidence === null ? null : Number(editForm.confidence),
  }
}

async function saveEdits() {
  if (!drawer.record) return
  if (saving.value) return
  const payload = payloadFromForm()
  if (!payload.fault_summary) {
    ElMessage.warning('故障说明不能为空')
    return
  }
  saving.value = true
  try {
    const data = await aiReviewApi.update(drawer.record.id, payload)
    const record = data && data.record ? normalizeAiRecord(data.record) : drawer.record
    if (data && data.record) {
      drawer.record = record
      resetEditForm(record.payload)
    } else {
      drawer.record.payload = payload
    }
    ElMessage.success('AI 归一化内容已保存（尚未写入正式库）')
    loadList()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    saving.value = false
  }
}

async function approve(row) {
  if (!row || row.status !== 'pending' || acting.value) return
  let note = ''
  try {
    const result = await ElMessageBox.prompt(
      '通过后将写入正式库 fault_cards，并失效相关 Redis 缓存（下次离线库发布会包含该卡）。可填写审核备注。',
      '审核通过确认',
      {
        confirmButtonText: '确认通过',
        cancelButtonText: '取消',
        inputPlaceholder: '审核备注（可选）',
        inputValue: '',
        inputValidator: () => true,
      },
    )
    note = (result && result.value) || ''
  } catch (err) {
    return
  }
  acting.value = true
  try {
    const data = await aiReviewApi.approve(row.id, note)
    const invalidated = Array.isArray(data && data.invalidated_cache_keys)
      ? data.invalidated_cache_keys.length
      : Number((data && data.invalidated_count) || 0)
    ElMessage.success(
      `已审核通过：写入正式库（故障卡 #${(data && data.fault_card_id) || '—'}），缓存失效 ${invalidated} 个键`,
    )
    if (drawer.visible && drawer.record && String(drawer.record.id) === String(row.id)) {
      drawer.visible = false
    }
    await refreshAll()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    acting.value = false
  }
}

async function reject(row) {
  if (!row || row.status !== 'pending' || acting.value) return
  let reason = ''
  try {
    const result = await ElMessageBox.prompt(
      '驳回原因将保留备查；被驳回的记录不会再作为缓存返回。',
      '驳回 AI 记录',
      {
        confirmButtonText: '确认驳回',
        cancelButtonText: '取消',
        inputPlaceholder: '请填写驳回原因（必填）',
        inputValidator: (value) => {
          if (!value || !String(value).trim()) return '请填写驳回原因'
          return true
        },
      },
    )
    reason = String(result.value || '').trim()
  } catch (err) {
    return
  }
  acting.value = true
  try {
    await aiReviewApi.reject(row.id, reason)
    ElMessage.success('已驳回，记录保留备查')
    if (drawer.visible && drawer.record && String(drawer.record.id) === String(row.id)) {
      drawer.visible = false
    }
    await refreshAll()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    acting.value = false
  }
}

async function batchApprove() {
  const ids = selectedRows.value.map((row) => row.id)
  if (!ids.length) return
  if (ids.length > 100) {
    ElMessage.warning('单次批量审核最多 100 条')
    return
  }
  try {
    await ElMessageBox.confirm(
      `确认批量通过所选 ${ids.length} 条记录？通过后写入正式库并失效相关缓存。`,
      '批量审核通过',
      { confirmButtonText: '确认通过', cancelButtonText: '取消', type: 'warning' },
    )
  } catch (err) {
    return
  }
  acting.value = true
  try {
    const data = await aiReviewApi.batchApprove(ids, '批量审核通过')
    const approved = (data && data.approved_count) ?? ids.length
    const failed = Array.isArray(data && data.failed) ? data.failed.length : 0
    ElMessage.success(`批量审核完成：通过 ${approved} 条${failed ? `，失败 ${failed} 条` : ''}`)
    if (tableRef.value) tableRef.value.clearSelection()
    await refreshAll()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    acting.value = false
  }
}

onMounted(refreshAll)
</script>

<style scoped>
.stats-row {
  margin-bottom: 14px;
}

.filter-card {
  margin-bottom: 14px;
  padding: 12px 14px;
}

.table-card {
  padding: 12px 14px 10px;
}

.query-cell {
  min-width: 0;
}

.query-text {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 600;
  color: var(--ink);
}

.query-tags {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
  margin-top: 3px;
}

.mini-tag {
  font-size: 10px;
  color: var(--muted);
  background: var(--cream-2);
  border-radius: 3px;
  padding: 1px 5px;
  line-height: 1.4;
}

.mini-tag.code {
  background: #fdf3c9;
  color: #7a5f00;
  font-weight: 700;
}

.row-actions {
  display: flex;
  align-items: center;
}

.el-table {
  cursor: pointer;
}

/* 抽屉 */
.drawer-head {
  display: flex;
  align-items: center;
  gap: 10px;
}

.drawer-title {
  font-size: 15px;
  font-weight: 800;
  color: var(--ink);
}

.drawer-body {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.drawer-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  background: var(--cream);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px 12px;
}

.toolbar-info {
  font-size: 12px;
}

.toolbar-actions {
  margin-left: auto;
  display: flex;
  gap: 8px;
}

.review-note {
  margin: 0;
}

.detail-section h4 {
  margin: 0 0 10px;
  font-size: 13px;
  font-weight: 800;
  color: var(--ink);
  letter-spacing: 0.3px;
  padding-left: 9px;
  position: relative;
}

.detail-section h4::before {
  content: '';
  position: absolute;
  left: 0;
  top: 3px;
  bottom: 3px;
  width: 3px;
  border-radius: 2px;
  background: var(--yellow);
}

.query-box {
  background: var(--cream);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 12px 14px;
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
  margin-bottom: 12px;
  word-break: break-all;
}

.meta-grid {
  margin-top: 4px;
}

.warning-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.warning-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  background: #fdf5e4;
  border: 1px solid #efdcae;
  border-radius: 7px;
  padding: 8px 11px;
  font-size: 12px;
  color: #7a5f00;
  line-height: 1.55;
}

.warning-dot {
  flex: 0 0 auto;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--warn);
  margin-top: 6px;
}

.section-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}

.section-head .hint {
  font-size: 11px;
  color: var(--muted);
  margin-bottom: 10px;
}

.list-editor {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.list-editor-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
}

.list-editor-row .el-input {
  flex: 1 1 auto;
}

.step-index {
  flex: 0 0 22px;
  height: 22px;
  border-radius: 5px;
  background: var(--ink);
  color: var(--yellow);
  font-size: 11px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}

.part-row {
  display: grid;
  grid-template-columns: 1.1fr 1fr 1.4fr 28px;
  gap: 8px;
  align-items: center;
  width: 100%;
}

.part-row .el-button {
  margin: 0;
}

.confidence-hint {
  margin-left: 10px;
}

.small {
  font-size: 11.5px;
}

.drawer-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  border-top: 1px solid var(--line);
  padding-top: 16px;
  margin-top: 16px;
}

:deep(.el-drawer__body) {
  padding-top: 14px;
}
</style>
