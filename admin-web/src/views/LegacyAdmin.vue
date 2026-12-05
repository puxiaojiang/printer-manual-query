<template>
  <div class="page">
    <PageHeader
      title="旧后台兼容"
      subtitle="旧 Web 页面与旧看板完全未改动；本页提供只读嵌入入口与旧后台代理配置说明，避免二次维护旧功能。"
    >
      <el-button size="small" :icon="Refresh" :loading="proxyLoading" @click="loadProxy">检测旧后台代理</el-button>
      <el-button v-if="iframeUrl" size="small" type="primary" :icon="Link" @click="openFrame">
        新窗口打开旧看板
      </el-button>
    </PageHeader>

    <div class="notice-card">
      <span class="notice-tag">零改动</span>
      <span class="notice-text">
        本次改造不修改旧项目任何文件：旧 Web 页面、旧 APK、旧接口、旧看板、旧登录与审批流程保持原样继续服务；
        新后台仅通过 FastAPI 代理（需要时）读取旧后台数据。
      </span>
    </div>

    <div class="grid-main-side">
      <div class="card">
        <div class="card-head">
          <h3>旧运行看板</h3>
          <span class="hint">{{ iframeUrl ? '只读嵌入 · 旧看板地址来自 VITE_LEGACY_DASHBOARD_URL' : '未配置嵌入地址' }}</span>
        </div>

        <template v-if="iframeUrl">
          <div class="frame-toolbar">
            <span class="mono frame-url" :title="iframeUrl">{{ iframeUrl }}</span>
            <el-button size="small" :icon="Refresh" @click="reloadFrame">刷新看板</el-button>
          </div>
          <iframe
            :key="frameKey"
            :src="iframeUrl"
            class="legacy-frame"
            title="旧运行看板"
            referrerpolicy="no-referrer"
            sandbox="allow-same-origin allow-scripts allow-forms allow-popups"
          ></iframe>
          <p class="frame-tip">
            若 iframe 显示空白，通常是旧看板返回 X-Frame-Options / CSP 禁止嵌入，或需要旧系统登录态；
            请点击右上角「新窗口打开旧看板」直接跳转原地址（原功能不受影响）。
          </p>
        </template>

        <div v-else class="config-block">
          <div class="config-icon">⚙</div>
          <h4>未配置旧看板嵌入地址</h4>
          <p>
            旧看板 <code>web/dashboard.html</code> 保持原样（约 608 行原生 HTML/JS），本后台不复制其代码。
            如需在后台只读嵌入，请在构建前于 <code>admin-web/.env</code> 配置：
          </p>
          <pre class="code-block">VITE_LEGACY_DASHBOARD_URL=http://127.0.0.1:8080/dashboard</pre>
          <p class="muted small">
            该变量在 <b>Vite 构建时</b> 注入，修改后需重新执行 <code>pnpm build</code>（或重启 dev server）；
            地址按现场旧服务实际地址填写（支持内网 IP / 反代域名）。
          </p>
          <div class="config-actions">
            <el-button type="primary" size="small" @click="loadProxy">检测旧后台代理是否可用</el-button>
          </div>
        </div>
      </div>

      <div class="right-col">
        <div class="card">
          <div class="card-head">
            <h3>旧后台代理状态</h3>
            <span v-if="proxyLoading" class="hint">检测中…</span>
            <span v-else-if="proxyError" class="hint text-warn">不可用</span>
            <span v-else class="hint text-ok">可用</span>
          </div>

          <div v-if="proxyLoading" v-loading="true" class="proxy-loading"></div>

          <template v-else-if="proxyError">
            <el-alert
              :title="proxyError"
              type="warning"
              :closable="false"
              show-icon
              class="proxy-alert"
            />
            <p class="config-hint">
              旧后台代理依赖后端环境变量 <code>LEGACY_ADMIN_USERNAME</code> /
              <code>LEGACY_ADMIN_PASSWORD</code>。
            </p>
            <pre class="code-block small">LEGACY_ADMIN_USERNAME=旧系统管理员账号
