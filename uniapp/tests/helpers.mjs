/**
 * Node 测试公共工具：用 Node 24 内置 node:sqlite 模拟 APP 端 plus.sqlite。
 * 所有 SQL 均来自 src/utils/sqlite-core.js 的常量，保证测试覆盖真实 SQL。
 */

import { DatabaseSync } from 'node:sqlite'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

export function createRunner(db) {
  return {
    exec: async (sql) => {
      db.exec(sql)
    },
    execute: async (sql, params = []) => db.prepare(sql).run(...params),
    queryAll: async (sql, params = []) => db.prepare(sql).all(...params),
    queryOne: async (sql, params = []) => db.prepare(sql).get(...params) ?? null,
  }
}

/** 创建临时文件库（WAL 需要文件库，:memory: 不支持 WAL 持久化验证） */
export function createTempDatabase() {
  const dir = mkdtempSync(join(tmpdir(), 'ywt-offline-test-'))
  const file = join(dir, 'offline.db')
  const db = new DatabaseSync(file)
  const runner = createRunner(db)
  return {
    db,
    file,
    runner,
    cleanup() {
      try {
        db.close()
      } catch (e) {
        // ignore
      }
      try {
        rmSync(dir, { recursive: true, force: true })
      } catch (e) {
        // ignore
      }
    },
  }
}

/** 测试用故障卡（字段与 docs/02 fault_card 一致） */
export function makeCard(overrides = {}) {
  const id = overrides.id || `fc_${Math.random().toString(16).slice(2, 10)}`
  return {
    id,
    brand: '惠普',
    model: 'M706',
    code: '59',
    code_key: '59',
    title: '59 定影器故障',
    fault_summary: '代码 59 表示定影器温度异常，机器会停止打印。',
    causes: ['定影器连接器松动', '热敏电阻脏污'],
    steps: ['断电并等待定影器冷却', '检查定影器连接器是否松动', '清洁热敏电阻后重启测试'],
    parts: [{ name: '定影组件', part_no: 'RM2-1234', note: '按机型核对，未确认前勿下单' }],
    safety_notes: ['定影器高温，操作前断电冷却'],
    source: 'manual',
    review_status: 'approved',
    confidence: 0.9,
    manual_id: 852,
    page_no: 99,
    updated_at: '2026-12-01T10:00:00+08:00',
    ...overrides,
  }
}

export function seedCards(overridesList = [{}]) {
  return overridesList.map((overrides) => makeCard(overrides))
}
