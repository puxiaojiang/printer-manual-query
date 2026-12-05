/**
 * 无头浏览器 UI 冒烟检查（开发/验收用，不参与构建）
 * 用法：
 *   1) 先启动 dist 预览：pnpm preview（默认 http://127.0.0.1:4173）
 *   2) 启动 Edge headless：--remote-debugging-port=9222
 *   3) node scripts/ui-check.mjs
 * 输出：控制台摘要 + .ui-check/*.png 截图 + .ui-check/report.json
 */
import fs from 'node:fs'
import path from 'node:path'

const BASE = process.env.CHECK_BASE || 'http://127.0.0.1:4173'
const CDP_BASE = process.env.CDP_BASE || 'http://127.0.0.1:9222'
const OUT_DIR = path.resolve(process.cwd(), '.ui-check')
const LOGIN_USER = process.env.CHECK_USER || 'admin'
const LOGIN_PASSWORD = process.env.CHECK_PASSWORD || 'admin123'

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

async function waitFor(fn, timeoutMs = 15000, interval = 250) {
  const start = Date.now()
  let lastError = null
  while (Date.now() - start < timeoutMs) {
    try {
      const value = await fn()
      if (value) return value
    } catch (err) {
      lastError = err
    }
    await sleep(interval)
  }
  throw new Error(`waitFor timeout: ${lastError ? lastError.message : 'unknown'}`)
}

async function createTarget() {
  const url = `${CDP_BASE}/json/new?${encodeURIComponent('about:blank')}`
  let res = await fetch(url, { method: 'PUT' })
  if (!res.ok) res = await fetch(url)
  if (!res.ok) throw new Error(`无法创建浏览器 tab：HTTP ${res.status}`)
  return res.json()
}

class CDP {
  constructor(wsUrl) {
    this.wsUrl = wsUrl
    this.seq = 0
    this.pending = new Map()
    this.handlers = new Map()
    this.closed = false
  }

  async open() {
    this.ws = new WebSocket(this.wsUrl)
    await new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true })
      this.ws.addEventListener('error', (event) => reject(new Error(`WebSocket 连接失败 ${event.message || ''}`)), {
        once: true,
      })
    })
    this.ws.addEventListener('message', (event) => this.onMessage(event))
  }

  onMessage(event) {
    const text = typeof event.data === 'string' ? event.data : Buffer.from(event.data).toString('utf8')
    let message = null
    try {
      message = JSON.parse(text)
    } catch (err) {
      return
    }
    if (message.id) {
      const pending = this.pending.get(message.id)
      if (!pending) return
      this.pending.delete(message.id)
      if (message.error) pending.reject(new Error(JSON.stringify(message.error)))
      else pending.resolve(message.result)
      return
    }
    const handlers = this.handlers.get(message.method) || []
    handlers.forEach((handler) => handler(message.params))
  }

  on(method, handler) {
    const list = this.handlers.get(method) || []
    list.push(handler)
    this.handlers.set(method, list)
    return () => {
      const current = this.handlers.get(method) || []
      this.handlers.set(
        method,
        current.filter((item) => item !== handler),
      )
    }
  }

  send(method, params = {}) {
    return new Promise((resolve, reject) => {
      if (this.closed) {
        reject(new Error('CDP 连接已关闭'))
        return
      }
      const id = ++this.seq
      this.pending.set(id, { resolve, reject })
      this.ws.send(JSON.stringify({ id, method, params }))
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id)
          reject(new Error(`CDP 超时：${method}`))
        }
      }, 30000)
    })
  }

  async evaluate(expression) {
    const result = await this.send('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise: true,
    })
    if (result.exceptionDetails) {
      const detail =
        (result.exceptionDetails.exception && result.exceptionDetails.exception.description) ||
        result.exceptionDetails.text ||
        '脚本执行异常'
      throw new Error(detail)
    }
    return result.result ? result.result.value : undefined
  }

  async waitReady(extraMs = 1200) {
    await waitFor(
      async () => {
        try {
          return (await this.evaluate('document.readyState')) === 'complete'
        } catch (err) {
          return false
        }
      },
      20000,
      300,
    )
    await sleep(extraMs)
  }

  async navigate(url) {
    await this.send('Page.navigate', { url })
    await this.waitReady()
  }

  async screenshot(name) {
    const result = await this.send('Page.captureScreenshot', { format: 'png', fromSurface: true })
    fs.writeFileSync(path.join(OUT_DIR, `${name}.png`), Buffer.from(result.data, 'base64'))
    try {
      const full = await this.send('Page.captureScreenshot', {
        format: 'png',
        fromSurface: true,
        captureBeyondViewport: true,
      })
      fs.writeFileSync(path.join(OUT_DIR, `${name}-full.png`), Buffer.from(full.data, 'base64'))
    } catch (err) {
      /* 全页截图不支持时忽略 */
    }
  }
}

