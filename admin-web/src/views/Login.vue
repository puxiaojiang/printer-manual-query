<template>
  <div class="login-page">
    <section class="brand-panel">
      <div class="brand-inner">
        <div class="brand-top">
          <div class="logo-mark">印</div>
          <div>
            <h1>印维通</h1>
            <p class="slogan">查询手册数据库 · 管理后台</p>
          </div>
        </div>

        <p class="brand-desc">
          旧看板暖色视觉与信息层级的重实现版本：观测、审核、故障库、离线库、日志、缓存与运行时设置统一入口，
          旧 Web / 旧 APK 不受影响。
        </p>

        <ul class="feature-list">
          <li><span class="num">01</span>实时观测 KPI / 来源分布 / 慢查询 / 在线客户端</li>
          <li><span class="num">02</span>AI 兜底结果人工审核，通过后写入正式库并失效缓存</li>
          <li><span class="num">03</span>离线库版本构建、发布、归档与客户端版本分布</li>
          <li><span class="num">04</span>搜索日志、缓存刷新、慢查询与告警阈值运行时配置</li>
        </ul>

        <div class="brand-foot">
          <span>FastAPI · PostgreSQL · Redis</span>
          <span>v2.0.0 · 契约 2026-12-01</span>
        </div>
      </div>
    </section>

    <section class="form-panel">
      <div class="login-card">
        <div class="card-head">
          <span class="eyebrow">ADMIN CONSOLE</span>
          <h2>管理员登录</h2>
          <p class="sub">
            登录态由后端签发 HttpOnly Cookie 维持（默认 8 小时），审核 / 发布 / 设置等敏感操作仅管理员可用。
          </p>
        </div>

        <el-form :model="form" label-position="top" @submit.prevent="submit">
          <el-form-item label="用户名">
            <el-input
              v-model="form.username"
              size="large"
              placeholder="请输入管理员用户名"
              :prefix-icon="User"
              autocomplete="username"
              @keyup.enter="submit"
            />
          </el-form-item>
          <el-form-item label="密码">
            <el-input
              v-model="form.password"
              size="large"
              type="password"
              show-password
              placeholder="请输入密码"
              :prefix-icon="Lock"
              autocomplete="current-password"
              @keyup.enter="submit"
            />
          </el-form-item>

          <div v-if="errorMessage" class="login-error">
            <el-icon><WarningFilled /></el-icon>
            <span>{{ errorMessage }}</span>
          </div>

          <el-button
            type="primary"
            size="large"
            class="login-btn"
            :loading="loading"
            native-type="submit"
            @click="submit"
          >
            {{ loading ? '正在登录…' : '登 录' }}
          </el-button>
        </el-form>

        <div v-if="showDemoTip" class="demo-tip">
          <div class="demo-head">
            <span class="demo-tag">{{ appStore.mockEnabled ? '演示模式' : '本机演示' }}</span>
            <span class="demo-account">admin / admin123</span>
            <el-button link type="primary" size="small" @click="fillDemo">填入</el-button>
          </div>
          <p>
            后端未启动时可使用演示账号浏览全部页面；接口失败会自动降级为内置演示数据，并在页面顶部标注「演示数据」。
          </p>
          <div v-if="isLocalhost" class="demo-head dev-account-row">
            <span class="demo-tag dev">本地联调</span>
            <span class="demo-account">admin / Admin-123456</span>
            <el-button link type="primary" size="small" @click="fillDevAccount">填入</el-button>
          </div>
          <p v-if="isLocalhost" class="dev-tip">
            后端本地开发脚本 <code>backend/run_dev.ps1</code> 的默认管理员账号（sqlite 演示数据，仅本机使用）。
          </p>
        </div>

        <div class="login-meta">
          <span>接口前缀：{{ apiBaseUrl }}</span>
          <span v-if="appStore.mockEnabled" class="text-warn">当前为演示数据</span>
          <span v-else-if="backendReachable === false" class="text-bad">后端未连接</span>
          <span v-else>密码错误会返回中文提示</span>
        </div>
      </div>

      <p class="page-foot">
        旧 Web / 旧 APK 继续使用原有接口与页面，本次改造不修改原项目任何文件。
      </p>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { User, Lock, WarningFilled } from '@element-plus/icons-vue'
