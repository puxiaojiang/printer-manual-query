import { createRouter, createWebHistory } from 'vue-router'
import { useAppStore } from '@/stores/app'
import { authApi } from '@/api/auth'

const routes = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/Login.vue'),
    meta: { title: '登录', public: true },
  },
  {
    path: '/',
    component: () => import('@/layout/AdminLayout.vue'),
    children: [
      {
        path: '',
        name: 'dashboard',
        component: () => import('@/views/Dashboard.vue'),
        meta: { title: '观测面板', icon: 'Odometer' },
      },
      {
        path: 'ai-review',
        name: 'ai-review',
        component: () => import('@/views/AiReview.vue'),
        meta: { title: 'AI 兜底审核', icon: 'Checked' },
      },
      {
        path: 'fault-cards',
        name: 'fault-cards',
        component: () => import('@/views/FaultCards.vue'),
        meta: { title: '故障库', icon: 'Collection' },
      },
      {
        path: 'offline',
        name: 'offline',
        component: () => import('@/views/OfflineLibrary.vue'),
        meta: { title: '离线库版本', icon: 'Cellphone' },
      },
      {
        path: 'logs',
        name: 'logs',
        component: () => import('@/views/SearchLogs.vue'),
        meta: { title: '搜索日志', icon: 'Document' },
      },
      {
        path: 'cache',
        name: 'cache',
        component: () => import('@/views/CacheManage.vue'),
        meta: { title: '缓存管理', icon: 'Refresh' },
      },
      {
        path: 'settings',
        name: 'settings',
        component: () => import('@/views/Settings.vue'),
        meta: { title: '系统设置', icon: 'Setting' },
      },
      {
        path: 'legacy',
        name: 'legacy',
        component: () => import('@/views/LegacyAdmin.vue'),
        meta: { title: '旧后台兼容', icon: 'Link' },
      },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL || '/'),
  routes,
  scrollBehavior() {
    return { top: 0 }
  },
})

router.beforeEach(async (to) => {
  document.title = to.meta && to.meta.title ? `${to.meta.title} · 印维通管理后台` : '印维通 · 管理后台'
  const appStore = useAppStore()

  if (to.meta && to.meta.public) {
    if (to.name === 'login' && appStore.isAuthenticated) return { path: '/' }
    return true
  }

  if (appStore.isAuthenticated) return true

  // 尝试用 HttpOnly Cookie 恢复管理员会话
  try {
    const data = await authApi.me()
    const user = data && (data.user || data.data || data)
    if (user && (user.username || user.name)) {
      appStore.setUser(user)
      return true
    }
  } catch (err) {
    /* 未登录，走登录页 */
  }

  return {
    path: '/login',
    query: to.fullPath && to.fullPath !== '/' ? { redirect: to.fullPath } : {},
  }
})

export default router
