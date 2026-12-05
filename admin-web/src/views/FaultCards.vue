<template>
  <div class="page">
    <PageHeader
      title="故障库"
      subtitle="正式故障库：AI 审核通过 + 人工录入 + 旧库导入 + 批量导入。发布后进入离线库快照与搜索命中链路。"
    >
      <el-button size="small" :icon="Refresh" :loading="loading" @click="loadList">刷新</el-button>
      <el-button size="small" :icon="Upload" @click="openImport">CSV 导入</el-button>
      <el-button size="small" :icon="Download" :loading="exporting" @click="exportCsv">导出</el-button>
      <el-button size="small" type="primary" :icon="Plus" @click="openCreate">新建故障卡</el-button>
    </PageHeader>

    <div class="card filter-card">
      <div class="toolbar">
        <el-input
          v-model="filters.q"
          size="small"
          clearable
          class="wide"
          placeholder="搜索标题/故障说明/品牌/机型/代码"
          @keyup.enter="applyFilters"
        />
        <el-input v-model="filters.brand" size="small" clearable placeholder="品牌" @keyup.enter="applyFilters" />
        <el-input v-model="filters.model" size="small" clearable placeholder="机型" @keyup.enter="applyFilters" />
        <el-input v-model="filters.code" size="small" clearable placeholder="代码" style="width: 120px" @keyup.enter="applyFilters" />
        <el-select v-model="filters.status" size="small" style="width: 128px">
          <el-option label="全部状态" value="all" />
          <el-option label="已发布" value="published" />
          <el-option label="草稿" value="draft" />
          <el-option label="已归档" value="archived" />
        </el-select>
        <el-button size="small" type="primary" :icon="Search" @click="applyFilters">查询</el-button>
        <el-button size="small" @click="resetFilters">重置</el-button>
        <span class="spacer"></span>
        <span class="muted small">共 {{ formatNumber(total) }} 条</span>
      </div>
    </div>

    <div class="card table-card">
      <el-table v-loading="loading" :data="rows" size="small" row-key="id" max-height="620">
        <el-table-column label="标题 / 故障说明" min-width="250">
          <template #default="{ row }">
            <div class="title-cell">
              <span class="title-text">{{ row.title || '（无标题）' }}</span>
              <span class="summary-text">{{ truncate(row.fault_summary, 72) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="品牌 / 机型" width="132">
          <template #default="{ row }">
            <div class="brand-model">
              <span>{{ row.brand || '—' }}</span>
              <span class="model">{{ row.model || '—' }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="代码" width="90">
          <template #default="{ row }">
            <span v-if="row.code" class="code-pill">{{ row.code }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="来源" width="104">
          <template #default="{ row }">
            <span class="badge" :class="sourceMeta(row.source).badge">{{ sourceMeta(row.source).label }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="86" align="center">
          <template #default="{ row }"><StatusTag :status="row.review_status" /></template>
        </el-table-column>
        <el-table-column label="置信度" width="76" align="right">
          <template #default="{ row }">
            <span v-if="row.confidence !== null" class="mono">{{ (row.confidence * 100).toFixed(0) }}%</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="138">
          <template #default="{ row }">{{ formatDateTime(row.updated_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="172" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
              <el-button
                v-if="row.review_status === 'draft'"
                link
                type="success"
                size="small"
                @click="publishCard(row)"
              >
                发布
              </el-button>
              <el-button
                v-if="row.review_status !== 'archived'"
                link
                type="danger"
                size="small"
                @click="archiveCard(row)"
              >
                归档
              </el-button>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无故障卡数据" :image-size="76" />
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

    <!-- 新建 / 编辑 -->
    <el-dialog
      v-model="dialog.visible"
      :title="dialog.editingId ? `编辑故障卡 #${dialog.editingId}` : '新建故障卡'"
      width="780px"
      top="5vh"
      destroy-on-close
    >
      <el-form label-position="top" class="card-form">
        <div class="form-grid-3">
          <el-form-item label="品牌">
            <el-input v-model="form.brand" placeholder="如：惠普" maxlength="40" />
          </el-form-item>
          <el-form-item label="机型">
            <el-input v-model="form.model" placeholder="如：M706" maxlength="60" />
          </el-form-item>
          <el-form-item label="代码">
            <el-input v-model="form.code" placeholder="如：59 / C-3721" maxlength="40" />
          </el-form-item>
        </div>

        <el-form-item label="标题">
          <el-input v-model="form.title" maxlength="120" show-word-limit placeholder="如：惠普 M706 报 59 定影器故障" />
        </el-form-item>
        <el-form-item label="故障说明（必填）">
          <el-input
            v-model="form.fault_summary"
            type="textarea"
            :rows="3"
            maxlength="800"
            show-word-limit
            placeholder="描述故障现象、代码含义与处理结论"
          />
        </el-form-item>

        <div class="form-grid-2">
          <el-form-item label="来源">
            <el-select v-model="form.source" style="width: 100%">
              <el-option label="人工录入" value="manual" />
              <el-option label="AI 审核入库" value="ai_reviewed" />
              <el-option label="旧库导入" value="legacy_import" />
              <el-option label="批量导入" value="import" />
            </el-select>
          </el-form-item>
          <el-form-item label="状态">
            <el-select v-model="form.review_status" style="width: 100%">
              <el-option label="草稿（不进入离线包）" value="draft" />
              <el-option label="已发布（进入正式库）" value="published" />
            </el-select>
          </el-form-item>
        </div>

        <el-form-item label="可能原因">
          <div class="list-editor">
            <div v-for="(item, index) in form.causes" :key="`cause-${index}`" class="list-row">
              <el-input v-model="form.causes[index]" size="small" placeholder="可能原因" />
              <el-button link type="danger" :icon="Delete" @click="form.causes.splice(index, 1)" />
            </div>
            <el-button link type="primary" size="small" @click="form.causes.push('')">+ 添加原因</el-button>
          </div>
        </el-form-item>

        <el-form-item label="排查 / 维修步骤（有序）">
          <div class="list-editor">
            <div v-for="(item, index) in form.steps" :key="`step-${index}`" class="list-row">
              <span class="step-index">{{ index + 1 }}</span>
              <el-input v-model="form.steps[index]" size="small" placeholder="步骤内容" />
              <el-button link type="danger" :icon="Delete" @click="form.steps.splice(index, 1)" />
            </div>
            <el-button link type="primary" size="small" @click="form.steps.push('')">+ 添加步骤</el-button>
          </div>
        </el-form-item>

        <el-form-item label="配件信息">
          <div class="list-editor">
            <div v-for="(part, index) in form.parts" :key="`part-${index}`" class="part-row">
              <el-input v-model="form.parts[index].name" size="small" placeholder="配件名称" />
              <el-input v-model="form.parts[index].part_no" size="small" placeholder="件号" />
              <el-input v-model="form.parts[index].note" size="small" placeholder="备注" />
              <el-button link type="danger" :icon="Delete" @click="form.parts.splice(index, 1)" />
            </div>
            <el-button
              link
              type="primary"
              size="small"
              @click="form.parts.push({ name: '', part_no: '', note: '' })"
            >
              + 添加配件
            </el-button>
          </div>
        </el-form-item>

        <el-form-item label="安全提示">
          <div class="list-editor">
            <div v-for="(item, index) in form.safety_notes" :key="`safety-${index}`" class="list-row">
              <el-input v-model="form.safety_notes[index]" size="small" placeholder="安全提示" />
              <el-button link type="danger" :icon="Delete" @click="form.safety_notes.splice(index, 1)" />
            </div>
            <el-button link type="primary" size="small" @click="form.safety_notes.push('')">+ 添加安全提示</el-button>
          </div>
        </el-form-item>

        <el-form-item label="置信度（0–1，可空）">
          <el-input-number v-model="form.confidence" :min="0" :max="1" :step="0.01" :precision="2" size="small" />
          <el-button link size="small" class="clear-confidence" @click="form.confidence = null">清空</el-button>
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="dialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveCard">保存</el-button>
      </template>
    </el-dialog>

    <!-- CSV 导入 -->
    <el-dialog v-model="importDialog.visible" title="从 CSV / JSONL 导入故障卡" width="620px">
      <el-alert
        title="字段与 fault_card 一致：brand, model, code, title, fault_summary, causes, steps, parts, safety_notes, source, review_status"
        type="info"
        :closable="false"
        show-icon
        class="import-tip"
      />
      <el-upload
        v-model:file-list="fileList"
        drag
        :auto-upload="false"
        :limit="1"
        accept=".csv,.jsonl,.txt"
        :on-change="onFileChange"
        :on-remove="onFileRemove"
        :on-exceed="onFileExceed"
      >
        <el-icon class="upload-icon"><UploadFilled /></el-icon>
        <div class="el-upload__text">拖拽文件到此处，或<em>点击选择文件</em></div>
        <template #tip>
          <div class="el-upload__tip">单文件；CSV 首行需为表头，JSONL 每行一个对象；导入结果会返回接受/拒绝条数与错误列表。</div>
        </template>
      </el-upload>

      <div v-if="importResult" class="import-result">
        <el-alert
          :title="`导入完成：接受 ${importResult.accepted} 条，拒绝 ${importResult.rejected} 条（任务 ${importResult.job_id || '—'}）`"
          :type="importResult.rejected ? 'warning' : 'success'"
          :closable="false"
          show-icon
        />
        <div v-if="importResult.errors && importResult.errors.length" class="import-errors">
          <div class="errors-head">错误明细（最多展示 10 条）</div>
          <div v-for="(item, index) in importResult.errors.slice(0, 10)" :key="index" class="error-row">
            <span class="error-line">第 {{ item.line || '—' }} 行</span>
            <span>{{ item.error || item.message || '格式错误' }}</span>
          </div>
        </div>
      </div>

      <template #footer>
        <el-button @click="importDialog.visible = false">关闭</el-button>
        <el-button type="primary" :loading="importing" :disabled="!importFile" @click="submitImport">
          开始导入
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Delete, Download, Plus, Refresh, Search, Upload } from '@element-plus/icons-vue'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { faultCardsApi } from '@/api/faultCards'
import { normalizeFaultCard, normalizePaged } from '@/utils/normalize'
import {
  FAULT_SOURCE_META,
  downloadBlob,
  formatDateTime,
  formatNumber,
  truncate,
} from '@/utils/format'
import { normalizeExportName } from '@/utils/normalize'

const filters = reactive({ q: '', brand: '', model: '', code: '', status: 'all' })
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const rows = ref([])
const loading = ref(false)
const exporting = ref(false)

const dialog = reactive({ visible: false, editingId: null })
const saving = ref(false)
const form = reactive(createEmptyForm())

const importDialog = reactive({ visible: false })
const fileList = ref([])
const importFile = ref(null)
const importing = ref(false)
const importResult = ref(null)

function createEmptyForm() {
  return {
    brand: '',
    model: '',
    code: '',
    title: '',
    fault_summary: '',
    causes: [],
    steps: [],
    parts: [],
    safety_notes: [],
    source: 'manual',
    review_status: 'draft',
    confidence: null,
  }
}

function resetForm(source) {
  const data = source || createEmptyForm()
  form.brand = data.brand || ''
  form.model = data.model || ''
  form.code = data.code || ''
  form.title = data.title || ''
  form.fault_summary = data.fault_summary || ''
  form.causes = Array.isArray(data.causes) ? data.causes.slice() : []
  form.steps = Array.isArray(data.steps) ? data.steps.slice() : []
  form.parts = Array.isArray(data.parts) ? data.parts.map((part) => ({ ...part })) : []
  form.safety_notes = Array.isArray(data.safety_notes) ? data.safety_notes.slice() : []
  form.source = data.source || 'manual'
  form.review_status = data.review_status === 'published' ? 'published' : 'draft'
  form.confidence = data.confidence === null || data.confidence === undefined ? null : Number(data.confidence)
}

function sourceMeta(source) {
  return FAULT_SOURCE_META[source] || { label: source || '未知', badge: 'gray' }
}

function buildParams() {
  return {
    q: filters.q.trim(),
    brand: filters.brand.trim(),
    model: filters.model.trim(),
    code: filters.code.trim(),
    status: filters.status,
    page: page.value,
    page_size: pageSize.value,
  }
}

async function loadList() {
  loading.value = true
  try {
    const data = await faultCardsApi.list(buildParams())
    const paged = normalizePaged(data, normalizeFaultCard)
    rows.value = paged.items
    total.value = paged.total
  } catch (err) {
    rows.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

function applyFilters() {
  page.value = 1
  loadList()
}

function resetFilters() {
  filters.q = ''
  filters.brand = ''
  filters.model = ''
  filters.code = ''
  filters.status = 'all'
  page.value = 1
  loadList()
}

function onPageSizeChange() {
  page.value = 1
  loadList()
}

function openCreate() {
  dialog.editingId = null
  resetForm(null)
  dialog.visible = true
}

function openEdit(row) {
  dialog.editingId = row.id
  resetForm(row)
  dialog.visible = true
}

function formPayload() {
  return {
    brand: form.brand.trim(),
    model: form.model.trim(),
    code: form.code.trim(),
    title: form.title.trim(),
    fault_summary: form.fault_summary.trim(),
    causes: form.causes.map((item) => String(item || '').trim()).filter(Boolean),
    steps: form.steps.map((item) => String(item || '').trim()).filter(Boolean),
    parts: form.parts
      .map((part) => ({
        name: String(part.name || '').trim(),
        part_no: String(part.part_no || '').trim(),
        note: String(part.note || '').trim(),
      }))
      .filter((part) => part.name || part.part_no),
    safety_notes: form.safety_notes.map((item) => String(item || '').trim()).filter(Boolean),
    source: form.source,
    review_status: form.review_status,
    confidence: form.confidence === null ? null : Number(form.confidence),
  }
}

async function saveCard() {
  const payload = formPayload()
  if (!payload.fault_summary) {
    ElMessage.warning('请填写故障说明（fault_summary 为必填字段）')
    return
  }
  if (!payload.title) {
    payload.title = `${payload.brand} ${payload.model} ${payload.code}`.trim() || payload.fault_summary.slice(0, 40)
  }
  saving.value = true
  try {
    if (dialog.editingId) {
      await faultCardsApi.update(dialog.editingId, payload)
      ElMessage.success('故障卡已保存，相关缓存已失效')
    } else {
      await faultCardsApi.create(payload)
      ElMessage.success('故障卡已创建')
    }
    dialog.visible = false
    await loadList()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    saving.value = false
  }
}

async function publishCard(row) {
  try {
    await ElMessageBox.confirm(
      `确认发布故障卡「${row.title || row.id}」？发布后进入正式库，相关缓存会失效。`,
      '发布故障卡',
      { confirmButtonText: '确认发布', cancelButtonText: '取消', type: 'warning' },
    )
  } catch (err) {
    return
  }
  try {
    await faultCardsApi.publish(row.id)
    ElMessage.success('已发布到正式库，相关缓存已失效')
    await loadList()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  }
}

async function archiveCard(row) {
  try {
    await ElMessageBox.confirm(
      `确认归档故障卡「${row.title || row.id}」？归档为软删除，离线库下次发布时会带上删除指令。`,
      '归档故障卡',
      { confirmButtonText: '确认归档', cancelButtonText: '取消', type: 'warning' },
    )
  } catch (err) {
    return
  }
  try {
    await faultCardsApi.remove(row.id)
    ElMessage.success('已归档（软删除）')
    await loadList()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  }
}

async function exportCsv() {
  if (exporting.value) return
  exporting.value = true
  try {
    const params = buildParams()
    delete params.page
    delete params.page_size
    const blob = await faultCardsApi.exportCsv(params)
    downloadBlob(blob, normalizeExportName('故障库'))
    ElMessage.success('CSV 已开始下载（UTF-8 BOM）')
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    exporting.value = false
  }
}

function openImport() {
  fileList.value = []
  importFile.value = null
  importResult.value = null
  importDialog.visible = true
}

function onFileChange(file) {
  importFile.value = file && file.raw ? file.raw : null
  importResult.value = null
}

function onFileRemove() {
  importFile.value = null
}

function onFileExceed() {
  ElMessage.warning('一次只支持上传一个文件，请先移除已选文件')
}

async function submitImport() {
  if (!importFile.value || importing.value) return
  importing.value = true
  try {
    const data = await faultCardsApi.importFile(importFile.value)
    importResult.value = {
      job_id: data && data.job_id,
      accepted: (data && data.accepted) || 0,
      rejected: (data && data.rejected) || 0,
      errors: (data && (data.errors || data.error_details)) || [],
    }
    ElMessage.success('导入任务已完成')
    await loadList()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    importing.value = false
  }
}

onMounted(loadList)
</script>

<style scoped>
.filter-card {
  margin-bottom: 14px;
  padding: 12px 14px;
}

.table-card {
  padding: 12px 14px 10px;
}

.title-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.title-text {
  font-weight: 700;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.summary-text {
  color: var(--muted);
  font-size: 11.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.brand-model {
  display: flex;
  flex-direction: column;
  line-height: 1.4;
}

.brand-model .model {
  font-size: 11px;
  color: var(--muted);
}

.code-pill {
  display: inline-block;
  background: #fdf3c9;
  color: #7a5f00;
  border: 1px solid #ecd987;
  border-radius: 4px;
  padding: 1px 7px;
  font-size: 11px;
  font-weight: 700;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.row-actions {
  display: flex;
  align-items: center;
  gap: 2px;
}

.small {
  font-size: 11.5px;
}

.form-grid-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0 12px;
}

.form-grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 12px;
}

.list-editor {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.list-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
}

.list-row .el-input {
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

.clear-confidence {
  margin-left: 8px;
}

.import-tip {
  margin-bottom: 14px;
}

.upload-icon {
  font-size: 38px;
  color: var(--yellow-deep);
  margin: 20px 0 8px;
}

.import-result {
  margin-top: 16px;
}

.import-errors {
  margin-top: 10px;
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px 12px;
  background: var(--cream);
}

.errors-head {
  font-size: 11.5px;
  font-weight: 800;
  color: var(--muted);
  margin-bottom: 6px;
}

.error-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  font-size: 11.5px;
  color: var(--bad);
  padding: 3px 0;
}

.error-line {
  flex: 0 0 64px;
  color: var(--muted);
}

:deep(.el-upload-dragger) {
  background: var(--cream);
  border-color: var(--line);
}

:deep(.el-upload-dragger:hover) {
  border-color: var(--yellow-deep);
}
</style>
