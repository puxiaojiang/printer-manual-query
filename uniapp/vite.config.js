import { createRequire } from 'node:module'
import { defineConfig } from 'vite'

// 说明：
// - 项目 package.json 声明了 "type": "module"（便于 Node 24 直接以 ESM 运行 src/utils 单测）；
// - @dcloudio/vite-plugin-uni 是 CJS 包（exports.default = uniPlugin），
//   Node ESM 的 CJS 默认导入会拿到 module.exports 对象而不是函数，
//   因此这里用 createRequire 取 .default，保证 H5/App 构建都能加载插件。
const require = createRequire(import.meta.url)
const uniPluginModule = require('@dcloudio/vite-plugin-uni')
const uni = typeof uniPluginModule === 'function' ? uniPluginModule : uniPluginModule.default

// H5 仅用于开发预览与回归；正式发布走 APP-PLUS（HBuilderX 云打包/本地打包）。
export default defineConfig({
  plugins: [uni()],
  build: {
    target: 'es2017',
  },
})
