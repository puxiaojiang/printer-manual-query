import test from 'node:test'
import assert from 'node:assert/strict'
import { createTempDatabase, makeCard } from './helpers.mjs'
import {
  initDatabaseWithRunner,
  applyOfflinePlanWithRunner,
  buildApplyPlan,
  shouldApplyVersion,
  compareVersions,
  getMetaWithRunner,
  getLocalStatsWithRunner,
  searchLocalWithRunner,
} from '../src/utils/sqlite-core.js'

async function freshDb(t) {
  const db = createTempDatabase()
  t.after(() => db.cleanup())
  await initDatabaseWithRunner(db.runner)
  return db
}

test('增量应用：adds / updates / deletes + meta.version 更新', async (t) => {
  const db = await freshDb(t)
  const v1 = buildApplyPlan({
    version: '20261202.1',
    cards: [
      makeCard({ id: 'fc_a', title: 'A 故障', fault_summary: 'A 说明', model: 'M1' }),
      makeCard({ id: 'fc_b', title: 'B 故障', fault_summary: 'B 说明', model: 'M2' }),
      makeCard({ id: 'fc_c', title: 'C 故障', fault_summary: 'C 说明', model: 'M3' }),
    ],
  })
  const result1 = await applyOfflinePlanWithRunner(db.runner, v1)
  assert.equal(result1.cardCount, 3)
  assert.equal(await getMetaWithRunner(db.runner, 'offline_version'), '20261202.1')

  // 增量：更新 A、删除 B、新增 D
  const v2 = buildApplyPlan({
    version: '20261203.1',
    baseVersion: '20261202.1',
    cards: [
      makeCard({ id: 'fc_a', title: 'A 故障（已修订）', fault_summary: 'A 说明 v2', model: 'M1' }),
      makeCard({ id: 'fc_d', title: 'D 故障', fault_summary: 'D 说明', model: 'M4' }),
    ],
    deletes: ['fc_b'],
  })
  const result2 = await applyOfflinePlanWithRunner(db.runner, v2)
  assert.equal(result2.cardCount, 3)
  assert.equal(result2.upserts, 2)
  assert.equal(result2.deletes, 1)

  const rows = db.db.prepare('SELECT id FROM fault_cards ORDER BY id').all().map((row) => row.id)
  assert.deepEqual(rows, ['fc_a', 'fc_c', 'fc_d'])
  const a = db.db.prepare("SELECT fault_summary FROM fault_cards WHERE id = 'fc_a'").get()
  assert.equal(a.fault_summary, 'A 说明 v2')
  assert.equal(await getMetaWithRunner(db.runner, 'offline_version'), '20261203.1')

  // FTS 同步：新卡可检索、删除卡不可检索
  const hitD = await searchLocalWithRunner(db.runner, 'D 说明')
  assert.ok(hitD.cards.some((card) => card.id === 'fc_d'))
  const hitB = await searchLocalWithRunner(db.runner, 'B 说明')
  assert.ok(!hitB.cards.some((card) => card.id === 'fc_b'), '删除后的卡不应再被检索到')
})

test('应用失败：事务回滚，旧版本与旧数据保持不变', async (t) => {
  const db = await freshDb(t)
  const v1 = buildApplyPlan({
    version: '20261202.1',
    cards: [makeCard({ id: 'fc_keep', title: '保留', fault_summary: '旧数据' })],
  })
  await applyOfflinePlanWithRunner(db.runner, v1)

  const v2 = buildApplyPlan({
    version: '20261203.1',
    cards: [
      makeCard({ id: 'fc_keep', title: '保留', fault_summary: '新数据' }),
      makeCard({ id: 'fc_new', title: '新增', fault_summary: '新卡' }),
    ],
    deletes: [],
  })

  let failed = false
  try {
    await applyOfflinePlanWithRunner(db.runner, v2, {
      hooks: {
        beforeCommit: () => {
          throw new Error('模拟应用阶段写库失败')
        },
      },
    })
  } catch (error) {
    failed = true
    assert.match(String(error.message), /回滚/)
  }
  assert.equal(failed, true, '应用失败必须抛出错误')

  // 回滚校验：版本、数据、FTS 均为旧状态
  assert.equal(await getMetaWithRunner(db.runner, 'offline_version'), '20261202.1')
  const keep = db.db.prepare("SELECT fault_summary FROM fault_cards WHERE id = 'fc_keep'").get()
  assert.equal(keep.fault_summary, '旧数据')
  const newCount = db.db.prepare("SELECT COUNT(*) AS c FROM fault_cards WHERE id = 'fc_new'").get()
  assert.equal(Number(newCount.c), 0)
  const ftsCount = db.db.prepare("SELECT COUNT(*) AS c FROM fault_cards_fts WHERE card_id = 'fc_new'").get()
  assert.equal(Number(ftsCount.c), 0)
})

