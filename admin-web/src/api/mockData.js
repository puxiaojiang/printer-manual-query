/**
 * 演示数据（demo/mock）：
 * - 后端未启动或 VITE_USE_MOCK=true 时，管理后台所有页面使用这里的内存数据；
 * - 数据结构与 docs/02 契约保持一致，便于切换到真实后端；
 * - 用户操作（审核、发布、编辑、刷新缓存、保存设置）会修改本模块内存状态，
 *   刷新页面后恢复初始演示数据。
 */

export const SOURCE_LABELS = {
  local: '本地命中',
  cache: '缓存命中',
  database: '数据库命中',
  ai_fallback: 'AI 兜底',
  ai_failed: 'AI 失败',
  none: '无结果',
}

const DAY = 24 * 60 * 60 * 1000
const HOUR = 60 * 60 * 1000
const MINUTE = 60 * 1000
const CHUNK_SIZE = 1024 * 1024

const START_NOW = Date.now()

/* ------------------------------------------------------------------ */
/* 工具                                                                */
/* ------------------------------------------------------------------ */

function mulberry32(seed) {
  let a = seed >>> 0
  return function random() {
    a |= 0
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function randInt(random, min, max) {
  return Math.floor(random() * (max - min + 1)) + min
}

function pick(random, list) {
  return list[Math.floor(random() * list.length)]
}

function pickWeighted(random, items) {
  const total = items.reduce((sum, item) => sum + item.weight, 0)
  let threshold = random() * total
  for (const item of items) {
    threshold -= item.weight
    if (threshold <= 0) return item.value
  }
  return items[items.length - 1].value
}

function iso(ts) {
  return new Date(ts).toISOString()
}

function hashHex(text, length = 64) {
  let h1 = 0xdeadbeef
  let h2 = 0x41c6ce57
  for (let i = 0; i < text.length; i += 1) {
    const ch = text.charCodeAt(i)
    h1 = Math.imul(h1 ^ ch, 2654435761)
    h2 = Math.imul(h2 ^ ch, 1597334677)
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909)
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909)
  let out = ''
  let a = h1 >>> 0
  let b = h2 >>> 0
  while (out.length < length) {
    a = (Math.imul(a, 1664525) + 1013904223) >>> 0
    b = (Math.imul(b, 22695477) + 1) >>> 0
    out += a.toString(16).padStart(8, '0') + b.toString(16).padStart(8, '0')
  }
  return out.slice(0, length)
}

function lineCount(text) {
  return String(text || '')
    .split(/\r?\n/)
    .filter((line) => line.trim()).length
}

/* ------------------------------------------------------------------ */
/* 查询种子                                                             */
/* ------------------------------------------------------------------ */

const QUERY_SEEDS = [
  { q: '惠普 M706 报 59', brand: '惠普', model: 'M706', code: '59', intent: 'code' },
  { q: 'HP M403 硒鼓错误', brand: '惠普', model: 'M403', code: '', intent: 'symptom' },
  { q: '惠普 M428 报 59.F0', brand: '惠普', model: 'M428', code: '59.F0', intent: 'code' },
  { q: '联想 LJ3800 卡纸', brand: '联想', model: 'LJ3800', code: '', intent: 'symptom' },
  { q: '佳能 LBP2900 打印淡', brand: '佳能', model: 'LBP2900', code: '', intent: 'symptom' },
  { q: '兄弟 7380 硒鼓清零', brand: '兄弟', model: 'MFC-7380', code: '', intent: 'operation' },
  { q: '爱普生 L3153 废墨垫满', brand: '爱普生', model: 'L3153', code: '', intent: 'symptom' },
  { q: '震旦 ADC225 报 C-3721', brand: '震旦', model: 'ADC225', code: 'C-3721', intent: 'code' },
  { q: '夏普 2048 报 F2-40', brand: '夏普', model: '2048', code: 'F2-40', intent: 'code' },
  { q: '柯美 C226 报 C2557', brand: '柯美', model: 'C226', code: 'C2557', intent: 'code' },
  { q: '施乐 7855 报 010-351', brand: '施乐', model: '7855', code: '010-351', intent: 'code' },
  { q: '理光 MP2014 报 SC542', brand: '理光', model: 'MP2014', code: 'SC542', intent: 'code' },
  { q: '京瓷 2553 报 F000', brand: '京瓷', model: '2553', code: 'F000', intent: 'code' },
  { q: '惠普 M154 报 59.A0', brand: '惠普', model: 'M154', code: '59.A0', intent: 'code' },
  { q: '惠普 M281 彩色打印偏色', brand: '惠普', model: 'M281', code: '', intent: 'symptom' },
  { q: '惠普 M452 报 13.A3.FF', brand: '惠普', model: 'M452', code: '13.A3.FF', intent: 'code' },
  { q: '联想 M7605 报 E-030', brand: '联想', model: 'M7605', code: 'E-030', intent: 'code' },
  { q: '佳能 MF4712 报 E000', brand: '佳能', model: 'MF4712', code: 'E000', intent: 'code' },
  { q: '兄弟 HL-2260 报 纸盒无纸', brand: '兄弟', model: 'HL-2260', code: '', intent: 'symptom' },
  { q: '震旦 AD228 报 C-2257', brand: '震旦', model: 'AD228', code: 'C-2257', intent: 'code' },
  { q: '夏普 M3148 报 L4-11', brand: '夏普', model: 'M3148', code: 'L4-11', intent: 'code' },
  { q: '柯美 C266 报 C-2558', brand: '柯美', model: 'C266', code: 'C-2558', intent: 'code' },
  { q: '施乐 M225 报 093-400', brand: '施乐', model: 'M225', code: '093-400', intent: 'code' },
  { q: '理光 SP310 报 定影单元', brand: '理光', model: 'SP310', code: '', intent: 'code' },
  { q: '京瓷 M2040 报 J-4001', brand: '京瓷', model: 'M2040', code: 'J-4001', intent: 'code' },
  { q: '兄弟 DCP-7080 打印有黑条', brand: '兄弟', model: 'DCP-7080', code: '', intent: 'symptom' },
  { q: '爱普生 L4168 报 0x9A', brand: '爱普生', model: 'L4168', code: '0x9A', intent: 'code' },
  { q: '惠普 M1136 无法识别硒鼓', brand: '惠普', model: 'M1136', code: '', intent: 'symptom' },
  { q: '惠普 M126 报 50.2 定影器', brand: '惠普', model: 'M126', code: '50.2', intent: 'code' },
  { q: '联想 CS1811 报 11-1111', brand: '联想', model: 'CS1811', code: '11-1111', intent: 'code' },
  { q: '佳能 LBP6230 报 卡纸 纸路', brand: '佳能', model: 'LBP6230', code: '', intent: 'symptom' },
  { q: '理光 MP2001 报 卡纸 J001', brand: '理光', model: 'MP2001', code: 'J001', intent: 'code' },
  { q: '夏普 2048N 报 H4-01', brand: '夏普', model: '2048N', code: 'H4-01', intent: 'code' },
  { q: '施乐 M285 报 010-332', brand: '施乐', model: 'M285', code: '010-332', intent: 'code' },
  { q: '京瓷 P5021 报 6000 代码', brand: '京瓷', model: 'P5021', code: '6000', intent: 'code' },
  { q: '兄弟 MFC-7380 加粉后报错', brand: '兄弟', model: 'MFC-7380', code: '', intent: 'symptom' },
  { q: '爱普生 M105 报 废墨计数', brand: '爱普生', model: 'M105', code: '', intent: 'symptom' },
  { q: '震旦 ADC225 报 C-3725', brand: '震旦', model: 'ADC225', code: 'C-3725', intent: 'code' },
  { q: '柯美 C360i 报 C-2557 定影', brand: '柯美', model: 'C360i', code: 'C-2557', intent: 'code' },
  { q: '理光 MP2014 报 SC544', brand: '理光', model: 'MP2014', code: 'SC544', intent: 'code' },
]

const USERNAMES = [
  '张师傅', '李工', '王磊', '刘洋', '陈志强', '赵敏', '周建国', '吴海涛', '郑军', '孙工',
]

const SYMPTOM_TOKENS = [
  '定影器温度异常，连续打印时出现报错并停止工作',
  '硒鼓识别失败，面板提示重新安装耗材',
  '纸路检测异常，纸张停在定影器前',
  '转印带偏移导致彩色套色不准',
  '进纸离合器打滑，首张纸偶尔延迟',
  '高压板输出不稳，打印出现横向黑条',
]

const STEP_POOL = [
  '断开整机电源，等待 10 分钟使定影器冷却',
  '打开后盖，检查定影器插头是否插紧，重新插拔并确认卡扣到位',
  '拆下热敏电阻，用无水酒精棉签清洁表面积碳，晾干后复位',
  '检查定影膜是否破损，破损时更换定影组件',
  '检查高压触点是否氧化，必要时用细砂纸轻磨后清洁',
  '检查纸路传感器拨杆是否卡滞，复位后手动旋转齿轮测试',
  '重启设备并进入维修模式，清除故障计数后测试连续打印',
  '连续打印 20 页，观察是否复现并记录面板代码',
  '核对硒鼓芯片型号，重新插拔芯片并清洁触点',
  '检查搓纸轮磨损情况，磨损严重时更换搓纸轮组件',
  '进入菜单执行耗材重置，确认显示剩余寿命正常',
  '若仍报错，记录代码与现象后联系二线技术支持',
]

const CAUSE_POOL = [
  '定影器连接器松动或接触不良',
  '热敏电阻表面积碳脏污，温度采样异常',
  '定影膜局部破损导致温度不稳',
  '高压板输出电压偏低',
  '纸路传感器脏污或拨杆卡滞',
  '硒鼓芯片触点氧化',
  '搓纸轮磨损导致进纸延迟',
  '环境温度过低，预热超时',
]

const PART_POOL = [
  { name: '定影组件', part_no: '', note: '按机型核对，未确认前勿下单' },
  { name: '热敏电阻', part_no: 'HP-M706-TM-01', note: '需与定影器型号匹配' },
  { name: '搓纸轮', part_no: '', note: '按纸盒规格选配' },
  { name: '硒鼓芯片', part_no: '', note: '确认区域版本后更换' },
]

const SAFETY_POOL = [
  '定影器工作时温度较高，操作前必须断电并冷却',
  '拆装前释放静电，避免损坏控制板',
  '耗材更换后请执行清零并保留旧件以便复检',
]

/* ------------------------------------------------------------------ */
/* 数据生成                                                             */
/* ------------------------------------------------------------------ */

function makeFaultPayload(random, seed) {
  const faulty = pick(random, SYMPTOM_TOKENS)
  const codeText = seed.code ? `代码 ${seed.code}` : '该现象'
  return {
    title: `${seed.brand} ${seed.model}${seed.code ? ` ${seed.code} 故障处理` : ' 常见故障处理'}`,
    fault_summary: `${seed.brand} ${seed.model} 出现${codeText}相关异常：${faulty}。建议先按下列步骤做基础排查，再判断是否需要更换定影组件或联系二线支持。`,
    causes: Array.from(new Set([pick(random, CAUSE_POOL), pick(random, CAUSE_POOL), pick(random, CAUSE_POOL)])),
    steps: Array.from(
      new Set([STEP_POOL[0], STEP_POOL[1], pick(random, STEP_POOL), pick(random, STEP_POOL), STEP_POOL[6]]),
    ).slice(0, randInt(random, 4, 7)),
    parts: random() > 0.35 ? [pick(random, PART_POOL)] : [],
    safety_notes: [pick(random, SAFETY_POOL)],
    confidence: Number((0.52 + random() * 0.36).toFixed(2)),
  }
}

function makeAiRecords(random, count) {
  const records = []
  const now = START_NOW
  for (let i = 0; i < count; i += 1) {
    const seed = pick(random, QUERY_SEEDS)
    const payload = makeFaultPayload(random, seed)
    const status = pickWeighted(random, [
      { value: 'pending', weight: 62 },
      { value: 'approved', weight: 22 },
      { value: 'rejected', weight: 16 },
    ])
    const latency = randInt(random, 620, 4600)
    const promptTokens = randInt(random, 780, 1820)
    const completionTokens = randInt(random, 180, 720)
    const modelName = pick(random, ['deepseek-chat（主）', 'deepseek-chat（备）', 'qwen2.5-14b-local'])
    const createdAt = iso(now - random() * 3 * DAY - i * 7 * MINUTE)
    const warnings = []
    if (random() > 0.55) warnings.push('配件「定影组件」件号缺失，已保留空字段，未编造件号')
    if (random() > 0.7) warnings.push(`步骤数 ${payload.steps.length} 条，符合 1–12 条限制`)
    if (payload.confidence < 0.7) warnings.push(`置信度 ${payload.confidence}，低于 0.70，建议人工重点核实`)
    if (random() > 0.85) warnings.push('品牌/机型已从请求中校验，未发现新增机型')
    const reviewed = status !== 'pending'
    records.push({
      id: 1000 + i,
      public_id: `air_${hashHex(`ai-${i}`, 12)}`,
      request_query: seed.q,
      normalized_query: seed.q.replace(/\s+/g, ' ').trim(),
      brand: seed.brand,
      model: seed.model,
      code: seed.code,
      model_name: modelName,
      provider: modelName.includes('local') ? 'local-llama' : 'openai-compatible',
      raw_response: {
        id: `chatcmpl-${hashHex(`raw-${i}`, 10)}`,
        model: modelName,
        choices: [
          { index: 0, message: { role: 'assistant', content: JSON.stringify(payload) }, finish_reason: 'stop' },
        ],
        usage: {
          prompt_tokens: promptTokens,
          completion_tokens: completionTokens,
          total_tokens: promptTokens + completionTokens,
        },
        ai_prompt_version: 'v1',
      },
      payload,
      validation_warnings: warnings,
      latency_ms: latency,
      prompt_tokens: promptTokens,
      completion_tokens: completionTokens,
      status,
      review_note: status === 'rejected' ? '配件信息不完整，且步骤与机型不符，驳回重查。' : '',
      reviewed_by: reviewed ? 'admin' : '',
      reviewed_at: reviewed ? iso(now - random() * 2 * DAY) : null,
      fault_card_id: null,
      source: 'ai',
      error: '',
      created_at: createdAt,
    })
  }
  return records.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
}

function makeFaultCards(random, aiRecords) {
  const cards = []
  const now = START_NOW
  const seeds = QUERY_SEEDS.slice(0, 22)
  seeds.forEach((seed, index) => {
    const payload = makeFaultPayload(random, seed)
    const source = pickWeighted(random, [
      { value: 'manual', weight: 34 },
      { value: 'ai_reviewed', weight: 34 },
      { value: 'legacy_import', weight: 26 },
      { value: 'import', weight: 6 },
    ])
    const reviewStatus = pickWeighted(random, [
      { value: 'published', weight: 88 },
      { value: 'draft', weight: 9 },
      { value: 'archived', weight: 3 },
    ])
    const createdAt = iso(now - random() * 90 * DAY)
    const updatedAt = iso(Math.min(now, Date.parse(createdAt) + random() * 20 * DAY))
    cards.push({
      id: 2000 + index,
      public_id: `fc_${hashHex(`card-${index}`, 12)}`,
      brand: seed.brand,
      model: seed.model,
      code: seed.code,
      code_key: seed.code.replace(/[\s-]/g, '').toUpperCase(),
      title: payload.title,
      fault_summary: payload.fault_summary,
      causes: payload.causes,
      steps: payload.steps,
      parts: payload.parts,
      safety_notes: payload.safety_notes,
      source,
      review_status: reviewStatus,
      confidence: source === 'ai_reviewed' ? payload.confidence : null,
      manual_id: randInt(random, 101, 1359),
      page_no: randInt(random, 1, 300),
      ai_record_id: null,
      created_at: createdAt,
      updated_at: updatedAt,
      created_by: source === 'legacy_import' ? 'etl_legacy' : 'admin',
      updated_by: 'admin',
      legacy_manual_id: source === 'legacy_import' ? randInt(random, 101, 1359) : null,
      legacy_page_no: source === 'legacy_import' ? randInt(random, 1, 300) : null,
    })
  })
  // 少量人工录入草稿
  for (let i = 0; i < 3; i += 1) {
    const seed = seeds[i]
    const payload = makeFaultPayload(random, seed)
    const createdAt = iso(now - (i + 1) * HOUR)
    cards.push({
      id: 2100 + i,
      public_id: `fc_${hashHex(`draft-${i}`, 12)}`,
      brand: seed.brand,
      model: seed.model,
      code: seed.code,
      code_key: seed.code.replace(/[\s-]/g, '').toUpperCase(),
      title: `${seed.brand} ${seed.model} 现场排查记录`,
      fault_summary: payload.fault_summary,
      causes: payload.causes.slice(0, 2),
      steps: payload.steps.slice(0, 4),
      parts: [],
      safety_notes: payload.safety_notes,
      source: 'manual',
      review_status: 'draft',
      confidence: null,
      manual_id: null,
      page_no: null,
      ai_record_id: null,
      created_at: createdAt,
      updated_at: createdAt,
      created_by: 'admin',
      updated_by: 'admin',
      legacy_manual_id: null,
      legacy_page_no: null,
    })
  }
  // 已审核 AI 记录回填 fault_card_id
  let approvedIndex = 0
  const approvedCards = cards.filter((card) => card.source === 'ai_reviewed')
  aiRecords.forEach((record) => {
    if (record.status === 'approved' && approvedIndex < approvedCards.length) {
      record.fault_card_id = approvedCards[approvedIndex].id
      approvedCards[approvedIndex].ai_record_id = record.id
      approvedIndex += 1
    }
  })
  return cards
}

function sourceDetailFor(random, source) {
  if (source === 'cache') return 'redis'
  if (source === 'database') return random() > 0.4 ? 'pg_fault' : 'legacy'
  if (source === 'ai_fallback') return random() > 0.75 ? 'ai_backup' : 'ai_primary'
  if (source === 'ai_failed') return pick(random, ['ai_timeout', 'ai_circuit_open', 'ai_quota'])
  if (source === 'local') return 'app_local'
  return 'fallback_none'
}

function makeLogs(random, count) {
  const logs = []
  const now = START_NOW
  for (let i = 0; i < count; i += 1) {
    const seed = pick(random, QUERY_SEEDS)
    const recency = random()
    // 最近 24 小时内 AI 兜底与慢请求略多，便于演示告警
    const recentBoost = recency > 0.72
    const source = pickWeighted(random, [
      { value: 'local', weight: 32 },
      { value: 'cache', weight: 24 },
      { value: 'database', weight: 21 },
      { value: 'ai_fallback', weight: recentBoost ? 15 : 9 },
      { value: 'ai_failed', weight: recentBoost ? 6 : 3 },
      { value: 'none', weight: 6 },
    ])
    const createdAt = now - random() * 7 * DAY
    const brandModel = QUERY_SEEDS.find((item) => item.q === seed.q) || seed
    let elapsed
    if (source === 'local') elapsed = randInt(random, 18, 130)
    else if (source === 'cache') elapsed = randInt(random, 4, 42)
    else if (source === 'database') elapsed = randInt(random, 90, recentBoost ? 2600 : 1500)
    else if (source === 'ai_fallback') elapsed = randInt(random, recentBoost ? 1800 : 900, recentBoost ? 6200 : 4200)
    else if (source === 'ai_failed') elapsed = random() > 0.5 ? randInt(random, 8000, 15200) : randInt(random, 1200, 3200)
    else elapsed = randInt(random, 30, 210)

    const success = !(source === 'ai_failed' || source === 'none') && !(source === 'database' && random() < 0.02)
    const throttled = random() < 0.022
    const appVersion = pickWeighted(random, [
      { value: '2.0.0', weight: 68 },
      { value: '1.9.3', weight: 16 },
      { value: '1.7.0', weight: 16 },
    ])
    const offlineVersion = pickWeighted(random, [
      { value: '20261202.1', weight: 58 },
      { value: '20261128.1', weight: 25 },
      { value: '20261120.1', weight: 9 },
      { value: '', weight: 8 },
    ])
    const aiAttempted = source === 'ai_fallback' || source === 'ai_failed' || (source === 'database' && random() > 0.92)
    let aiError = ''
    if (source === 'ai_failed') {
      aiError = pick(random, ['timeout after 15000ms', 'circuit open after 5 failures', 'daily quota exceeded'])
    }
    logs.push({
      id: 300000 + i,
      request_id: `req_${hashHex(`log-${i}`, 16)}`,
      device_id: `and-${hashHex(`dev-${randInt(random, 1, 34)}`, 8)}`,
      username: random() > 0.4 ? pick(random, USERNAMES) : '',
      query: seed.q,
      normalized_query: seed.q.replace(/\s+/g, ' ').trim(),
      brand: brandModel.brand,
      model: brandModel.model,
      code: brandModel.code,
      source,
      source_detail: sourceDetailFor(random, source),
      success,
      elapsed_ms: throttled ? randInt(random, 1, 12) : elapsed,
      cached: source === 'cache' || (source === 'database' && random() > 0.82),
      throttled,
      throttle_reason: throttled ? pick(random, ['device_per_minute', 'ip_per_minute', 'ai_per_minute']) : '',
      ai_attempted: aiAttempted,
      ai_ok: source === 'ai_fallback' ? true : source === 'ai_failed' ? false : aiAttempted && random() > 0.15,
      ai_error: aiError,
      app_version: appVersion,
      offline_version: offlineVersion,
      platform: pickWeighted(random, [
        { value: 'android', weight: 91 },
        { value: 'ios', weight: 5 },
        { value: 'h5', weight: 4 },
      ]),
      client_ip: `10.0.0.${randInt(random, 2, 240)}`,
      user_agent: 'okhttp/4.12 (IndwinTong/2.0.0)',
      created_at: iso(createdAt),
    })
  }

  // 最近 30 分钟窗口的演示数据：用于展示「AI 失败率偏高 / 慢请求突增 / AI 兜底暴涨」告警条
  for (let i = 0; i < 90; i += 1) {
    const seed = pick(random, QUERY_SEEDS)
    const source = i % 3 === 0 ? 'ai_failed' : i % 3 === 1 ? 'ai_fallback' : 'database'
    const elapsed =
      source === 'ai_failed'
        ? randInt(random, 8000, 15000)
        : source === 'database'
          ? randInt(random, 1600, 4200)
          : randInt(random, 2100, 5600)
    logs.push({
      id: 400000 + i,
      request_id: `req_${hashHex(`burst-${i}`, 16)}`,
      device_id: `and-${hashHex(`burst-dev-${randInt(random, 1, 12)}`, 8)}`,
      username: random() > 0.5 ? pick(random, USERNAMES) : '',
      query: seed.q,
      normalized_query: seed.q.replace(/\s+/g, ' ').trim(),
      brand: seed.brand,
      model: seed.model,
      code: seed.code,
      source,
      source_detail: sourceDetailFor(random, source),
      success: source !== 'ai_failed',
      elapsed_ms: elapsed,
      cached: false,
      throttled: false,
      throttle_reason: '',
      ai_attempted: true,
      ai_ok: source === 'ai_fallback',
      ai_error: source === 'ai_failed' ? pick(random, ['timeout after 15000ms', 'circuit open after 5 failures']) : '',
      app_version: pickWeighted(random, [
        { value: '2.0.0', weight: 72 },
        { value: '1.9.3', weight: 18 },
        { value: '1.7.0', weight: 10 },
      ]),
      offline_version: pick(random, ['20261202.1', '20261202.1', '20261128.1', '']),
      platform: pickWeighted(random, [
        { value: 'android', weight: 92 },
        { value: 'ios', weight: 4 },
        { value: 'h5', weight: 4 },
      ]),
      client_ip: `10.0.0.${randInt(random, 2, 240)}`,
      user_agent: 'okhttp/4.12 (IndwinTong/2.0.0)',
      created_at: iso(now - random() * 28 * MINUTE),
    })
  }

  return logs.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
}

function makeClients(random) {
  const clients = []
  const platforms = ['android', 'android', 'android', 'ios', 'h5']
  for (let i = 0; i < 34; i += 1) {
    const online = i < 26
    const lastSeen = iso(START_NOW - (online ? random() * 8 * MINUTE : random() * 5 * DAY))
    clients.push({
      device_id: `and-${hashHex(`client-${i}`, 10)}`,
      username: pick(random, USERNAMES),
      app_version: pickWeighted(random, [
        { value: '2.0.0', weight: 62 },
        { value: '1.9.3', weight: 18 },
        { value: '1.7.0', weight: 20 },
      ]),
      offline_version: pickWeighted(random, [
        { value: '20261202.1', weight: 55 },
        { value: '20261128.1', weight: 27 },
        { value: '20261120.1', weight: 10 },
        { value: '', weight: 8 },
      ]),
      platform: pick(random, platforms),
      channel: pick(random, ['官网', '应用宝', '企业分发', '微信扫码']),
      first_seen: iso(START_NOW - random() * 120 * DAY),
      last_seen: lastSeen,
      report_count: randInt(random, 1, 260),
      last_ip: `10.0.0.${randInt(random, 2, 240)}`,
      last_error: random() > 0.85 ? pick(random, ['chunk md5 mismatch', 'manifest signature invalid', 'download timeout']) : '',
    })
  }
  return clients.sort((a, b) => Date.parse(b.last_seen) - Date.parse(a.last_seen))
}

function makeOfflineVersions() {
  const base = [
    {
      id: 5001,
      version: '20261120.1',
      status: 'archived',
      base_version: null,
      card_count: 1198,
      adds: 1198,
      updates: 0,
      deletes: 0,
      size_bytes: 22439526,
      chunk_count: 22,
      created_at: '2026-11-20T10:20:00+08:00',
      published_at: '2026-11-20T10:35:00+08:00',
      notes: '全量基线包：首批人工录入故障卡与旧库 code_index 导入数据',
    },
    {
      id: 5002,
      version: '20261125.1',
      status: 'archived',
      base_version: '20261120.1',
      card_count: 1268,
      adds: 78,
      updates: 9,
      deletes: 2,
      size_bytes: 24117248,
      chunk_count: 24,
      created_at: '2026-11-25T09:12:00+08:00',
      published_at: '2026-11-25T09:30:00+08:00',
      notes: '补充震旦、柯美系列代码卡，修正 6 条定影器步骤',
    },
    {
      id: 5003,
      version: '20261128.1',
      status: 'archived',
      base_version: '20261125.1',
      card_count: 1345,
      adds: 82,
      updates: 21,
      deletes: 4,
      size_bytes: 25886720,
      chunk_count: 25,
      created_at: '2026-11-28T15:02:00+08:00',
      published_at: '2026-11-28T15:40:00+08:00',
      notes: '新增 AI 审核通过记录 42 条；修复纸路传感器相关步骤',
    },
    {
      id: 5004,
      version: '20261202.1',
      status: 'published',
      base_version: '20261128.1',
      card_count: 1392,
      adds: 63,
      updates: 18,
      deletes: 2,
      size_bytes: 26738688,
      chunk_count: 26,
      created_at: '2026-12-02T09:18:00+08:00',
      published_at: '2026-12-02T09:45:00+08:00',
      notes: '当前线上最新包：含惠普 M706 报 59 处理方案；已验证分块签名',
    },
    {
      id: 5005,
      version: '20261203.1',
      status: 'draft',
      base_version: '20261202.1',
      card_count: 1408,
      adds: 19,
      updates: 5,
      deletes: 1,
      size_bytes: 27000832,
      chunk_count: 26,
      created_at: '2026-12-02T12:40:00+08:00',
      published_at: null,
      notes: '待发布：今日审核通过的 16 条 AI 记录 + 3 条人工补录，等待复核',
    },
  ]
  return base
}

function makeCacheKeys(random) {
  const keys = []
  QUERY_SEEDS.slice(0, 26).forEach((seed, index) => {
    const masked = seed.q.slice(0, 8)
    keys.push({
      key: `mh:v2:search:q:${masked}***:${hashHex(seed.q, 8)}`,
      type: 'search',
      ttl_seconds: pickWeighted(random, [
        { value: 604800, weight: 45 },
        { value: 1800, weight: 35 },
        { value: 300, weight: 20 },
      ]),
      size_bytes: randInt(random, 480, 9600),
      created_at: iso(START_NOW - random() * 2 * DAY),
    })
    if (index % 4 === 0) {
      keys.push({
        key: `mh:v2:fault:${seed.brand}:${seed.model.slice(0, 3)}***:${seed.code || 'none'}`,
        type: 'fault',
        ttl_seconds: 604800,
        size_bytes: randInt(random, 1200, 4200),
        created_at: iso(START_NOW - random() * 4 * DAY),
      })
    }
  })
  keys.push({
    key: 'mh:v2:top:today',
    type: 'monitor',
    ttl_seconds: 120,
    size_bytes: 2048,
    created_at: iso(START_NOW - 5 * MINUTE),
  })
  return keys
}

function defaultSettings() {
  return {
    slow_query_threshold_ms: 1200,
    log_retention_days: 30,
    alert_ai_failure_rate: 0.2,
    alert_slow_surge_factor: 2,
    alert_ai_volume_surge_factor: 3,
    alert_window_minutes: 30,
    cache_ttl_stable: 604800,
    cache_ttl_ai: 1800,
    cache_ttl_negative: 300,
    updated_by: 'admin',
    updated_at: iso(START_NOW - 2 * DAY),
  }
}

export function createMockWorld() {
  const random = mulberry32(20261202)
  const aiRecords = makeAiRecords(random, 32)
  const faultCards = makeFaultCards(random, aiRecords)
  const logs = makeLogs(random, 4200)
  const clients = makeClients(random)
  const offlineVersions = makeOfflineVersions()
  const cacheKeys = makeCacheKeys(random)
  return {
    createdAt: START_NOW,
    aiRecords,
    faultCards,
    logs,
    clients,
    offlineVersions,
    cacheKeys,
    settings: defaultSettings(),
    cache: { hits: 48213, misses: 26712 },
    sequence: 9000,
    session: null,
    legacyConfigured: false,
  }
}

/* ------------------------------------------------------------------ */
/* 统计与筛选                                                           */
/* ------------------------------------------------------------------ */

export function rangeBounds(params = {}) {
  const now = new Date()
  const endMs = now.getTime()
  if (params.range === 'custom' && params.from) {
    const from = Date.parse(params.from)
    const to = params.to ? Date.parse(params.to) : endMs
    if (!Number.isNaN(from) && !Number.isNaN(to) && to >= from) {
      return { from, to }
    }
  }
  const start = new Date(now)
  if (params.range === 'week') {
    start.setDate(start.getDate() - 6)
  }
  start.setHours(0, 0, 0, 0)
  return { from: start.getTime(), to: endMs }
}

function withinRange(log, bounds) {
  const ts = Date.parse(log.created_at)
  return ts >= bounds.from && ts <= bounds.to
}

export function filterLogs(world, params = {}) {
  const bounds = rangeBounds(params)
  const keyword = String(params.q || '').trim().toLowerCase()
  return world.logs.filter((log) => {
    if (!withinRange(log, bounds)) return false
    if (params.source && log.source !== params.source) return false
    if (params.success === true || params.success === 'true') {
      if (!log.success) return false
    } else if (params.success === false || params.success === 'false') {
      if (log.success) return false
    }
    if (params.date_from || params.date_to) {
      const ts = Date.parse(log.created_at)
      if (params.date_from && ts < Date.parse(params.date_from)) return false
      if (params.date_to && ts > Date.parse(params.date_to)) return false
    }
    if (keyword) {
      const text = `${log.query} ${log.brand} ${log.model} ${log.code} ${log.device_id}`.toLowerCase()
      if (!text.includes(keyword)) return false
    }
    return true
  })
}

export function paginate(items, params = {}) {
  const page = Math.max(1, Number(params.page) || 1)
  const pageSize = Math.max(1, Math.min(200, Number(params.page_size) || 20))
  const start = (page - 1) * pageSize
  return {
    items: items.slice(start, start + pageSize),
    total: items.length,
    page,
    page_size: pageSize,
  }
}

function percentile(sorted, ratio) {
  if (!sorted.length) return 0
  const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil(sorted.length * ratio) - 1))
  return sorted[index]
}

