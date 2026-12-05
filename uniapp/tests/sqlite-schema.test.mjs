import test from 'node:test'
import assert from 'node:assert/strict'
import { createTempDatabase, makeCard } from './helpers.mjs'
import {
  initDatabaseWithRunner,
  applyOfflinePlanWithRunner,
  buildApplyPlan,
  getLocalStatsWithRunner,
  getMetaWithRunner,
  SQL,
  CREATE_INDEX_STATEMENTS,
  PRAGMA_STATEMENTS,
  LOCAL_SCHEMA_VERSION,
} from '../src/utils/sqlite-core.js'

test('schema：PRAGMA / 表 / 普通索引 / FTS5 创建正确', async (t) => {
  const db = createTempDatabase()
  t.after(() => db.cleanup())

  const result = await initDatabaseWithRunner(db.runner)
  assert.equal(result.walEnabled, true, 'WAL 必须开启')
  assert.equal(result.ftsAvailable, true, 'Node 内置 SQLite 应支持 FTS5')

  const pragma = db.db.prepare('PRAGMA journal_mode').get()
  assert.equal(String(pragma.journal_mode).toLowerCase(), 'wal')

  const sync = db.db.prepare('PRAGMA synchronous').get()
  assert.equal(Number(sync.synchronous), 1, 'synchronous=NORMAL 对应 1')

  const busy = db.db.prepare('PRAGMA busy_timeout').get()
  assert.equal(Number(busy.timeout), 5000)

  const tables = db.db
    .prepare("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")
    .all()
    .map((row) => row.name)
  for (const name of ['fault_cards', 'meta', 'sync_log', 'fault_cards_fts']) {
    assert.ok(tables.includes(name), `缺少表 ${name}`)
  }

  const indexNames = db.db
    .prepare("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'fault_cards'")
    .all()
    .map((row) => row.name)
  for (const name of ['idx_local_brand_model', 'idx_local_code_key', 'idx_local_updated']) {
    assert.ok(indexNames.includes(name), `缺少索引 ${name}`)
  }

  // 索引确实被创建（PRAGMA index_list 验证）
  const pragmaIndexes = db.db
    .prepare("PRAGMA index_list('fault_cards')")
    .all()
    .map((row) => row.name)
  assert.ok(pragmaIndexes.includes('idx_local_code_key'))

  // meta 版本
  assert.equal(await getMetaWithRunner(db.runner, 'schema_version'), LOCAL_SCHEMA_VERSION)
  assert.equal(await getMetaWithRunner(db.runner, 'fts_available'), '1')

  // 常量本身可重复执行（幂等）
  assert.ok(PRAGMA_STATEMENTS.length >= 3)
  assert.ok(CREATE_INDEX_STATEMENTS.length >= 3)
  assert.ok(String(SQL.SELECT_BY_CODE_KEYS).includes('code_key'))
})

test('schema：批量插入 + FTS 查询 + 统计', async (t) => {
  const db = createTempDatabase()
  t.after(() => db.cleanup())
  await initDatabaseWithRunner(db.runner)

  const cards = [
    makeCard({ id: 'fc_hp_59', brand: '惠普', model: 'M706', code: '59', code_key: '59' }),
    makeCard({
      id: 'fc_ricoh_sc542',
      brand: '理光',
      model: 'MP2014',
      code: 'SC542',
      code_key: 'SC542',
      title: 'SC542 定影故障',
      fault_summary: '定影温度异常，检查热敏电阻。',
    }),
    makeCard({
      id: 'fc_brother_e030',
      brand: '兄弟',
      model: 'MFC7360',
      code: 'E-030',
      code_key: 'E030',
      title: 'E030 定影单元',
      fault_summary: '定影单元温度异常。',
    }),
  ]
  const plan = buildApplyPlan({ version: '20261202.1', cards })
  const applied = await applyOfflinePlanWithRunner(db.runner, plan)
  assert.equal(applied.ok, true)
  assert.equal(applied.cardCount, 3)

  const stats = await getLocalStatsWithRunner(db.runner)
  assert.equal(stats.cardCount, 3)
  assert.equal(stats.version, '20261202.1')
  assert.equal(stats.ftsAvailable, true)

  // FTS 虚表与主表行数一致
  const ftsCount = db.db.prepare('SELECT COUNT(*) AS c FROM fault_cards_fts').get()
  assert.equal(Number(ftsCount.c), 3)

  // MATCH 语法直接验证（括号/引号安全）
  const rows = db.db.prepare("SELECT card_id FROM fault_cards_fts WHERE fault_cards_fts MATCH '定影*'").all()
  assert.ok(rows.length >= 2)

  // 事务：重复应用同一版本是幂等的
  const again = await applyOfflinePlanWithRunner(db.runner, buildApplyPlan({ version: '20261202.1', cards }))
  assert.equal(again.cardCount, 3)
})
