import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import 'element-plus/dist/index.css'
import './styles/theme.css'

import App from './App.vue'
import router from './router'
import { useAppStore } from './stores/app'
import { setAuthFailureHandler } from './api/client'

const app = createApp(App)
const pinia = createPinia()

app.use(pinia)

// mock 开关在路由/页面发起请求之前初始化
const appStore = useAppStore()
appStore.initMode()

app.use(router)
app.use(ElementPlus, { locale: zhCn })

for (const [name, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(name, component)
}

// 401 统一跳转登录（登录页自身的 401 由页面处理，不触发跳转）
setAuthFailureHandler(() => {
  const current = router.currentRoute.value
  if (current.name === 'login') return
  const redirect = current.fullPath && current.fullPath !== '/' ? current.fullPath : undefined
  router.replace({ path: '/login', query: redirect ? { redirect } : {} })
})

app.mount('#app')