import { authApi, systemApi } from '@/api/auth'
import { apiBase } from '@/api/client'
import { useAppStore } from '@/stores/app'
import { normalizeUser } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const appStore = useAppStore()

const form = reactive({ username: '', password: '' })
const loading = ref(false)
const errorMessage = ref('')
const backendReachable = ref(null)
const apiBaseUrl = apiBase()
const isLocalhost = ['localhost', '127.0.0.1', '::1', '[::1]'].includes(
  typeof window !== 'undefined' ? window.location.hostname : '',
)
const showDemoTip = computed(() => isLocalhost || appStore.mockEnabled)

onMounted(async () => {
  if (appStore.mockEnabled) {
    backendReachable.value = false
    return
  }
  try {
    await systemApi.health({ timeout: 4000 })
    backendReachable.value = true
  } catch (err) {
    // 401/403 说明后端已启动（只是 /admin/health 需要登录态），仍视为可达
    backendReachable.value = Boolean(err && (err.status === 401 || err.status === 403))
  }
})

function fillDemo() {
  form.username = 'admin'
  form.password = 'admin123'
  errorMessage.value = ''
}

function fillDevAccount() {
  form.username = 'admin'
  form.password = 'Admin-123456'
  errorMessage.value = ''
}

function safeRedirect() {
  const target = route.query.redirect
  if (typeof target === 'string' && target.startsWith('/') && !target.startsWith('//')) {
    return target
  }
  return '/'
}

