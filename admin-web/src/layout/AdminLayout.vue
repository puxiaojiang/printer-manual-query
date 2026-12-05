<template>
  <div class="admin-shell">
    <aside class="admin-aside">
      <div class="brand">
        <div class="brand-logo">印</div>
        <div class="brand-text">
          <h1>印维通</h1>
          <p>查询手册数据库 · 管理后台</p>
        </div>
      </div>

      <nav class="nav-scroll">
        <div v-for="group in menuGroups" :key="group.title" class="nav-group">
          <div class="nav-group-title">{{ group.title }}</div>
          <router-link
            v-for="item in group.items"
            :key="item.path"
            :to="item.path"
            class="nav-item"
            :class="{ active: isActive(item.path) }"
          >
            <el-icon :size="16"><component :is="item.icon" /></el-icon>
            <span class="nav-label">{{ item.label }}</span>
          </router-link>
        </div>
      </nav>

      <div class="aside-foot">
        <div class="foot-line"><span class="env-dot"></span>{{ modeLabel }}</div>
        <div class="foot-line muted">v2.0.0 · 契约 2026-12-01</div>
      </div>
    </aside>

    <div class="admin-main">
      <header class="admin-topbar">
        <div class="topbar-left">
          <span class="page-title">{{ currentTitle }}</span>
          <span class="page-sub">/ 管理后台</span>
        </div>
        <div class="topbar-right">
          <span class="status-pill" :class="statusClass" :title="statusTitle">
            <i class="dot"></i>
            <span>{{ statusText }}</span>
          </span>
          <span v-if="appStore.mockEnabled" class="demo-chip">演示数据</span>
          <span class="clock">{{ clockText }}</span>
          <el-dropdown trigger="click" @command="onCommand">
            <span class="admin-chip">
              <span class="avatar">{{ avatarText }}</span>
              <span class="who">
                <b>{{ appStore.displayName }}</b>
                <small>{{ roleLabel }}</small>
              </span>
              <el-icon :size="12"><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item disabled>账号：{{ appStore.username || '—' }}</el-dropdown-item>
                <el-dropdown-item command="reload">刷新页面</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <main class="admin-content">
        <MockBanner />
        <router-view v-slot="{ Component }">
          <component :is="Component" />
        </router-view>
      </main>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import MockBanner from '@/components/MockBanner.vue'
import { useAppStore } from '@/stores/app'
import { authApi, systemApi } from '@/api/auth'
import { normalizeHealth } from '@/utils/normalize'

const appStore = useAppStore()
const route = useRoute()
const router = useRouter()

const menuGroups = [
  {
    title: '运行观测',
    items: [{ path: '/', label: '观测面板', icon: 'Odometer' }],
  },
  {
    title: '内容与审核',
    items: [
      { path: '/ai-review', label: 'AI 兜底审核', icon: 'Checked' },
      { path: '/fault-cards', label: '故障库', icon: 'Collection' },
    ],
  },
  {
    title: '客户端',
    items: [{ path: '/offline', label: '离线库版本', icon: 'Cellphone' }],
  },
  {
    title: '数据管理',
    items: [
      { path: '/logs', label: '搜索日志', icon: 'Document' },
      { path: '/cache', label: '缓存管理', icon: 'Refresh' },
    ],
  },
  {
    title: '系统',
    items: [
      { path: '/settings', label: '系统设置', icon: 'Setting' },
      { path: '/legacy', label: '旧后台兼容', icon: 'Link' },
    ],
  },
]

const currentTitle = computed(() => (route.meta && route.meta.title) || '管理后台')

function isActive(path) {
  if (path === '/') return route.path === '/' || route.path === ''
  return route.path === path || route.path.startsWith(`${path}/`)
}

const avatarText = computed(() => {
  const name = appStore.displayName || '管'
  return name.slice(0, 1).toUpperCase()
})
const roleLabel = computed(() => (appStore.role === 'viewer' ? '只读管理员' : '超级管理员'))
const modeLabel = computed(() =>
  appStore.mockEnabled ? (appStore.forceMock ? '强制演示模式' : '演示数据模式（后端未连接）') : '生产数据模式',
)

const clockText = ref(formatClock(new Date()))
const backendStatus = ref('unknown') // unknown | ok | degraded | error
const dependencyMap = ref({})
const backendCheckedAt = ref('')
let clockTimer = null
let healthTimer = null

