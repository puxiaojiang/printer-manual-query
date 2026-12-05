import test from 'node:test'
import assert from 'node:assert/strict'
import { performSearch, normalizeRemoteResult } from '../src/utils/search-flow.js'

function localHit(card) {
  return { cards: [card] }
}

function localMiss() {
  return { cards: [] }
}

function remoteSearchResponse(overrides = {}) {
  return {
    ok: true,
    query: '惠普 M706 59',
    source: 'database',
    source_detail: 'pg_fault',
    cached: false,
    count: 1,
    // 旧 /api/search 兼容字段：新客户端不展示，但必须被忽略
    results: [{ manual_id: 1, page_no: 2, title: '手册页', snippet: '...', image_url: '/render/1/2.jpg' }],
    fault_card: {
      id: 'fc_hp_59',
      brand: '惠普',
      model: 'M706',
      code: '59',
      code_key: '59',
      title: '59 定影器故障',
      fault_summary: '代码 59 表示定影器温度异常。',
      causes: ['热敏电阻脏污'],
      steps: ['断电冷却', '检查定影器连接器'],
      parts: [{ name: '定影组件', part_no: 'RM2-1234', note: '按机型核对' }],
      safety_notes: ['定影器高温'],
      source: 'legacy_page',
      review_status: 'approved',
    },
    ...overrides,
  }
}

test('本地命中：不调用远端（remoteCalls=0 且 fake 调用次数为 0）', async () => {
  let remoteCount = 0
  const events = []
  const localCard = {
    id: 'fc_local_1',
    brand: '惠普',
    model: 'M706',
    fault_summary: '本地库里的故障说明',
    steps: ['步骤1'],
    parts: [],
    review_status: 'approved',
    source: 'manual',
  }
  const result = await performSearch(
    {
      localSearch: async (query) => {
        assert.equal(query, '惠普 M706 59')
        return localHit(localCard)
      },
      remoteSearch: async () => {
        remoteCount += 1
        return remoteSearchResponse()
      },
      trackSearch: (event) => events.push(event),
    },
    '惠普 M706 59'
  )

  assert.equal(remoteCount, 0, '本地命中后绝不能调用远端接口')
  assert.equal(result.remoteCalls, 0)
  assert.equal(result.localHit, true)
  assert.equal(result.source, 'local')
  assert.equal(result.cards.length, 1)
  assert.equal(result.cards[0].id, 'fc_local_1')
  assert.equal(events.length, 1)
  assert.equal(events[0].source, 'local')
})

test('本地未命中：调用远端一次，且只取 fault_card（丢弃手册列表/条数）', async () => {
  let remoteCount = 0
  const response = remoteSearchResponse()
  const result = await performSearch(
    {
      localSearch: localMiss,
      remoteSearch: async (query, options) => {
        remoteCount += 1
        assert.equal(query, '惠普 M706 59')
        assert.equal(options.limit, 24)
        return response
      },
    },
    '惠普 M706 59'
  )

  assert.equal(remoteCount, 1)
  assert.equal(result.remoteCalls, 1)
  assert.equal(result.localHit, false)
  assert.equal(result.source, 'database')
  assert.equal(result.ok, true)
  assert.equal(result.cards.length, 1)
  assert.equal(result.cards[0].id, 'fc_hp_59')
  assert.equal(result.cards[0].origin, 'remote')
  // 不展示旧字段
  assert.equal(result.cards[0].manual_id, undefined)
  assert.equal(result.cards[0].image_url, undefined)
  assert.ok(!Object.prototype.hasOwnProperty.call(result, 'count'))
  assert.ok(!Object.prototype.hasOwnProperty.call(result, 'results'))
})

test('网络失败：明确提示 + 不回退旧接口 + 保留本地能力提示', async () => {
  let remoteCount = 0
  const networkError = new Error('request:fail timeout')
  networkError.isNetworkError = true
  const result = await performSearch(
    {
      localSearch: localMiss,
      remoteSearch: async () => {
        remoteCount += 1
        throw networkError
      },
    },
    '惠普 M706 59'
  )
  assert.equal(remoteCount, 1)
  assert.equal(result.ok, false)
  assert.equal(result.source, 'none')
  assert.equal(result.networkError, true)
  assert.match(result.error, /网络不可用|无法联网/)
  assert.match(result.error, /本地库/)
})

test('远端 ai_failed：返回「暂无相关资料」，不渲染空卡片', async () => {
  const result = await performSearch(
    {
      localSearch: localMiss,
      remoteSearch: async () => ({
        ok: true,
        source: 'ai_failed',
        count: 0,
        ai_fallback: true,
        ai: { attempted: true, ok: false },
        summary: '暂无相关资料',
        fault_card: {
          id: '',
          source: 'none',
          review_status: 'none',
          fault_summary: '',
          steps: [],
          parts: [],
        },
      }),
    },
    '冷门故障代码 999'
  )
  assert.equal(result.ok, false)
  assert.equal(result.aiFailed, true)
  assert.equal(result.cards.length, 0)
  assert.equal(result.error, '暂无相关资料')
})

test('远端 AI 待审核：保留卡片并置 aiPending，供页面展示「AI 生成·待管理员审核」', async () => {
  const result = await performSearch(
    {
      localSearch: localMiss,
      remoteSearch: async () =>
        remoteSearchResponse({
          source: 'ai_fallback',
          fault_card: {
            id: 'fc_ai_1',
            brand: '惠普',
            model: 'M706',
            code: '59',
            title: '59 故障处理建议',
            fault_summary: 'AI 生成的处理建议',
            causes: [],
            steps: ['检查定影器'],
            parts: [],
            safety_notes: [],
            source: 'ai_fallback',
            review_status: 'pending',
            confidence: 0.62,
          },
        }),
    },
    '惠普 M706 59'
  )
  assert.equal(result.ok, true)
  assert.equal(result.aiPending, true)
  assert.equal(result.cards.length, 1)
  assert.equal(result.cards[0].review_status, 'pending')
})

test('入参校验：空查询、超长查询、本地库异常时仍能走远端', async () => {
  let remoteCount = 0
  const empty = await performSearch({ localSearch: localMiss, remoteSearch: async () => remoteSearchResponse() }, '   ')
  assert.equal(empty.ok, false)
  assert.equal(empty.remoteCalls, 0)

  const tooLong = await performSearch(
    { localSearch: localMiss, remoteSearch: async () => remoteSearchResponse() },
    'a'.repeat(200)
  )
  assert.equal(tooLong.ok, false)
  assert.match(tooLong.error, /最多 150/)

  const localError = await performSearch(
    {
      localSearch: async () => {
        throw new Error('database is locked')
      },
      remoteSearch: async () => {
        remoteCount += 1
        return remoteSearchResponse()
      },
    },
    '惠普 M706 59'
  )
  assert.equal(remoteCount, 1, '本地库异常不应阻断远端查询')
  assert.equal(localError.cards.length, 1)
})

test('normalizeRemoteResult：fault_card 三块全空时不渲染占位卡片', () => {
  const normalized = normalizeRemoteResult({
    ok: true,
    source: 'none',
    fault_card: { id: '', fault_summary: '', steps: [], parts: [], causes: [] },
    summary: '暂无相关资料',
  })
  assert.equal(normalized.cards.length, 0)
  assert.equal(normalized.error, '暂无相关资料')
})