function groupCount(items, keyFn, labelFn) {
  const map = new Map()
  items.forEach((item) => {
    const key = keyFn(item)
    if (key === undefined || key === null) return
    map.set(key, (map.get(key) || 0) + 1)
  })
  return Array.from(map.entries())
    .map(([key, count]) => labelFn(key, count))
    .sort((a, b) => b.count - a.count)
}

function onlineClients(world) {
  const threshold = Date.now() - 10 * MINUTE
  return world.clients.filter((client) => Date.parse(client.last_seen) >= threshold)
}

export function computeAlerts(world) {
  const settings = world.settings
  const now = Date.now()
  const windowMs = (Number(settings.alert_window_minutes) || 30) * MINUTE
  const current = world.logs.filter((log) => {
    const ts = Date.parse(log.created_at)
    return ts >= now - windowMs && ts <= now
  })
  const previous = world.logs.filter((log) => {
    const ts = Date.parse(log.created_at)
    return ts >= now - 2 * windowMs && ts < now - windowMs
  })
  const alerts = []
  const aiTotal = current.filter((log) => log.source === 'ai_fallback' || log.source === 'ai_failed').length
  const aiFailed = current.filter((log) => log.source === 'ai_failed').length
  const failureRate = aiTotal ? aiFailed / aiTotal : 0
  if (aiTotal >= 3 && failureRate > Number(settings.alert_ai_failure_rate)) {
    alerts.push({
      id: 'ai_failure_rate',
      level: 'warning',
      title: 'AI 失败率偏高',
      message: `近 ${settings.alert_window_minutes} 分钟 AI 失败率 ${(failureRate * 100).toFixed(
        1,
      )}%，超过阈值 ${(Number(settings.alert_ai_failure_rate) * 100).toFixed(0)}%，建议检查主模型可用性或熔断状态。`,
      metric: 'ai_failure_rate',
      value: Number(failureRate.toFixed(4)),
      threshold: Number(settings.alert_ai_failure_rate),
    })
  }
  const aiVolume = current.filter((log) => log.source === 'ai_fallback').length
  const prevAiVolume = previous.filter((log) => log.source === 'ai_fallback').length
  if (aiVolume >= 5 && prevAiVolume > 0) {
    const factor = aiVolume / prevAiVolume
    if (factor >= Number(settings.alert_ai_volume_surge_factor)) {
      alerts.push({
        id: 'ai_volume_surge',
        level: 'warning',
        title: 'AI 兜底量突增',
        message: `近 ${settings.alert_window_minutes} 分钟 AI 兜底 ${aiVolume} 次，是上一窗口的 ${factor.toFixed(
          1,
        )} 倍，可能存在检索库未命中或缓存异常，请查看日志。`,
        metric: 'ai_fallback_volume',
        value: Number(factor.toFixed(2)),
        threshold: Number(settings.alert_ai_volume_surge_factor),
      })
    }
  }
  const thresholdMs = Number(settings.slow_query_threshold_ms) || 1200
  const slowCurrent = current.filter((log) => log.elapsed_ms > thresholdMs).length
  const slowPrevious = previous.filter((log) => log.elapsed_ms > thresholdMs).length
  if (slowCurrent >= 5 && slowPrevious > 0) {
    const factor = slowCurrent / slowPrevious
    if (factor >= Number(settings.alert_slow_surge_factor)) {
      alerts.push({
        id: 'slow_surge',
        level: 'error',
        title: '慢请求突增',
        message: `近 ${settings.alert_window_minutes} 分钟慢请求 ${slowCurrent} 次，是上一窗口的 ${factor.toFixed(
          1,
        )} 倍（阈值 ${thresholdMs} ms），请检查旧引擎与数据库负载。`,
        metric: 'slow_query_surge',
        value: Number(factor.toFixed(2)),
        threshold: Number(settings.alert_slow_surge_factor),
      })
    }
  }
  return alerts
}