function formatClock(date) {
  const pad = (num) => String(num).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(
    date.getMinutes(),
  )}`
}

const statusClass = computed(() => {
  if (appStore.mockEnabled) return 'mock'
  const status = backendStatus.value
  if (status === 'ok') return 'ok'
  if (status === 'degraded') return 'degraded'
  if (status === 'error') return 'bad'
  return 'unknown'
})

const statusText = computed(() => {
  if (appStore.mockEnabled) return '演示模式'
  const status = backendStatus.value
  if (status === 'ok') return '服务正常'
  if (status === 'degraded') return '服务降级'
  if (status === 'error') return '后端未连接'
  return '状态检测中'
})

const statusTitle = computed(() => {
  if (appStore.mockEnabled) return appStore.mockReason || '当前展示演示数据'
  const deps = dependencyMap.value || {}
  const lines = Object.keys(deps).map((key) => `${key}: ${deps[key]}`)
  return lines.length ? lines.join('\n') : '点击刷新页面重新检测；后端启动后状态会自动更新'
})

async function checkHealth() {
  if (appStore.mockEnabled) return
  try {
    const data = await systemApi.health()
    const health = normalizeHealth(data)
    const depMap = {}
    health.list.forEach((item) => {
      depMap[item.label] = `${item.status}${item.detail ? `（${item.detail}）` : ''}`
    })
    backendStatus.value = health.status
    dependencyMap.value = depMap
    backendCheckedAt.value = new Date().toISOString()
  } catch (err) {
    backendStatus.value = 'error'
    dependencyMap.value = {}
  }
}

onMounted(() => {
  clockTimer = setInterval(() => {
    clockText.value = formatClock(new Date())
  }, 30000)
  checkHealth()
  healthTimer = setInterval(checkHealth, 30000)
})

onUnmounted(() => {
  if (clockTimer) clearInterval(clockTimer)
  if (healthTimer) clearInterval(healthTimer)
})

async function onCommand(command) {
  if (command === 'reload') {
    window.location.reload()
    return
  }
  if (command === 'logout') {
    try {
      await authApi.logout()
    } catch (err) {
      /* 忽略退出接口异常，本地清除登录态 */
    }
    appStore.clearUser()
    ElMessage.success('已退出登录')
    router.replace({ path: '/login' })
  }
}
</script>

<style scoped>
.admin-shell {
  --sidebar-w: 218px;
  min-height: 100vh;
  background: var(--cream);
}

.admin-aside {
  position: fixed;
  top: 0;
  left: 0;
  bottom: 0;
  width: var(--sidebar-w);
  background: var(--ink);
  color: #efe8d5;
  display: flex;
  flex-direction: column;
  border-right: 3px solid var(--yellow);
  z-index: 30;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 17px 16px 15px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.brand-logo {
  width: 38px;
  height: 38px;
  flex: 0 0 auto;
  border-radius: 7px;
  background: var(--yellow);
  color: var(--ink);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 21px;
  font-weight: 900;
}

.brand-text h1 {
  margin: 0;
  font-size: 17px;
  font-weight: 800;
  letter-spacing: 1px;
  color: #f7f2e4;
}

.brand-text p {
  margin: 3px 0 0;
  font-size: 10px;
  color: #b9af95;
  letter-spacing: 0.4px;
  white-space: nowrap;
}

.nav-scroll {
  flex: 1 1 auto;
  overflow-y: auto;
  padding: 6px 10px 18px;
}

.nav-group-title {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.4px;
  color: #8d846c;
  padding: 13px 10px 5px;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 10px;
  border-radius: 7px;
  color: #cfc6af;
  font-size: 12.8px;
  letter-spacing: 0.2px;
  transition: background 0.15s, color 0.15s;
  margin-bottom: 2px;
}

.nav-item:hover {
  background: rgba(255, 255, 255, 0.07);
  color: #fff;
}

.nav-item.active {
  background: var(--yellow);
  color: var(--ink);
  font-weight: 800;
  box-shadow: 0 4px 12px rgba(240, 196, 0, 0.18);
}

.nav-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.aside-foot {
  padding: 12px 16px 14px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 10.5px;
  color: #b9af95;
}

.foot-line {
  display: flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.foot-line.muted {
  color: #8d846c;
}

.env-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--yellow);
  flex: 0 0 auto;
}

.admin-main {
  margin-left: var(--sidebar-w);
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.admin-topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  min-height: var(--topbar-h);
  background: var(--ink);
  color: #f7f2e4;
  border-bottom: 3px solid var(--yellow);
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 0 20px;
}

.topbar-left {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}

.page-title {
  font-size: 15.5px;
  font-weight: 800;
  letter-spacing: 0.6px;
  white-space: nowrap;
}

.page-sub {
  font-size: 11px;
  color: #8d846c;
  white-space: nowrap;
}

.topbar-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 12px;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 28px;
  padding: 0 12px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 255, 255, 0.14);
  color: #efe8d5;
  font-size: 11.5px;
  white-space: nowrap;
}

.status-pill .dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #9c9078;
}

.status-pill.ok .dot {
  background: #4caf50;
  box-shadow: 0 0 0 3px rgba(76, 175, 80, 0.22);
}

.status-pill.bad .dot {
  background: #e53935;
  box-shadow: 0 0 0 3px rgba(229, 57, 53, 0.22);
}

.status-pill.degraded .dot {
  background: #ffa726;
  box-shadow: 0 0 0 3px rgba(255, 167, 38, 0.2);
}

.status-pill.mock .dot {
  background: var(--yellow);
  box-shadow: 0 0 0 3px rgba(240, 196, 0, 0.22);
}

.demo-chip {
  background: var(--yellow);
  color: var(--ink);
  border-radius: 4px;
  padding: 3px 8px;
  font-size: 10.5px;
  font-weight: 800;
  letter-spacing: 0.5px;
  white-space: nowrap;
}

.clock {
  font-size: 11px;
  color: #b9af95;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.admin-chip {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  color: #efe8d5;
  padding: 4px 8px 4px 4px;
  border-radius: 999px;
  border: 1px solid transparent;
  outline: none;
}

.admin-chip:hover {
  background: rgba(255, 255, 255, 0.08);
  border-color: rgba(255, 255, 255, 0.14);
}

.avatar {
  width: 29px;
  height: 29px;
  border-radius: 50%;
  background: var(--yellow);
  color: var(--ink);
  font-weight: 900;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
}

.who {
  display: flex;
  flex-direction: column;
  line-height: 1.25;
}

.who b {
  font-size: 11.8px;
  font-weight: 700;
  color: #f7f2e4;
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.who small {
  font-size: 10px;
  color: #b9af95;
}

.admin-content {
  flex: 1 1 auto;
  min-width: 0;
  padding: 18px 22px 44px;
}

@media (max-width: 1200px) {
  .admin-shell {
    --sidebar-w: 190px;
  }

  .clock {
    display: none;
  }

  .admin-content {
    padding: 16px 16px 40px;
  }
}

@media (max-width: 960px) {
  .admin-shell {
    --sidebar-w: 168px;
  }

  .page-sub,
  .who small {
    display: none;
  }
}
</style>
