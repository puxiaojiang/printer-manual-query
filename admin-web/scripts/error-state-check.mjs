/**
 * 错误态验证脚本（开发/验收用，不参与构建）：
 * 使用关闭 mock 自动降级的构建产物，验证：
 *  1) 后端不可用时登录失败提示；
 *  2) 已登录态下观测面板显示「后端未启动」空态与顶部状态；
 * 用法：先构建 VITE_MOCK_FALLBACK=false 的 dist-nofallback 并用 preview 4175 提供服务，
 *      再启动 Edge headless --remote-debugging-port=9222，然后 node scripts/error-state-check.mjs
 */
import fs from 'node:fs'
import path from 'node:path'

const BASE = process.env.CHECK_BASE || 'http://127.0.0.1:4175'
const CDP_BASE = process.env.CDP_BASE || 'http://127.0.0.1:9222'
const OUT_DIR = path.resolve(process.cwd(), '.ui-check')
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

async function waitFor(fn, timeoutMs = 15000, interval = 250) {
  const start = Date.now()
  while (Date.now() - start < timeoutMs) {
    try {
      const value = await fn()
      if (value) return value
    } catch (err) {
      /* retry */
    }
    await sleep(interval)
  }
  throw new Error('waitFor timeout')
}

async function createTarget() {
  const url = `${CDP_BASE}/json/new?${encodeURIComponent('about:blank')}`
  let res = await fetch(url, { method: 'PUT' })
  if (!res.ok) res = await fetch(url)
  return res.json()
}

class CDP {
  constructor(wsUrl) {
    this.wsUrl = wsUrl
    this.seq = 0
    this.pending = new Map()
  }

  async open() {
    this.ws = new WebSocket(this.wsUrl)
    await new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true })
      this.ws.addEventListener('error', () => reject(new Error('ws error')), { once: true })
    })
    this.ws.addEventListener('message', (event) => {
      const msg = JSON.parse(event.data)
      if (msg.id && this.pending.has(msg.id)) {
        const pending = this.pending.get(msg.id)
        this.pending.delete(msg.id)
        if (msg.error) pending.reject(new Error(JSON.stringify(msg.error)))
        else pending.resolve(msg.result)
      }
    })
  }

  send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++this.seq
      this.pending.set(id, { resolve, reject })
      this.ws.send(JSON.stringify({ id, method, params }))
    })
  }

  async evaluate(expression) {
    const result = await this.send('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise: true,
    })
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.text || 'eval error')
    return result.result ? result.result.value : undefined
  }

  async navigate(url) {
    await this.send('Page.navigate', { url })
    await waitFor(async () => (await this.evaluate('document.readyState')) === 'complete', 20000, 300)
    await sleep(1600)
  }

  async screenshot(name) {
    const result = await this.send('Page.captureScreenshot', { format: 'png', fromSurface: true })
    fs.writeFileSync(path.join(OUT_DIR, `${name}.png`), Buffer.from(result.data, 'base64'))
  }
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true })
  await waitFor(async () => {
    try {
      return (await fetch(`${CDP_BASE}/json/version`)).ok
    } catch (err) {
      return false
    }
  }, 20000)

  const target = await createTarget()
  const cdp = new CDP(target.webSocketDebuggerUrl)
  await cdp.open()
  await cdp.send('Runtime.enable')
  await cdp.send('Page.enable')
  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width: 1366,
    height: 900,
    deviceScaleFactor: 1,
    mobile: false,
  })

  const report = { base: BASE, login: null, dashboard: null }

  // 1) 登录失败提示
  await cdp.navigate(`${BASE}/login`)
  const loginPageInfo = await cdp.evaluate(`(() => ({
    path: location.pathname,
    hasForm: document.querySelectorAll('.login-card input').length,
    demoText: (document.querySelector('.demo-tip') || {}).innerText || '',
  }))()`)
  await cdp.evaluate(`(() => {
    const inputs = document.querySelectorAll('.login-card input');
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
    setter.call(inputs[0], 'admin');
    inputs[0].dispatchEvent(new Event('input', { bubbles: true }));
    setter.call(inputs[1], 'admin123');
    inputs[1].dispatchEvent(new Event('input', { bubbles: true }));
    document.querySelector('.login-btn').click();
    return true;
  })()`)
  await sleep(3000)
  const loginAfter = await cdp.evaluate(`(() => ({
    path: location.pathname,
    errorText: (document.querySelector('.login-error') || {}).innerText || '',
    messageText: (document.querySelector('.el-message') || {}).innerText || '',
    staysOnLogin: location.pathname === '/login',
  }))()`)
  await cdp.screenshot('error-login-failed')
  report.login = { before: loginPageInfo, after: loginAfter, ok: loginAfter.staysOnLogin && Boolean(loginAfter.errorText) }

  // 2) 通过 sessionStorage 注入已登录态，验证 Dashboard 错误空态（无 mock 降级）
  await cdp.evaluate(`(() => {
    sessionStorage.setItem('mh_admin_user', JSON.stringify({ username: 'admin', display_name: '演示管理员', role: 'admin' }));
    return true;
  })()`)
  await cdp.navigate(`${BASE}/`)
  const dashboard = await cdp.evaluate(`(() => {
    const empty = document.querySelector('.empty-state');
    const statusPill = document.querySelector('.status-pill');
    return {
      path: location.pathname,
      hasEmptyState: !!empty,
      emptyText: empty ? empty.innerText.replace(/\\s+/g, ' ').slice(0, 220) : '',
      statusText: statusPill ? statusPill.innerText.trim() : '',
      navActive: (document.querySelector('.nav-item.active') || {}).innerText || '',
      mockBanner: !!document.querySelector('.mock-banner'),
    };
  })()`)
  await cdp.screenshot('error-dashboard-empty')
  report.dashboard = {
    ...dashboard,
    ok:
      dashboard.path === '/' &&
      dashboard.hasEmptyState &&
      dashboard.emptyText.includes('后端未启动') &&
      dashboard.statusText.includes('后端未连接'),
  }

  const summary = {
    loginFailureShown: report.login.ok,
    dashboardEmptyStateShown: report.dashboard.ok,
    loginErrorText: report.login.after.errorText,
    dashboardEmptyText: report.dashboard.emptyText,
    topbarStatus: report.dashboard.statusText,
    outputDir: OUT_DIR,
  }
  fs.writeFileSync(path.join(OUT_DIR, 'error-state-report.json'), JSON.stringify({ report, summary }, null, 2))
  console.log(JSON.stringify(summary, null, 2))
  cdp.ws.close()
  process.exitCode = report.login.ok && report.dashboard.ok ? 0 : 1
}

main().catch((err) => {
  console.error('error-state check failed:', err)
  process.exitCode = 1
})
