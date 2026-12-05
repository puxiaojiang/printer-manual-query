<template>
  <div class="page">
    <PageHeader
      title="离线库版本"
      subtitle="故障库快照 → 分块 manifest（HMAC 签名）→ 客户端增量同步；发布/归档会影响客户端更新提示与版本分布。"
    >
      <el-button size="small" :icon="Refresh" :loading="loading" @click="refreshAll">刷新</el-button>
      <el-button size="small" type="primary" :icon="Plus" @click="openBuild">构建新版本</el-button>
    </PageHeader>

    <div class="grid-kpi stats-row">
      <StatCard label="在线客户端" :value="stats.online_clients" unit="台" accent="ok" :hint="`判定窗口 ${stats.window_minutes} 分钟`" />
      <StatCard label="客户端总数" :value="stats.total_devices" unit="台" accent="ink" sub="上报过版本信息的设备" />
      <StatCard label="最新发布版本" :value="latestPublished ? latestPublished.version : '—'" accent="yellow" :sub="latestPublished ? formatDateTime(latestPublished.published_at) : '暂无已发布版本'" />
      <StatCard label="草稿版本" :value="draftCount" unit="个" accent="warn" sub="构建后需发布才生效" />
    </div>

    <!-- 版本列表 -->
    <div class="card table-card">
      <div class="card-head">
        <h3>版本列表</h3>
        <span class="hint">共 {{ versions.length }} 个版本 · draft/published/archived</span>
      </div>
      <el-table v-loading="loading" :data="versions" size="small" row-key="id">
        <el-table-column label="版本" width="112">
          <template #default="{ row }">
            <span class="version-text mono">{{ row.version }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="86" align="center">
          <template #default="{ row }"><StatusTag :status="row.status" /></template>
        </el-table-column>
        <el-table-column label="基础版本" width="108">
          <template #default="{ row }">
            <span class="mono small">{{ row.base_version || '全量' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="故障卡" width="76" align="right">
          <template #default="{ row }">{{ formatNumber(row.card_count) }}</template>
        </el-table-column>
        <el-table-column label="变更（增/改/删）" width="122">
          <template #default="{ row }">
            <span class="text-ok">+{{ row.adds }}</span>
            <span class="muted"> / </span>
            <span class="text-warn">~{{ row.updates }}</span>
            <span class="muted"> / </span>
            <span class="text-bad">-{{ row.deletes }}</span>
          </template>
        </el-table-column>
        <el-table-column label="分块 / 大小" width="108">
          <template #default="{ row }">
            {{ row.chunk_count }} 块 · {{ formatBytes(row.size_bytes) }}
          </template>
        </el-table-column>
        <el-table-column label="创建 / 发布" width="148">
          <template #default="{ row }">
            <div class="time-cell">
              <span>建 {{ formatDateTime(row.created_at) }}</span>
              <span class="muted">发 {{ row.published_at ? formatDateTime(row.published_at) : '—' }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="发布说明" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">{{ row.notes || '—' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-button link type="primary" size="small" @click="openManifest(row)">manifest</el-button>
              <el-button
                v-if="row.status === 'draft'"
                link
                type="success"
                size="small"
                @click="publishVersion(row)"
              >
                发布
              </el-button>
              <el-button
                v-if="row.status !== 'archived'"
                link
                type="danger"
                size="small"
                @click="archiveVersion(row)"
              >
                归档
              </el-button>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无离线库版本，点击右上角构建新版本" :image-size="76" />
        </template>
      </el-table>
    </div>

    <!-- 客户端分布 -->
    <div class="grid-2 section-gap">
      <div class="card">
        <div class="card-head">
          <h3>APP 版本分布</h3>
          <span class="hint">设备数</span>
        </div>
        <StackedBar :items="appVersionItems" empty-text="暂无 APP 版本上报" />
      </div>
      <div class="card">
        <div class="card-head">
          <h3>离线库版本分布</h3>
          <span class="hint">离线包版本上报</span>
        </div>
        <StackedBar :items="offlineVersionItems" empty-text="暂无离线库版本上报" />
      </div>
    </div>

    <!-- 设备明细 -->
    <div class="card table-card section-gap">
      <div class="card-head">
        <h3>客户端版本明细</h3>
        <span class="hint">共 {{ clients.length }} 台设备 · 在线判定 {{ stats.window_minutes }} 分钟</span>
      </div>
      <div class="toolbar client-toolbar">
        <el-select v-model="clientFilters.offline_version" size="small" clearable placeholder="离线库版本" style="width: 160px">
          <el-option
            v-for="item in versionOptions"
            :key="item"
            :label="item"
            :value="item"
          />
        </el-select>
        <el-select v-model="clientFilters.app_version" size="small" clearable placeholder="APP 版本" style="width: 140px">
          <el-option
            v-for="item in appVersionOptions"
            :key="item"
            :label="item"
            :value="item"
          />
        </el-select>
        <el-checkbox v-model="clientFilters.online_only" size="small">仅在线客户端</el-checkbox>
        <el-button size="small" type="primary" :icon="Search" :loading="clientsLoading" @click="loadClients">
          查询
        </el-button>
        <el-button size="small" @click="resetClientFilters">重置</el-button>
      </div>

      <el-table v-loading="clientsLoading" :data="pagedClients" size="small" row-key="device_id">
        <el-table-column label="设备 ID" min-width="150">
          <template #default="{ row }">
            <span class="mono small device-id" :title="row.device_id">{{ row.device_id || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="用户" width="72">
          <template #default="{ row }">{{ row.username || '—' }}</template>
        </el-table-column>
        <el-table-column prop="app_version" label="APP 版本" width="88" />
        <el-table-column label="离线库版本" width="112">
          <template #default="{ row }">
            <span class="mono small">{{ row.offline_version || '未上报' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="platform" label="平台" width="74" />
        <el-table-column prop="channel" label="渠道" width="82" />
        <el-table-column label="最后在线" width="140">
          <template #default="{ row }">{{ formatDateTime(row.last_seen) }}</template>
        </el-table-column>
        <el-table-column prop="last_ip" label="IP" width="108" />
        <el-table-column label="上报次数" width="78" align="right">
          <template #default="{ row }">{{ formatNumber(row.report_count) }}</template>
        </el-table-column>
        <el-table-column label="最近错误" min-width="120" show-overflow-tooltip>
          <template #default="{ row }">
            <span :class="row.last_error ? 'text-bad' : 'muted'">{{ row.last_error || '—' }}</span>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无客户端上报数据" :image-size="70" />
        </template>
      </el-table>

      <el-pagination
        v-model:current-page="clientPage"
        v-model:page-size="clientPageSize"
        :total="clients.length"
        :page-sizes="[10, 20, 50]"
        background
        layout="total, sizes, prev, pager, next"
      />
    </div>

    <!-- 构建设置 -->
    <el-dialog v-model="buildDialog.visible" title="构建离线库新版本" width="560px">
      <el-alert
        title="构建会基于当前已发布故障卡生成快照/增量 diff，并生成分块 manifest + HMAC 签名；发布后客户端下次检查更新即可下载。"
        type="info"
        :closable="false"
        show-icon
        class="build-tip"
      />
      <el-form label-position="top">
        <el-form-item label="基础版本（增量对比基线）">
          <el-select v-model="buildDialog.base_version" clearable placeholder="留空 = 全量构建" style="width: 100%">
            <el-option
              v-for="item in publishedVersions"
              :key="item.version"
              :label="`${item.version}（${formatNumber(item.card_count)} 张卡）`"
              :value="item.version"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="发布说明">
          <el-input
            v-model="buildDialog.notes"
            type="textarea"
            :rows="3"
            maxlength="300"
            show-word-limit
            placeholder="例如：新增今日审核通过 16 条 AI 记录 + 3 条人工补录"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="buildDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="building" @click="submitBuild">开始构建</el-button>
      </template>
    </el-dialog>

    <!-- manifest 查看 -->
    <el-dialog v-model="manifestDialog.visible" title="离线包 Manifest" width="820px" top="5vh">
      <div v-loading="manifestLoading" class="manifest-body">
        <template v-if="manifest">
          <div class="manifest-head">
            <div class="manifest-version">
              <span class="mono strong">{{ manifest.version }}</span>
              <StatusTag v-if="manifestVersion" :status="manifestVersion.status" />
            </div>
            <span class="muted small">基于 {{ manifest.base_version || '全量' }} 构建</span>
          </div>

          <div class="manifest-kpis">
            <div class="manifest-kpi"><span>故障卡</span><b>{{ formatNumber(manifest.card_count) }}</b></div>
            <div class="manifest-kpi"><span>新增</span><b class="text-ok">+{{ manifest.adds }}</b></div>
            <div class="manifest-kpi"><span>更新</span><b class="text-warn">~{{ manifest.updates }}</b></div>
            <div class="manifest-kpi"><span>删除</span><b class="text-bad">-{{ manifest.deletes }}</b></div>
            <div class="manifest-kpi"><span>分块</span><b>{{ manifest.chunk_count }}</b></div>
          </div>

          <div class="signature-row">
            <span class="muted small">签名（HMAC-SHA256）</span>
            <span class="mono signature-text">{{ manifest.signature || '—' }}</span>
          </div>

          <div class="chunk-title">分块清单（{{ manifest.chunks.length }}）</div>
          <el-table :data="manifest.chunks" size="small" max-height="280">
            <el-table-column prop="seq" label="序号" width="70" align="center" />
            <el-table-column label="MD5" min-width="220">
              <template #default="{ row }"><span class="mono tiny">{{ row.md5 }}</span></template>
            </el-table-column>
            <el-table-column label="SHA256" min-width="260">
              <template #default="{ row }"><span class="mono tiny">{{ truncateMiddle(row.sha256, 32) }}</span></template>
            </el-table-column>
            <el-table-column label="大小" width="100" align="right">
              <template #default="{ row }">{{ formatBytes(row.size_bytes) }}</template>
            </el-table-column>
          </el-table>

          <div class="json-toggle">
            <el-button link type="primary" size="small" @click="showManifestJson = !showManifestJson">
              {{ showManifestJson ? '收起' : '查看' }}完整 manifest JSON
            </el-button>
          </div>
          <JsonBlock v-if="showManifestJson" :value="manifest.raw" title="manifest" max-height="260px" />
        </template>
        <EmptyState
          v-else-if="!manifestLoading"
          title="manifest 加载失败"
          :description="manifestError || '该版本可能尚未生成 manifest'"
          icon="WarningFilled"
        />
      </div>
      <template #footer>
        <el-button @click="manifestDialog.visible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh, Search } from '@element-plus/icons-vue'
import PageHeader from '@/components/PageHeader.vue'
import StatCard from '@/components/StatCard.vue'
import StatusTag from '@/components/StatusTag.vue'
import StackedBar from '@/components/StackedBar.vue'
import JsonBlock from '@/components/JsonBlock.vue'
import EmptyState from '@/components/EmptyState.vue'
import { offlineApi } from '@/api/offline'
import {
  normalizeClient,
  normalizeManifest,
  normalizeOfflineStats,
  normalizeOfflineVersion,
  normalizePaged,
} from '@/utils/normalize'
import { formatBytes, formatDateTime, formatNumber } from '@/utils/format'

const loading = ref(false)
const versions = ref([])
const stats = ref({
  online_clients: 0,
  total_devices: 0,
  window_minutes: 10,
  app_versions: [],
  offline_versions: [],
})

const clients = ref([])
const clientsLoading = ref(false)
const clientFilters = reactive({ offline_version: '', app_version: '', online_only: false })
const clientPage = ref(1)
const clientPageSize = ref(10)

const buildDialog = reactive({ visible: false, base_version: '', notes: '' })
const building = ref(false)

const manifestDialog = reactive({ visible: false })
const manifestVersion = ref(null)
const manifest = ref(null)
const manifestLoading = ref(false)
const manifestError = ref('')
const showManifestJson = ref(false)

const publishedVersions = computed(() => versions.value.filter((item) => item.status === 'published'))
const latestPublished = computed(() => {
  if (!publishedVersions.value.length) return null
  return publishedVersions.value
    .slice()
    .sort((a, b) => Date.parse(b.published_at || b.created_at) - Date.parse(a.published_at || a.created_at))[0]
})
const draftCount = computed(() => versions.value.filter((item) => item.status === 'draft').length)

const appVersionItems = computed(() =>
  stats.value.app_versions.map((item, index) => ({
    label: item.version || '未知',
    value: item.count,
    color: ['#17140e', '#c9a227', '#f0c400', '#2f7d32', '#b26a00', '#6e6248'][index % 6],
  })),
)
const offlineVersionItems = computed(() =>
  stats.value.offline_versions.map((item, index) => ({
    label: item.version || '未上报',
    value: item.count,
    color: ['#17140e', '#c9a227', '#f0c400', '#2f7d32', '#b26a00', '#6e6248'][index % 6],
  })),
)
const versionOptions = computed(() =>
  Array.from(
    new Set([
      ...versions.value.map((item) => item.version),
      ...stats.value.offline_versions.map((item) => item.version),
    ].filter(Boolean)),
  ),
)
const appVersionOptions = computed(() =>
  Array.from(
    new Set([
      ...stats.value.app_versions.map((item) => item.version),
      ...clients.value.map((item) => item.app_version),
    ].filter(Boolean)),
  ),
)

const pagedClients = computed(() => {
  const start = (clientPage.value - 1) * clientPageSize.value
  return clients.value.slice(start, start + clientPageSize.value)
})

function truncateMiddle(text, max = 32) {
  const value = String(text || '')
  if (value.length <= max) return value
  return `${value.slice(0, max / 2)}…${value.slice(-max / 2)}`
}

async function loadVersions() {
  loading.value = true
  try {
    const data = await offlineApi.versions()
    const paged = normalizePaged(data, normalizeOfflineVersion)
    versions.value = paged.items
  } catch (err) {
    versions.value = []
  } finally {
    loading.value = false
  }
}

async function loadStats() {
  try {
    const data = await offlineApi.stats({ silent: true })
    stats.value = normalizeOfflineStats(data)
  } catch (err) {
    /* 统计失败不阻塞版本列表 */
  }
}

async function loadClients() {
  clientsLoading.value = true
  try {
    const data = await offlineApi.clients({
      offline_version: clientFilters.offline_version || '',
      app_version: clientFilters.app_version || '',
      online_only: clientFilters.online_only ? true : '',
    })
    const paged = normalizePaged(data, normalizeClient)
    clients.value = paged.items
    clientPage.value = 1
  } catch (err) {
    clients.value = []
  } finally {
    clientsLoading.value = false
  }
}

async function refreshAll() {
  await Promise.all([loadVersions(), loadStats(), loadClients()])
}

function resetClientFilters() {
  clientFilters.offline_version = ''
  clientFilters.app_version = ''
  clientFilters.online_only = false
  loadClients()
}

function openBuild() {
  buildDialog.base_version = latestPublished.value ? latestPublished.value.version : ''
  buildDialog.notes = ''
  buildDialog.visible = true
}

async function submitBuild() {
  if (building.value) return
  building.value = true
  try {
    const data = await offlineApi.build({
      base_version: buildDialog.base_version || null,
      notes: buildDialog.notes.trim(),
    })
    const version = data && (data.version || (data.data && data.data.version))
    const versionText = version && version.version ? version.version : ''
    ElMessage.success(`草稿版本${versionText ? ` ${versionText}` : ''}已构建，确认 manifest 后即可发布`)
    buildDialog.visible = false
    await refreshAll()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  } finally {
    building.value = false
  }
}

async function publishVersion(row) {
  try {
    await ElMessageBox.confirm(
      `确认发布版本 ${row.version}？发布后成为 latest 版本，客户端下次检查更新将提示升级；旧发布版本会自动归档。`,
      '发布离线库版本',
      { confirmButtonText: '确认发布', cancelButtonText: '取消', type: 'warning' },
    )
  } catch (err) {
    return
  }
  try {
    await offlineApi.publish(row.id)
    ElMessage.success(`版本 ${row.version} 已发布为最新版本`)
    await refreshAll()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  }
}

async function archiveVersion(row) {
  try {
    await ElMessageBox.confirm(
      `确认归档版本 ${row.version}？归档后客户端不再提示该版本（已下载的离线库不受影响）。`,
      '归档离线库版本',
      { confirmButtonText: '确认归档', cancelButtonText: '取消', type: 'warning' },
    )
  } catch (err) {
    return
  }
  try {
    await offlineApi.archive(row.id)
    ElMessage.success(`版本 ${row.version} 已归档`)
    await refreshAll()
  } catch (err) {
    /* 错误提示已由 API client 统一处理 */
  }
}

async function openManifest(row) {
  manifestDialog.visible = true
  manifestVersion.value = row
  manifest.value = null
  manifestError.value = ''
  showManifestJson.value = false
  manifestLoading.value = true
  try {
    const data = await offlineApi.manifest(row.id, { silent: true })
    manifest.value = normalizeManifest(data)
  } catch (err) {
    manifestError.value = (err && err.message) || '加载失败'
  } finally {
    manifestLoading.value = false
  }
}

onMounted(refreshAll)
</script>

<style scoped>
.stats-row {
  margin-bottom: 14px;
}

.table-card {
  padding: 14px 14px 10px;
  margin-bottom: 14px;
}

.section-gap {
  margin-bottom: 14px;
}

.version-text {
  font-weight: 700;
  font-size: 12.5px;
  color: var(--ink);
}

.time-cell {
  display: flex;
  flex-direction: column;
  line-height: 1.45;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.small {
  font-size: 11.5px;
}

.tiny {
  font-size: 10.5px;
}

.row-actions {
  display: flex;
  align-items: center;
  gap: 2px;
}

.client-toolbar {
  margin-bottom: 12px;
  padding-bottom: 12px;
  border-bottom: 1px dashed var(--line);
}

.device-id {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
}

.build-tip {
  margin-bottom: 14px;
}

.manifest-body {
  min-height: 160px;
}

.manifest-head {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}

.manifest-version {
  display: flex;
  align-items: center;
  gap: 8px;
}

.manifest-version .mono {
  font-size: 16px;
  font-weight: 800;
}

.manifest-kpis {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
  margin-bottom: 12px;
}

.manifest-kpi {
  background: var(--cream);
  border: 1px solid var(--line);
  border-radius: 7px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 10.5px;
  color: var(--muted);
}

.manifest-kpi b {
  font-size: 15px;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.signature-row {
  display: flex;
  flex-direction: column;
  gap: 3px;
  background: #fbf8ef;
  border: 1px solid var(--line);
  border-radius: 7px;
  padding: 8px 11px;
  margin-bottom: 14px;
}

.signature-text {
  font-size: 10.5px;
  color: var(--muted);
  word-break: break-all;
}

.chunk-title {
  font-size: 12px;
  font-weight: 800;
  color: var(--ink);
  margin-bottom: 8px;
}

.json-toggle {
  margin-top: 10px;
}

@media (max-width: 1180px) {
  .manifest-kpis {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
</style>