async function submit() {
  if (loading.value) return
  errorMessage.value = ''
  const username = String(form.username || '').trim()
  const password = String(form.password || '')
  if (!username) {
    errorMessage.value = '请输入用户名'
    return
  }
  if (!password) {
    errorMessage.value = '请输入密码'
    return
  }

  loading.value = true
  try {
    const res = await authApi.login(username, password)
    let user = (res && (res.user || (res.data && res.data.user))) || null
    if (!user) {
      try {
        const me = await authApi.me()
        user = me && (me.user || (me.data && me.data.user))
      } catch (err) {
        user = null
      }
    }
    if (!user) {
      // 演示模式 / 兼容：登录成功但未返回用户信息时，使用表单用户名
      user = normalizeUser({ username, display_name: username, role: 'admin' })
    }
    appStore.setUser(user)
    ElMessage.success('登录成功')
    router.replace(safeRedirect())
  } catch (err) {
    errorMessage.value = err && err.message ? err.message : '登录失败，请检查用户名和密码'
    if (backendReachable.value === null && appStore.mockEnabled) {
      backendReachable.value = false
    }
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: grid;
  grid-template-columns: minmax(420px, 46%) minmax(460px, 54%);
  background: var(--cream);
}

/* 左侧品牌区（沿用旧看板深墨 + 黄色） */
.brand-panel {
  background: var(--ink);
  color: #f7f2e4;
  position: relative;
  overflow: hidden;
  display: flex;
  align-items: stretch;
}

.brand-panel::before {
  content: '';
  position: absolute;
  width: 520px;
  height: 520px;
  border-radius: 50%;
  right: -220px;
  top: -180px;
  background: radial-gradient(circle, rgba(240, 196, 0, 0.22), transparent 68%);
  pointer-events: none;
}

.brand-panel::after {
  content: '印';
  position: absolute;
  right: -30px;
  bottom: -120px;
  font-size: 460px;
  font-weight: 900;
  line-height: 1;
  color: rgba(240, 196, 0, 0.06);
  pointer-events: none;
}

.brand-inner {
  position: relative;
  z-index: 1;
  padding: 56px 54px 40px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  width: 100%;
}

.brand-top {
  display: flex;
  align-items: center;
  gap: 14px;
}

.logo-mark {
  width: 58px;
  height: 58px;
  border-radius: 10px;
  background: var(--yellow);
  color: var(--ink);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 32px;
  font-weight: 900;
}

.brand-top h1 {
  margin: 0;
  font-size: 32px;
  letter-spacing: 3px;
  font-weight: 800;
}

.slogan {
  margin: 6px 0 0;
  color: var(--yellow);
  font-size: 13px;
  letter-spacing: 1.6px;
}

.brand-desc {
  margin: 34px 0 0;
  max-width: 500px;
  font-size: 13px;
  line-height: 1.9;
  color: #cdc4ae;
}

.feature-list {
  list-style: none;
  padding: 0;
  margin: 30px 0 0;
  max-width: 520px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.feature-list li {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  font-size: 12.5px;
  color: #e6dfcc;
  line-height: 1.6;
}

.feature-list .num {
  flex: 0 0 auto;
  color: var(--yellow);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  font-weight: 700;
  border: 1px solid rgba(240, 196, 0, 0.4);
  border-radius: 4px;
  padding: 1px 5px;
  margin-top: 2px;
}

.brand-foot {
  margin-top: 52px;
  display: flex;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 11px;
  color: #8d846c;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  padding-top: 16px;
}

/* 右侧登录表单 */
.form-panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 42px 32px;
  background:
    radial-gradient(circle at 92% 8%, rgba(240, 196, 0, 0.12), transparent 42%),
    var(--cream);
}

.login-card {
  width: 100%;
  max-width: 428px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 14px;
  box-shadow: 0 18px 50px rgba(23, 20, 14, 0.12);
  padding: 32px 32px 24px;
}

.eyebrow {
  font-size: 10.5px;
  letter-spacing: 2px;
  color: var(--yellow-deep);
  font-weight: 800;
}

.card-head h2 {
  margin: 8px 0 0;
  font-size: 23px;
  font-weight: 800;
  letter-spacing: 0.5px;
}

.card-head .sub {
  margin: 9px 0 22px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}

.login-error {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  background: #fdf0ee;
  border: 1px solid #f0cbc5;
  color: var(--bad);
  border-radius: 8px;
  padding: 9px 12px;
  font-size: 12px;
  line-height: 1.5;
  margin-bottom: 14px;
}

.login-btn {
  width: 100%;
  height: 44px;
  font-size: 15px;
  font-weight: 800;
  letter-spacing: 4px;
  margin-top: 4px;
}

.demo-tip {
  margin-top: 18px;
  background: #fdf7e2;
  border: 1px dashed #e6cf7d;
  border-radius: 8px;
  padding: 11px 13px;
}

.demo-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.dev-account-row {
  margin-top: 9px;
  padding-top: 9px;
  border-top: 1px dashed #e6cf7d;
}

.demo-tag.dev {
  background: var(--yellow-deep);
  color: #fff;
}

.dev-tip {
  margin: 6px 0 0 !important;
  font-size: 10.5px !important;
}

.dev-tip code {
  background: var(--cream-2);
  border-radius: 3px;
  padding: 0 4px;
  font-size: 10px;
}

.demo-tag {
  background: var(--ink);
  color: var(--yellow);
  border-radius: 3px;
  font-size: 10px;
  font-weight: 800;
  padding: 2px 6px;
  letter-spacing: 0.5px;
}

.demo-account {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  color: #7a5f00;
  font-weight: 700;
}

.demo-tip p {
  margin: 7px 0 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.6;
}

.login-meta {
  margin-top: 20px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
  display: flex;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 10.5px;
  color: var(--muted);
}

.login-meta .mono {
  font-size: 10.5px;
}

.page-foot {
  margin: 22px 0 0;
  max-width: 430px;
  text-align: center;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.7;
}

@media (max-width: 980px) {
  .login-page {
    grid-template-columns: 1fr;
  }

  .brand-panel {
    display: none;
  }

  .form-panel {
    padding: 28px 18px;
  }
}
</style>