LEGACY_ADMIN_PASSWORD=对应密码</pre>
            <p class="muted small">
              未配置时代理接口返回 503（dependency_unavailable），不影响新后台其他功能；
              配置后重启后端即可通过 <code>/api/v1/admin/legacy/*</code> 读取旧后台数据。
            </p>
          </template>

          <template v-else>
            <div class="proxy-ok">
              <span class="ok-dot"></span>
              <span>旧后台代理调用成功（GET /legacy/dashboard）</span>
            </div>
            <JsonBlock
              v-if="proxyData"
              :value="proxyData"
              title="旧 /api/dashboard 返回（只读）"
              max-height="240px"
            />
          </template>
        </div>

        <div class="card">
          <div class="card-head">
            <h3>兼容代理接口</h3>
            <span class="hint">docs/02 §6.7</span>
          </div>
          <div class="api-list">
            <div v-for="item in legacyApis" :key="item.path" class="api-row">
              <span class="api-method">{{ item.method }}</span>
              <span class="mono api-path">{{ item.path }}</span>
              <span class="api-desc">{{ item.desc }}</span>
            </div>
          </div>
          <p class="muted small api-tip">
            代理由后端以服务账号登录旧系统后转发，返回结构与旧接口保持一致；新后台只读使用，不写旧库。
          </p>
        </div>
      </div>
    </div>

    <div class="card guide-card">
      <div class="card-head"><h3>旧后台功能对照</h3><span class="hint">保留原有功能入口</span></div>
      <el-table :data="legacyFeatures" size="small">
        <el-table-column prop="feature" label="旧功能" width="180" />
        <el-table-column prop="where" label="当前使用位置" width="260" />
        <el-table-column prop="note" label="说明" min-width="300" />
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Link, Refresh } from '@element-plus/icons-vue'
import PageHeader from '@/components/PageHeader.vue'
import JsonBlock from '@/components/JsonBlock.vue'
import { legacyApi } from '@/api/legacy'

const iframeUrl = String(import.meta.env.VITE_LEGACY_DASHBOARD_URL || '').trim()
const frameKey = ref(0)
const proxyLoading = ref(false)
const proxyError = ref('')
const proxyData = ref(null)

const legacyApis = [
  { method: 'GET', path: '/legacy/users', desc: '旧后台用户列表' },
  { method: 'POST', path: '/legacy/user/status', desc: '启用 / 禁用用户' },
  { method: 'POST', path: '/legacy/user/delete', desc: '删除用户' },
  { method: 'GET', path: '/legacy/announcements', desc: '公告列表' },
  { method: 'POST', path: '/legacy/announcement', desc: '发布公告' },
  { method: 'GET', path: '/legacy/activity', desc: '旧客户端活跃统计' },
  { method: 'GET', path: '/legacy/manual-requests', desc: '手册需求申请' },
  { method: 'GET', path: '/legacy/dashboard', desc: '旧运行看板数据（只读）' },
]

const legacyFeatures = [
  { feature: '用户管理', where: '旧后台 web/ 页面（未改动）', note: '新后台通过 /legacy/* 代理按需查看；旧账号体系不变' },
  { feature: '审批 / 公告', where: '旧 Web 内嵌抽屉（未改动）', note: '旧流程保持原样；代理接口返回结构与旧接口一致' },
  { feature: '旧运行看板', where: '本页 iframe / 新窗口', note: '沿用旧看板配色与信息层级，新面板不再重复展示旧口径数据' },
  { feature: '旧 Web / 旧 APK', where: '原 URL 与旧接口', note: '全部保持原样，不经过新后端，不受本次改造影响' },
]

function reloadFrame() {
  frameKey.value += 1
}

function openFrame() {
  if (!iframeUrl) return
  window.open(iframeUrl, '_blank', 'noopener')
}

async function loadProxy() {
  if (proxyLoading.value) return
  proxyLoading.value = true
  proxyError.value = ''
  proxyData.value = null
  try {
    const data = await legacyApi.dashboard({ silent: true })
    proxyData.value = data
    ElMessage.success('旧后台代理调用成功')
  } catch (err) {
    proxyError.value = (err && err.message) || '旧后台代理不可用'
  } finally {
    proxyLoading.value = false
  }
}

onMounted(loadProxy)
</script>

<style scoped>
.notice-card {
  display: flex;
  align-items: center;
  gap: 10px;
  background: #fdf7e2;
  border: 1px solid #e6cf7d;
  border-left: 4px solid var(--yellow-deep);
  border-radius: 8px;
  padding: 10px 14px;
  margin-bottom: 14px;
}

.notice-tag {
  flex: 0 0 auto;
  background: var(--ink);
  color: var(--yellow);
  border-radius: 4px;
  padding: 3px 8px;
  font-size: 10.5px;
  font-weight: 800;
  letter-spacing: 0.5px;
}

.notice-text {
  font-size: 11.5px;
  color: #7a5f00;
  line-height: 1.6;
}

.grid-main-side {
  margin-bottom: 14px;
}

.frame-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  flex-wrap: wrap;
}

.frame-url {
  flex: 1 1 320px;
  min-width: 0;
  font-size: 10.5px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  background: var(--cream);
  border: 1px solid var(--line);
  border-radius: 5px;
  padding: 5px 9px;
}

.legacy-frame {
  width: 100%;
  height: calc(100vh - 300px);
  min-height: 480px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: #fff;
}

.frame-tip {
  margin: 10px 0 0;
  font-size: 10.5px;
  color: var(--muted);
  line-height: 1.65;
}

.config-block {
  padding: 10px 4px 4px;
}

.config-icon {
  width: 42px;
  height: 42px;
  border-radius: 50%;
  background: var(--cream-2);
  color: var(--yellow-deep);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  margin-bottom: 10px;
}

.config-block h4 {
  margin: 0 0 8px;
  font-size: 14px;
  font-weight: 800;
}

.config-block p {
  margin: 0 0 10px;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.7;
}

.config-block code,
.config-hint code,
.muted code {
  background: var(--cream-2);
  border-radius: 3px;
  padding: 0 4px;
  font-size: 10.5px;
  color: var(--ink);
}

.code-block {
  background: var(--ink);
  color: #f1e8cf;
  border-radius: 7px;
  padding: 10px 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-all;
  margin: 0 0 10px;
}

.code-block.small {
  font-size: 10.5px;
}

.config-actions {
  margin-top: 4px;
}

.right-col {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}

.proxy-loading {
  height: 90px;
}

.proxy-alert {
  margin-bottom: 10px;
}

.config-hint {
  margin: 0 0 8px;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.65;
}

.proxy-ok {
  display: flex;
  align-items: center;
  gap: 8px;
  background: #f1f6ec;
  border: 1px solid #d8e5cf;
  color: var(--ok);
  border-radius: 7px;
  padding: 9px 12px;
  font-size: 12px;
  font-weight: 600;
  margin-bottom: 10px;
}

.ok-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--ok);
  box-shadow: 0 0 0 3px rgba(46, 125, 50, 0.15);
}

.api-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.api-row {
  display: grid;
  grid-template-columns: 38px minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px;
  font-size: 10.5px;
  padding: 4px 0;
  border-bottom: 1px dashed #efe7d3;
}

.api-row:last-child {
  border-bottom: none;
}

.api-method {
  font-size: 9px;
  font-weight: 800;
  color: var(--yellow-deep);
  background: #fdf3c9;
  border-radius: 3px;
  padding: 1px 4px;
  text-align: center;
}

.api-path {
  color: var(--ink);
  font-size: 10.5px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.api-desc {
  color: var(--muted);
  white-space: nowrap;
}

.api-tip {
  margin: 10px 0 0;
  line-height: 1.6;
}

.guide-card {
  padding-bottom: 12px;
}

.small {
  font-size: 10.5px;
}
</style>
