import test from 'node:test'
import assert from 'node:assert/strict'
import { createTempDatabase, makeCard } from './helpers.mjs'
import {
  initDatabaseWithRunner,
  applyOfflinePlanWithRunner,
  buildApplyPlan,
  searchLocalWithRunner,
  parseSearchQuery,
  normalizeCode,
  memoryLocalSearch,
  localRowToCard,
} from '../src/utils/sqlite-core.js'

async function prepare(t) {
  const db = createTempDatabase()
  t.after(() => db.cleanup())
  await initDatabaseWithRunner(db.runner)
  const cards = [
    makeCard({
      id: 'fc_hp_m706_59',
      brand: '惠普',
      model: 'M706',
      code: '59',
      title: '59 定影器故障',
      fault_summary: '代码 59 表示定影器温度异常，需检查定影器与热敏电阻。',
      steps: ['断电并等待定影器冷却', '检查定影器连接器', '清洁热敏电阻'],
      updated_at: '2026-12-01T10:00:00+08:00',
    }),
    makeCard({
      id: 'fc_hp_m1136_fuser',
      brand: '惠普',
      model: 'M1136',
      code: '',
      title: '卸下定影器',
      fault_summary: '定影器拆卸步骤：先拆后盖，再断开连接器。',
      steps: ['拆下后盖', '断开连接器', '取出定影器'],
      parts: [],
      updated_at: '2026-12-02T10:00:00+08:00',
    }),
    makeCard({
      id: 'fc_ricoh_sc542',
      brand: '理光',
      model: 'MP2014',
      code: 'SC542',
      title: 'SC542 定影故障',
      fault_summary: '定影温度异常，检查热敏电阻与保险。',
      updated_at: '2026-11-20T10:00:00+08:00',
    }),
    makeCard({
      id: 'fc_brother_e030',
      brand: '兄弟',
      model: 'MFC7360',
      code: 'E-030',
      title: 'E030 定影单元',
      fault_summary: '定影单元异常。',
      code_key: 'E030',
      updated_at: '2026-11-10T10:00:00+08:00',
    }),
  ]
  await applyOfflinePlanWithRunner(db.runner, buildApplyPlan({ version: '20261202.1', cards }))
  return db
}

test('本地命中：品牌 + 机型', async (t) => {
  const db = await prepare(t)
  const result = await searchLocalWithRunner(db.runner, '惠普 M706')
  assert.ok(result.cards.length >= 1)
  assert.equal(result.cards[0].id, 'fc_hp_m706_59')
  assert.ok(result.strategies.includes('brand_model'))
})

test('本地命中：代码归一化（E-030 / E 030 / e030 等价）', async (t) => {
  const db = await prepare(t)
  for (const query of ['E-030', 'E 030', 'e030']) {
    const result = await searchLocalWithRunner(db.runner, query)
    assert.ok(
      result.cards.some((card) => card.id === 'fc_brother_e030'),
      `${query} 应命中 E030 卡`
    )
    assert.ok(result.strategies.includes('code_key'), `${query} 应走 code_key 精确匹配`)
  }
  assert.equal(normalizeCode('E-030'), 'E030')
  assert.equal(normalizeCode('e 030'), 'E030')
  assert.equal(normalizeCode('SC_542'), 'SC542')
})

test('本地命中：模糊检索（中文子串）', async (t) => {
  const db = await prepare(t)
  const result = await searchLocalWithRunner(db.runner, '定影')
  assert.ok(result.cards.length >= 3, `定影应命中 >=3 张，实际 ${result.cards.length}`)
  const ids = result.cards.map((card) => card.id)
  for (const id of ['fc_hp_m706_59', 'fc_hp_m1136_fuser', 'fc_ricoh_sc542']) {
    assert.ok(ids.includes(id), `缺少 ${id}`)
  }
})

test('本地未命中：返回空数组且无检索策略', async (t) => {
  const db = await prepare(t)
  const result = await searchLocalWithRunner(db.runner, '不存在的故障词xyz')
  assert.equal(result.cards.length, 0)
  assert.equal(result.strategies.length, 0)
})

test('FTS5 不可用时降级 LIKE 仍能检索', async (t) => {
  const db = await prepare(t)
  // 模拟 APP 端 FTS5 创建失败：删除虚表并标记
  db.db.exec('DROP TABLE fault_cards_fts')
  db.db.prepare("UPDATE meta SET value = '0' WHERE key = 'fts_available'").run()
  const result = await searchLocalWithRunner(db.runner, '定影', { ftsAvailable: false })
  assert.ok(result.cards.length >= 3, '降级 LIKE 后仍应命中')
  assert.ok(result.strategies.includes('like'), '应走 LIKE 策略')
  assert.equal(result.ftsAvailable, false)
})

test('检索结果数量受 limit 限制，且行转换字段完整', async (t) => {
  const db = await prepare(t)
  const result = await searchLocalWithRunner(db.runner, '定影', { limit: 2 })
  assert.equal(result.cards.length, 2)
  const card = result.cards[0]
  assert.ok(Array.isArray(card.steps))
  assert.ok(Array.isArray(card.parts))
  assert.ok(Array.isArray(card.safety_notes))
  assert.equal(card.review_status, 'approved')
  assert.equal(card.origin, 'local')
})

test('parseSearchQuery：长度/空值/代码候选归一化', () => {
  assert.equal(parseSearchQuery('   ').valid, false)
  assert.equal(parseSearchQuery('惠普 M706 报 59').valid, true)
  const parsed = parseSearchQuery('E-030')
  assert.deepEqual(parsed.codeKeys, ['E030'])
  const long = parseSearchQuery('a'.repeat(200))
  assert.equal(long.raw.length, 150)
  const single = parseSearchQuery('59')
  assert.ok(single.codeKeys.includes('59'))
  assert.equal(parseSearchQuery('sc542').codeKeys[0], 'SC542')
})

test('memoryLocalSearch（H5 适配器用）与 SQL 检索结果一致', async (t) => {
  const db = await prepare(t)
  const rows = db.db.prepare('SELECT * FROM fault_cards').all()
  const cards = rows.map(localRowToCard)
  const memoryResult = memoryLocalSearch(cards, '惠普 M706')
  assert.ok(memoryResult.cards.length >= 1)
  assert.equal(memoryResult.cards[0].id, 'fc_hp_m706_59')

  const sqlResult = await searchLocalWithRunner(db.runner, '惠普 M706')
  assert.equal(memoryResult.cards[0].id, sqlResult.cards[0].id)
})
