import test from 'node:test'
import assert from 'node:assert/strict'
import { createHmac } from 'node:crypto'
import {
  canonicalJson,
  manifestSigningPayload,
  signManifest,
  verifyManifestSignature,
} from '../src/utils/offline-verify.js'

const VERIFY_KEY = 'test-offline-sign-key-0123456789abcdef'

/** 与后端约定的 canonical JSON：递归排序 key、无空白、UTF-8、不转义中文 */
function backendCanonicalJson(value) {
  const sortValue = (input) => {
    if (Array.isArray(input)) return input.map(sortValue)
    if (input && typeof input === 'object') {
      const out = {}
      for (const key of Object.keys(input).sort()) out[key] = sortValue(input[key])
      return out
    }
    return input
  }
  return JSON.stringify(sortValue(value))
}

/** 独立用 Node crypto 生成签名（模拟后端 offline_service 的签名实现） */
function backendSign(manifest, key) {
  const copy = { ...manifest }
  delete copy.signature
  const payload = backendCanonicalJson(copy)
  return createHmac('sha256', key).update(payload, 'utf8').digest('hex')
}

function buildManifest() {
  return {
    version: '20261203.1',
    base_version: '20261202.1',
    created_at: '2026-12-03T02:00:00+08:00',
    card_count: 3,
    chunks: [
      { seq: 0, md5: 'd41d8cd98f00b204e9800998ecf8427e', sha256: 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', size: 1024 },
      { seq: 1, md5: '0cc175b9c0f1b6a831c399e269772661', sha256: 'ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb', size: 2048 },
    ],
    adds: 2,
    updates: 1,
    deletes: ['fc_old_1'],
  }
}

test('canonicalJson：key 排序、无空白、递归、数组保序', () => {
  const left = { b: 1, a: { d: 2, c: 3 }, list: [{ z: 1, a: 2 }] }
  const right = { list: [{ a: 2, z: 1 }], a: { c: 3, d: 2 }, b: 1 }
  assert.equal(canonicalJson(left), canonicalJson(right))
  assert.equal(canonicalJson(left), '{"a":{"c":3,"d":2},"b":1,"list":[{"a":2,"z":1}]}')
  assert.ok(!canonicalJson(left).includes(' '))
  assert.ok(canonicalJson({ name: '定影' }).includes('定影'), '中文不应被转义')
})

test('签名生成/校验：与 Node crypto 独立实现一致', () => {
  const manifest = buildManifest()
  manifest.signature = backendSign(manifest, VERIFY_KEY)

  assert.equal(signManifest(manifest, VERIFY_KEY), manifest.signature)
  assert.equal(verifyManifestSignature(manifest, VERIFY_KEY), true)
  assert.equal(manifestSigningPayload(manifest), backendCanonicalJson(buildManifest()))

  // 不同插入顺序不影响校验
  const reordered = {}
  for (const key of Object.keys(manifest).sort().reverse()) reordered[key] = manifest[key]
  assert.equal(verifyManifestSignature(reordered, VERIFY_KEY), true)
})

test('签名校验：篡改 chunk / 版本 / 删除列表都会失败', () => {
  const base = buildManifest()
  const signed = { ...base, signature: backendSign(base, VERIFY_KEY) }
  assert.equal(verifyManifestSignature(signed, VERIFY_KEY), true)

  const tamperedChunk = {
    ...base,
    signature: signed.signature,
    chunks: base.chunks.map((chunk, index) => (index === 0 ? { ...chunk, size: 999999 } : chunk)),
  }
  assert.equal(verifyManifestSignature(tamperedChunk, VERIFY_KEY), false)

  const tamperedVersion = { ...base, version: '20261204.1', signature: signed.signature }
  assert.equal(verifyManifestSignature(tamperedVersion, VERIFY_KEY), false)

  const tamperedDeletes = { ...base, deletes: [], signature: signed.signature }
  assert.equal(verifyManifestSignature(tamperedDeletes, VERIFY_KEY), false)
})

test('签名校验：错误密钥 / 缺失签名 / 空 manifest 均失败', () => {
  const manifest = buildManifest()
  manifest.signature = backendSign(manifest, VERIFY_KEY)
  assert.equal(verifyManifestSignature(manifest, 'wrong-key'), false)
  assert.equal(verifyManifestSignature({ ...manifest, signature: '' }, VERIFY_KEY), false)
  assert.equal(verifyManifestSignature(null, VERIFY_KEY), false)
  assert.equal(verifyManifestSignature(manifest, ''), false)
})

test('签名校验：后端用 canonical JSON 加签、客户端能验（契约对齐）', () => {
  const manifest = buildManifest()
  // 模拟 Python: json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
  const payload = backendCanonicalJson(manifest)
  manifest.signature = createHmac('sha256', VERIFY_KEY).update(payload, 'utf8').digest('hex')
  assert.equal(verifyManifestSignature(manifest, VERIFY_KEY), true)
})
