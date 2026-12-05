import { defineStore } from 'pinia'
import { normalizeUser } from '@/utils/format'

const STORAGE_KEY = 'mh_admin_user'

function loadUser() {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    return raw ? JSON.parse(raw) : null
  } catch (err) {
    return null
  }
}

/**
 * 全局状态：仅保存管理员信息 + mock 开关（按要求不引入复杂状态管理）
 * 注意：后端健康状态是纯 UI 状态，保存在 AdminLayout 组件内部，不进入 pinia。
 */
export const useAppStore = defineStore('app', {
  state: () => ({
    user: loadUser(),
    mockEnabled: false,
    forceMock: false,
    mockReason: '',
  }),

  getters: {
    isAuthenticated: (state) => Boolean(state.user && state.user.username),
    displayName: (state) =>
      (state.user && (state.user.display_name || state.user.username)) || '管理员',
    username: (state) => (state.user && state.user.username) || '',
    role: (state) => (state.user && state.user.role) || 'admin',
    isDemo: (state) => state.mockEnabled === true,
  },

  actions: {
    /** 从 Vite 环境变量初始化 mock 开关 */
    initMode() {
      const forceMock = String(import.meta.env.VITE_USE_MOCK || '').toLowerCase() === 'true'
      this.forceMock = forceMock
      if (forceMock) {
        this.mockEnabled = true
        this.mockReason = this.mockReason || 'VITE_USE_MOCK=true（强制演示数据）'
      }
    },

    /** 接口失败自动降级时调用 */
    enableMock(reason) {
      this.mockEnabled = true
      this.mockReason = reason || '后端未连接，已自动切换演示数据'
    },

    setUser(user) {
      const normalized = normalizeUser(user)
      this.user = normalized
      try {
        if (normalized) {
          sessionStorage.setItem(STORAGE_KEY, JSON.stringify(normalized))
        } else {
          sessionStorage.removeItem(STORAGE_KEY)
        }
      } catch (err) {
        /* ignore storage errors */
      }
    },

    clearUser() {
      this.user = null
      try {
        sessionStorage.removeItem(STORAGE_KEY)
      } catch (err) {
        /* ignore */
      }
    },
  },
})
