/**
 * 测试入口：让 `node --test tests` 可用（Node 24 不再自动展开目录参数）。
 * 直接 import 各测试文件，node:test 会在本进程注册并执行全部用例。
 */
import './sqlite-schema.test.mjs'
import './local-search.test.mjs'
import './incremental-apply.test.mjs'
import './md5.test.mjs'
import './manifest-signature.test.mjs'
import './search-flow.test.mjs'