function classifyLogs(logs) {
  const jsErrors = []
  const warnings = []
  const networkErrors = []
  const other = []
  logs.forEach((log) => {
    const text = String(log.text || '')
    const isNetwork =
      /ERR_CONNECTION|Failed to load resource|net::ERR|NetworkError/i.test(text) ||
      (/\/api\//.test(text) && /(401|403|404|500|502|503)/.test(text))
    if (log.source === 'exception') {
      jsErrors.push(log)
    } else if (isNetwork) {
      networkErrors.push(log)
    } else if (log.type === 'error') {
      jsErrors.push(log)
    } else if (log.type === 'warning' || log.type === 'warn') {
      warnings.push(log)
    } else {
      other.push(log)
    }
  })
  return { jsErrors, warnings, networkErrors, other }
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true })
  const version = await waitFor(async () => {
    try {
      const res = await fetch(`${CDP_BASE}/json/version`)
      return res.ok ? res.json() : null
    } catch (err) {
      return null
    }
  }, 20000)

  const target = await createTarget()
  const cdp = new CDP(target.webSocketDebuggerUrl)
  await cdp.open()

  const allLogs = []
  let logCursor = 0

  await cdp.send('Runtime.enable')
  await cdp.send('Page.enable')
  await cdp.send('Log.enable')
  await cdp.send('Emulation.setDeviceMetricsOverride', {
    width: 1366,
    height: 900,
    deviceScaleFactor: 1,
    mobile: false,
  })

  cdp.on('Runtime.consoleAPICalled', (params) => {
    const text = (params.args || [])
      .map((arg) => {
        if (arg.value !== undefined) return String(arg.value)
        if (arg.description) return arg.description
        return arg.type || ''
      })
      .join(' ')
    allLogs.push({ source: 'console', type: params.type, text, ts: Date.now() })
  })
  cdp.on('Runtime.exceptionThrown', (params) => {
    const details = params.exceptionDetails || {}
    const text =
      (details.exception && (details.exception.description || details.exception.value)) ||
      details.text ||
      'Uncaught exception'
    allLogs.push({ source: 'exception', type: 'error', text: String(text), ts: Date.now() })
  })
  cdp.on('Log.entryAdded', (params) => {
    const entry = params.entry || {}
    allLogs.push({
      source: 'log',
      type: entry.level,
      text: entry.text || '',
      url: entry.url || '',
      ts: Date.now(),
    })
  })

  const report = {
    browser: version && version.Browser,
    base: BASE,
    pages: [],
    interactions: [],
    login: null,
  }

  function takeLogs() {
    const slice = allLogs.slice(logCursor)
    logCursor = allLogs.length
    return classifyLogs(slice)
  }

  async function pageInfo() {
    return cdp.evaluate(`(() => {
      const bodyText = document.body ? document.body.innerText : '';
      return {
        path: location.pathname + location.search,
        title: document.title,
        textLength: bodyText.length,
        textSample: bodyText.slice(0, 160).replace(/\\s+/g, ' '),
        appChildren: document.querySelector('#app') ? document.querySelector('#app').children.length : 0,
        mockBanner: !!document.querySelector('.mock-banner'),
        navActive: (document.querySelector('.nav-item.active') || {}).innerText || '',
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
        scrollHeight: document.documentElement.scrollHeight,
        hasConsoleErrorText: /Cannot read|is not a function|undefined is not|TypeError/.test(bodyText),
      };
    })()`)
  }

  async function checkPage(name, route) {
    const marker = allLogs.length
    await cdp.navigate(`${BASE}${route}`)
    const info = await pageInfo()
    const expectedPath = route === '/' ? '/' : route
    const routeOk = String(info.path).split('?')[0] === expectedPath
    await cdp.screenshot(name)
    const logs = classifyLogs(allLogs.slice(marker))
    const entry = {
      name,
      route,
      ...info,
      routeOk,
      overflowX: info.scrollWidth > info.innerWidth + 2,
      jsErrors: logs.jsErrors,
      warnings: logs.warnings,
      networkErrors: logs.networkErrors.length,
      ok:
        logs.jsErrors.length === 0 &&
        info.appChildren > 0 &&
        info.textLength > 80 &&
        routeOk &&
        !info.overflowX &&
        !info.hasConsoleErrorText,
    }
    report.pages.push(entry)
    console.log(
      `[${entry.ok ? 'OK' : 'FAIL'}] ${name.padEnd(14)} ${route.padEnd(14)} path=${info.path.padEnd(14)} ` +
        `text=${String(info.textLength).padStart(5)} overflowX=${entry.overflowX} ` +
        `jsErr=${logs.jsErrors.length} warn=${logs.warnings.length} netErr=${logs.networkErrors.length} ` +
        `mock=${info.mockBanner} activeNav=${JSON.stringify(info.navActive)}`,
    )
    if (logs.jsErrors.length) {
      logs.jsErrors.slice(0, 5).forEach((item) => console.log(`   JS ERROR: ${item.text}`))
    }
    if (logs.warnings.length) {
      logs.warnings.slice(0, 5).forEach((item) => console.log(`   WARN: ${item.text}`))
    }
    return entry
  }

  async function interaction(name, description, script, afterScript) {
    const marker = allLogs.length
    let result = null
    let error = null
    try {
      result = await cdp.evaluate(script)
      await sleep(1300)
      if (afterScript) result = { trigger: result, after: await cdp.evaluate(afterScript) }
      await cdp.screenshot(`interaction-${name}`)
    } catch (err) {
      error = err.message
    }
    const logs = classifyLogs(allLogs.slice(marker))
    const triggerOk = !(result && result.trigger && result.trigger.ok === false)
    const afterFailed = Boolean(
      result && result.after && Object.values(result.after).some((value) => value === false),
    )
    const entry = {
      name,
      description,
      result,
      error,
      jsErrors: logs.jsErrors,
      warnings: logs.warnings,
      ok: !error && triggerOk && !afterFailed && logs.jsErrors.length === 0,
    }
    report.interactions.push(entry)
    console.log(
      `[${entry.ok ? 'OK' : 'FAIL'}] interaction:${name} -> ${JSON.stringify(result)}` +
        (error ? ` error=${error}` : '') +
        (logs.jsErrors.length ? ` jsErr=${logs.jsErrors.length}` : ''),
    )
    if (logs.jsErrors.length) logs.jsErrors.slice(0, 3).forEach((item) => console.log(`   JS ERROR: ${item.text}`))
    return entry
  }

  // 1) 登录页 + 演示账号登录
  try {
    await cdp.navigate(`${BASE}/login`)
    const before = await pageInfo()
    await cdp.screenshot('00-login')
    const loginForm = await cdp.evaluate(`(() => {
      const inputs = document.querySelectorAll('.login-card input');
      return { count: inputs.length, hasDemoTip: !!document.querySelector('.demo-tip') };
    })()`)
    const loginMarker = allLogs.length
    await cdp.evaluate(`(() => {
      const inputs = document.querySelectorAll('.login-card input');
      if (inputs.length < 2) return { ok: false, reason: 'inputs not found' };
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(inputs[0], ${JSON.stringify(LOGIN_USER)});
      inputs[0].dispatchEvent(new Event('input', { bubbles: true }));
      setter.call(inputs[1], ${JSON.stringify(LOGIN_PASSWORD)});
      inputs[1].dispatchEvent(new Event('input', { bubbles: true }));
      const btn = document.querySelector('.login-btn');
      if (btn) btn.click();
      return { ok: true };
    })()`)
    await sleep(3000)
    const after = await pageInfo()
    const loginLogs = classifyLogs(allLogs.slice(loginMarker))
    report.login = {
      before,
      form: loginForm,
      after,
      jsErrors: loginLogs.jsErrors,
      warnings: loginLogs.warnings,
      networkErrors: loginLogs.networkErrors.length,
      ok: after.path !== '/login' && loginLogs.jsErrors.length === 0,
    }
    console.log(
      `[${report.login.ok ? 'OK' : 'FAIL'}] login: formInputs=${loginForm.count} demo=${loginForm.hasDemoTip} ` +
        `after=${after.path} mockBanner=${after.mockBanner} jsErr=${loginLogs.jsErrors.length} netErr=${loginLogs.networkErrors.length}`,
    )
    if (loginLogs.jsErrors.length) loginLogs.jsErrors.slice(0, 5).forEach((item) => console.log(`   JS ERROR: ${item.text}`))
    if (after.path === '/login') {
      const errText = await cdp.evaluate(`(document.querySelector('.login-error') || {}).innerText || ''`)
      console.log(`   login error text: ${errText}`)
    }
  } catch (err) {
    report.login = { ok: false, error: err.message }
    console.log(`[FAIL] login check error: ${err.message}`)
  }

  // 2) 全部路由
  const pages = [
    ['01-dashboard', '/'],
    ['02-ai-review', '/ai-review'],
    ['03-fault-cards', '/fault-cards'],
    ['04-offline', '/offline'],
    ['05-logs', '/logs'],
    ['06-cache', '/cache'],
    ['07-settings', '/settings'],
    ['08-legacy', '/legacy'],
  ]
  for (const [name, route] of pages) {
    try {
      await checkPage(name, route)
    } catch (err) {
      report.pages.push({ name, route, ok: false, error: err.message })
      console.log(`[FAIL] ${name} ${route} error: ${err.message}`)
    }
  }

  // 3) 关键交互
  await cdp.navigate(`${BASE}/ai-review`).catch(() => {})
  await interaction(
    'ai-review-drawer',
    '点击 AI 记录表格行打开详情抽屉',
    `(() => { const row = document.querySelector('.el-table__row'); if (!row) return { ok: false }; row.click(); return { ok: true }; })()`,
    `(() => { const drawer = document.querySelector('.el-drawer'); return { hasDrawer: !!drawer, text: drawer ? drawer.innerText.slice(0, 120).replace(/\\s+/g, ' ') : '' }; })()`,
  )
  await cdp.evaluate(`(() => { const btn = document.querySelector('.el-drawer__close-btn'); if (btn) btn.click(); return true; })()`).catch(() => {})
  await sleep(600)

  await cdp.navigate(`${BASE}/fault-cards`).catch(() => {})
  await interaction(
    'fault-create-dialog',
    '打开新建故障卡对话框',
    `(() => { const btn = [...document.querySelectorAll('button')].find((b) => b.innerText.includes('新建故障卡')); if (!btn) return { ok: false }; btn.click(); return { ok: true }; })()`,
    `(() => { const dialog = document.querySelector('.el-dialog'); return { hasDialog: !!dialog, text: dialog ? dialog.innerText.slice(0, 100).replace(/\\s+/g, ' ') : '' }; })()`,
  )
  await cdp.evaluate(`(() => { const btn = document.querySelector('.el-dialog__headerbtn'); if (btn) btn.click(); return true; })()`).catch(() => {})

  await cdp.navigate(`${BASE}/offline`).catch(() => {})
  await interaction(
    'offline-manifest',
    '打开离线库 manifest 对话框',
    `(() => { const btn = [...document.querySelectorAll('button')].find((b) => b.innerText.includes('manifest')); if (!btn) return { ok: false }; btn.click(); return { ok: true }; })()`,
    `(() => { const dialog = [...document.querySelectorAll('.el-dialog')].find((d) => d.style.display !== 'none'); return { hasDialog: !!dialog, hasChunks: !!document.querySelector('.el-dialog .el-table__row') }; })()`,
  )

  // 4) 保存设置
  await cdp.navigate(`${BASE}/settings`).catch(() => {})
  await interaction(
    'settings-save',
    '保存系统设置（PUT /settings）',
    `(() => { const btn = [...document.querySelectorAll('button')].find((b) => b.innerText.trim() === '保存设置'); if (!btn) return { ok: false }; btn.click(); return { ok: true }; })()`,
    `(() => { const msg = document.querySelector('.el-message'); return { hasMessage: !!msg, message: msg ? msg.innerText.slice(0, 80) : '' }; })()`,
  )

  // 5) 可选：审核通过一条 AI 记录（会写正式库，默认关闭；仅对演示数据构建开启）
  if (process.env.CHECK_MUTATE === '1') {
    await cdp.navigate(`${BASE}/ai-review`).catch(() => {})
    const approveResult = await interaction(
      'ai-review-approve',
      '审核通过一条 pending AI 记录（写正式库 + 失效缓存）',
      `(async () => {
        const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
        const row = document.querySelector('.el-table__row');
        if (!row) return { ok: false, reason: '没有待审核记录行' };
        row.click();
        await sleep(900);
        const drawer = document.querySelector('.el-drawer');
        if (!drawer) return { ok: false, reason: '未打开详情抽屉' };
        const approveBtn = [...drawer.querySelectorAll('button')].find((b) => b.innerText.trim() === '审核通过');
        if (!approveBtn) return { ok: false, reason: '未找到审核通过按钮' };
        approveBtn.click();
        await sleep(700);
        const box = document.querySelector('.el-message-box');
        if (!box) return { ok: false, reason: '未弹出审核确认框' };
        const input = box.querySelector('input');
        if (input) {
          const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
          setter.call(input, 'UI 冒烟检查：人工核对通过');
          input.dispatchEvent(new Event('input', { bubbles: true }));
        }
        const confirm = [...box.querySelectorAll('button')].find((b) => b.innerText.includes('确认通过'));
        if (!confirm) return { ok: false, reason: '未找到确认按钮' };
        confirm.click();
        await sleep(2200);
        const messages = [...document.querySelectorAll('.el-message')].map((m) => m.innerText.trim());
        return {
          ok: true,
          messages,
          drawerOpen: !!document.querySelector('.el-drawer'),
        };
      })()`,
      `(() => {
        const messages = [...document.querySelectorAll('.el-message')].map((m) => m.innerText.trim());
        const pending = (document.querySelectorAll('.stat-card .stat-value')[0] || {}).innerText || '';
        return { hasMessage: messages.length > 0, messages, pending: pending.trim() };
      })()`,
    )
    report.approve = approveResult
  }

  const failedInteractions = report.interactions
    .filter((item) => !item.ok)
    .map((item) => item.name)
  if (report.approve && !report.approve.ok) failedInteractions.push('ai-review-approve')
  const summary = {
    totalPages: report.pages.length,
    failedPages: report.pages.filter((item) => !item.ok).map((item) => item.name),
    jsErrors:
      report.pages.reduce((sum, item) => sum + item.jsErrors.length, 0) +
      report.interactions.reduce((sum, item) => sum + item.jsErrors.length, 0),
    warnings:
      report.pages.reduce((sum, item) => sum + item.warnings.length, 0) +
      report.interactions.reduce((sum, item) => sum + item.warnings.length, 0),
    networkErrors: report.pages.reduce((sum, item) => sum + item.networkErrors, 0),
    failedInteractions,
    approve: report.approve ? { ok: report.approve.ok, result: report.approve.result } : null,
    outputDir: OUT_DIR,
  }
  report.summary = summary
  fs.writeFileSync(path.join(OUT_DIR, 'report.json'), JSON.stringify(report, null, 2))
  console.log('\n===== SUMMARY =====')
  console.log(JSON.stringify(summary, null, 2))
  console.log(`screenshots: ${OUT_DIR}`)

  cdp.ws.close()
  process.exitCode = summary.failedPages.length || summary.jsErrors || summary.failedInteractions.length ? 1 : 0
}

main().catch((err) => {
  console.error('UI check failed:', err)
  process.exitCode = 1
})