test('全量应用：整体替换本地库（含删除不在包内的旧卡）', async (t) => {
  const db = await freshDb(t)
  await applyOfflinePlanWithRunner(
    db.runner,
    buildApplyPlan({
      version: '20261202.1',
      cards: [
        makeCard({ id: 'fc_old1', title: '旧1', fault_summary: '旧1' }),
        makeCard({ id: 'fc_old2', title: '旧2', fault_summary: '旧2' }),
      ],
    })
  )
  const full = buildApplyPlan({
    version: '20261203.1',
    cards: [makeCard({ id: 'fc_full1', title: '全量1', fault_summary: '全量卡' })],
    full: true,
  })
  const result = await applyOfflinePlanWithRunner(db.runner, full)
  assert.equal(result.full, true)
  assert.equal(result.cardCount, 1)
  const ids = db.db.prepare('SELECT id FROM fault_cards').all().map((row) => row.id)
  assert.deepEqual(ids, ['fc_full1'])
  const fts = db.db.prepare('SELECT COUNT(*) AS c FROM fault_cards_fts').get()
  assert.equal(Number(fts.c), 1, 'FTS 也应同步为全量后的行数')
  const stats = await getLocalStatsWithRunner(db.runner)
  assert.equal(stats.version, '20261203.1')
  assert.equal(stats.cardCount, 1)
})

test('版本单调校验：禁止降级，同版本仅 required 可修复重装', () => {
  assert.equal(compareVersions('20261203.1', '20261202.1'), 1)
  assert.equal(compareVersions('20261202.1', '20261202.1'), 0)
  assert.equal(compareVersions('20261202.2', '20261202.10'), -1)

  assert.equal(shouldApplyVersion('', '20261202.1').ok, true)
  assert.equal(shouldApplyVersion('20261202.1', '20261203.1').action, 'upgrade')
  assert.equal(shouldApplyVersion('20261203.1', '20261202.1').ok, false)
  assert.equal(shouldApplyVersion('20261203.1', '20261202.1').action, 'downgrade')
  assert.equal(shouldApplyVersion('20261202.1', '20261202.1').ok, false)
  assert.equal(shouldApplyVersion('20261202.1', '20261202.1', { required: true }).ok, true)
  assert.equal(shouldApplyVersion('20261202.1', '20261202.1', { required: true }).action, 'repair')
  // required 也不能降级
  assert.equal(shouldApplyVersion('20261203.1', '20261201.1', { required: true }).ok, false)
})

test('buildApplyPlan：JSONL 行去重、无效行统计、缺少版本抛错', () => {
  const plan = buildApplyPlan({
    version: '20261202.1',
    cards: [
      makeCard({ id: 'fc_same', fault_summary: '第一次' }),
      makeCard({ id: 'fc_same', fault_summary: '第二次' }),
      { id: '' },
      null,
    ],
    deletes: ['fc_x', 'fc_x', 'fc_same'],
  })
  assert.equal(plan.rows.length, 1, '重复 id 应去重（后者覆盖）')
  assert.equal(plan.rows[0].fault_summary, '第二次')
  assert.equal(plan.invalidRows, 2)
  // 待删除但同批次 upsert 的 id 不应删除
  assert.deepEqual(plan.deleteIds, ['fc_x'])

  assert.throws(() => buildApplyPlan({ cards: [] }), /缺少版本号/)
})