export function computeOverview(world, params = {}) {
  const bounds = rangeBounds(params)
  const filtered = world.logs.filter((log) => withinRange(log, bounds))
  const todayLogs = world.logs.filter((log) => {
    const start = new Date()
    start.setHours(0, 0, 0, 0)
    return Date.parse(log.created_at) >= start.getTime()
  })
  const cacheHits = filtered.filter((log) => log.source === 'cache').length
  const aiFallback = filtered.filter((log) => log.source === 'ai_fallback').length
  const aiFailed = filtered.filter((log) => log.source === 'ai_failed').length
  const sourceOrder = ['local', 'cache', 'database', 'ai_fallback', 'ai_failed', 'none']
  const sourceMap = groupCount(
    filtered,
    (log) => log.source,
    (source, count) => ({ source, count }),
  )
  const sourceDistribution = sourceOrder.map((source) => ({
    source,
    count: (sourceMap.find((item) => item.source === source) || { count: 0 }).count,
  }))

  const queryMap = new Map()
  filtered.forEach((log) => {
    const key = log.query || '（空查询）'
    queryMap.set(key, (queryMap.get(key) || 0) + 1)
  })
  const topQueries = Array.from(queryMap.entries())
    .map(([query, count]) => ({
      query,
      count,
      brand: (filtered.find((log) => log.query === query) || {}).brand || '',
    }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 20)

  const elapsedList = filtered.map((log) => log.elapsed_ms).sort((a, b) => a - b)
  const avg = elapsedList.length
    ? Math.round(elapsedList.reduce((sum, value) => sum + value, 0) / elapsedList.length)
    : 0
  const thresholdMs = Number(world.settings.slow_query_threshold_ms) || 1200
  const slowQueryList = filtered
    .filter((log) => log.elapsed_ms > thresholdMs)
    .sort((a, b) => b.elapsed_ms - a.elapsed_ms)
  const slowQueries = slowQueryList.slice(0, 20).map((log) => ({
      id: log.id,
      query: log.query,
      source: log.source,
      source_detail: log.source_detail,
      elapsed_ms: log.elapsed_ms,
      created_at: log.created_at,
      device_id: log.device_id,
    }))

  const online = onlineClients(world)
  const appVersions = groupCount(
    world.clients,
    (client) => client.app_version || '未知',
    (version, count) => ({ version, count }),
  )
  const offlineVersions = groupCount(
    world.clients,
    (client) => client.offline_version || '未上报',
    (version, count) => ({ version, count }),
  )

  // 近 7 天趋势
  const trend = []
  for (let offset = 6; offset >= 0; offset -= 1) {
    const start = new Date()
    start.setHours(0, 0, 0, 0)
    start.setDate(start.getDate() - offset)
    const end = new Date(start)
    end.setDate(end.getDate() + 1)
    const dayLogs = world.logs.filter((log) => {
      const ts = Date.parse(log.created_at)
      return ts >= start.getTime() && ts < end.getTime()
    })
    const dayCache = dayLogs.filter((log) => log.source === 'cache').length
    trend.push({
      date: `${start.getMonth() + 1}/${start.getDate()}`,
      requests: dayLogs.length,
      ai_fallback: dayLogs.filter((log) => log.source === 'ai_fallback').length,
      cache_hit_rate: dayLogs.length ? Number((dayCache / dayLogs.length).toFixed(4)) : 0,
    })
  }

  const apiErrors = filtered.filter((log) => !log.success).length
  const timeouts = filtered.filter(
    (log) => /timeout/i.test(log.ai_error || '') || log.elapsed_ms >= 10000,
  ).length
  const throttled = filtered.filter((log) => log.throttled).length

  const cacheHitRate =
    world.cache.hits + world.cache.misses > 0
      ? Number((world.cache.hits / (world.cache.hits + world.cache.misses)).toFixed(4))
      : 0

  return {
    ok: true,
    range: {
      type: params.range || 'today',
      from: iso(bounds.from),
      to: iso(bounds.to),
    },
    generated_at: new Date().toISOString(),
    kpis: {
      total_requests: filtered.length,
      today_searches: todayLogs.length,
      cache_hit_rate: cacheHitRate,
      ai_fallback_count: aiFallback,
      ai_failed_count: aiFailed,
      slow_count: slowQueries.length,
      online_clients: online.length,
      today_delta: 0.126,
      total_delta: 0.084,
      cache_hit_rate_delta: 0.021,
      ai_delta: 0.315,
    },
    source_distribution: sourceDistribution,
    top_queries: topQueries,
    anomalies: {
      ai_failed: aiFailed,
      api_errors: apiErrors,
      timeouts,
      throttled,
    },
    latency: {
      avg_ms: avg,
      p50_ms: percentile(elapsedList, 0.5),
      p95_ms: percentile(elapsedList, 0.95),
      slow_threshold_ms: thresholdMs,
      slow_count: slowQueryList.length,
      slow_queries: slowQueries,
    },
    clients: {
      online: online.length,
      total: world.clients.length,
      app_versions: appVersions,
      offline_versions: offlineVersions,
    },
    trend,
    alerts: computeAlerts(world),
  }
}

export function computeAiStats(world) {
  const todayStart = new Date()
  todayStart.setHours(0, 0, 0, 0)
  const pending = world.aiRecords.filter((record) => record.status === 'pending').length
  const approved = world.aiRecords.filter((record) => record.status === 'approved').length
  const rejected = world.aiRecords.filter((record) => record.status === 'rejected').length
  const todayCount = world.aiRecords.filter(
    (record) => Date.parse(record.created_at) >= todayStart.getTime(),
  ).length
  const total = approved + rejected
  return {
    pending,
    approved,
    rejected,
    today_count: todayCount,
    total,
    failure_rate: total ? Number((rejected / total).toFixed(4)) : 0,
  }
}

export function computeOfflineStats(world) {
  const online = onlineClients(world)
  const appVersions = groupCount(
    world.clients,
    (client) => client.app_version || '未知',
    (version, count) => ({ version, count }),
  )
  const offlineVersions = groupCount(
    world.clients,
    (client) => client.offline_version || '未上报',
    (version, count) => ({ version, count }),
  )
  const latest = world.offlineVersions
    .filter((version) => version.status === 'published')
    .sort((a, b) => Date.parse(b.published_at || b.created_at) - Date.parse(a.published_at || a.created_at))[0]
  return {
    online_clients: online.length,
    total_clients: world.clients.length,
    app_versions: appVersions,
    offline_versions: offlineVersions,
    latest_version: latest ? latest.version : '',
    draft_count: world.offlineVersions.filter((version) => version.status === 'draft').length,
    published_count: world.offlineVersions.filter((version) => version.status === 'published').length,
  }
}

export function buildManifest(world, version) {
  if (!version) return null
  const chunkCount = version.chunk_count || Math.max(1, Math.ceil(version.size_bytes / CHUNK_SIZE))
  const chunks = []
  for (let seq = 1; seq <= chunkCount; seq += 1) {
    const last = seq === chunkCount
    const size = last
      ? Math.max(1024, version.size_bytes - CHUNK_SIZE * (chunkCount - 1))
      : CHUNK_SIZE
    chunks.push({
      seq,
      md5: hashHex(`${version.version}-${seq}-md5`, 32),
      sha256: hashHex(`${version.version}-${seq}-sha256`, 64),
      size,
      size_bytes: size,
    })
  }
  return {
    version: version.version,
    base_version: version.base_version,
    created_at: version.created_at,
    card_count: version.card_count,
    adds: version.adds,
    updates: version.updates,
    deletes: version.deletes,
    delete_ids: Array.from({ length: Math.min(version.deletes || 0, 5) }, (_, index) =>
      `fc_${hashHex(`${version.version}-del-${index}`, 12)}`,
    ),
    chunks,
    chunk_count: chunks.length,
    signature: hashHex(`sig-${version.version}`, 64),
    storage_dir: `/data/offline/${version.version}`,
  }
}

export function makeLogsCsv(logs) {
  const header = [
    '时间',
    '请求ID',
    '设备ID',
    '用户',
    '查询词',
    '品牌',
    '机型',
    '代码',
    '来源',
    '来源明细',
    '成功',
    '耗时(ms)',
    '缓存命中',
    '限流',
    'APP版本',
    '离线库版本',
    '平台',
    '客户端IP',
  ]
  const rows = logs.map((log) => [
    log.created_at,
    log.request_id,
    log.device_id,
    log.username,
    log.query,
    log.brand,
    log.model,
    log.code,
    log.source,
    log.source_detail,
    log.success ? '是' : '否',
    log.elapsed_ms,
    log.cached ? '是' : '否',
    log.throttled ? '是' : '否',
    log.app_version,
    log.offline_version,
    log.platform,
    log.client_ip,
  ])
  return toCsv(header, rows)
}

export function makeFaultCardsCsv(cards) {
  const header = [
    'ID',
    '标题',
    '品牌',
    '机型',
    '代码',
    '故障说明',
    '可能原因',
    '排查步骤',
    '配件',
    '安全提示',
    '来源',
    '状态',
    '置信度',
    '更新时间',
  ]
  const rows = cards.map((card) => [
    card.id,
    card.title,
    card.brand,
    card.model,
    card.code,
    card.fault_summary,
    (card.causes || []).join(' | '),
    (card.steps || []).join(' | '),
    (card.parts || []).map((part) => `${part.name || ''}${part.part_no ? `(${part.part_no})` : ''}`).join(' | '),
    (card.safety_notes || []).join(' | '),
    card.source,
    card.review_status || card.status,
    card.confidence === null || card.confidence === undefined ? '' : card.confidence,
    card.updated_at,
  ])
  return toCsv(header, rows)
}

function toCsv(header, rows) {
  const escape = (value) => {
    const text = value === null || value === undefined ? '' : String(value)
    return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
  }
  const lines = [header.map(escape).join(',')]
  rows.forEach((row) => lines.push(row.map(escape).join(',')))
  return `\uFEFF${lines.join('\r\n')}`
}

export function nextSequence(world, prefix, digits = 4) {
  world.sequence += 1
  return `${prefix}${String(world.sequence).padStart(digits, '0')}`
}

export function maskCacheKey(key) {
  const text = String(key || '')
  if (text.length <= 28) return text
  return `${text.slice(0, 22)}***${text.slice(-6)}`
}

export function countLinesInFileText(text) {
  return lineCount(text)
}

export { CHUNK_SIZE }
