import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash, randomBytes } from 'node:crypto'
import { md5Hex, md5Bytes, bytesToHex } from '../src/utils/md5.js'
import { verifyChunkMd5 } from '../src/utils/offline-verify.js'

/** RFC 1321 附录 A.5 测试向量（固定值） */
const RFC_VECTORS = [
  ['', 'd41d8cd98f00b204e9800998ecf8427e'],
  ['a', '0cc175b9c0f1b6a831c399e269772661'],
  ['abc', '900150983cd24fb0d6963f7d28e17f72'],
  ['message digest', 'f96b697d7cb7938d525a2f31aaf161d0'],
  ['abcdefghijklmnopqrstuvwxyz', 'c3fcd3d76192e4007dfb496cca67e13b'],
  ['ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789', 'd174ab98d277d9f5a5611c2c9f419d9f'],
  [
    '12345678901234567890123456789012345678901234567890123456789012345678901234567890',
    '57edf4a22be3c955ac49da2e2107b67a',
  ],
]

test('MD5：RFC 1321 固定测试向量', () => {
  for (const [input, expected] of RFC_VECTORS) {
    assert.equal(md5Hex(input), expected, `MD5(${JSON.stringify(input)}) 不匹配`)
  }
})

test('MD5：UTF-8 中文与 emoji', () => {
  for (const input of ['中文测试', '定影器故障', '🖨️ 打印机']) {
    const expected = createHash('md5').update(input, 'utf8').digest('hex')
    assert.equal(md5Hex(input), expected)
  }
})

test('MD5：二进制分块（Uint8Array / ArrayBuffer）', () => {
  for (const size of [0, 1, 55, 56, 63, 64, 65, 1000, 65536]) {
    const buffer = randomBytes(size)
    const expected = createHash('md5').update(buffer).digest('hex')
    assert.equal(md5Hex(new Uint8Array(buffer)), expected, `size=${size}`)
    assert.equal(md5Hex(buffer.buffer.slice(buffer.byteOffset, buffer.byteOffset + buffer.byteLength)), expected)
    assert.equal(bytesToHex(md5Bytes(new Uint8Array(buffer))), expected)
  }
})

test('verifyChunkMd5：分块校验与大小写归一', () => {
  const bytes = new Uint8Array([0x1f, 0x8b, 0x08, 0x00, 0x01, 0x02, 0x03])
  const expected = md5Hex(bytes)
  assert.equal(verifyChunkMd5(bytes, expected), true)
  assert.equal(verifyChunkMd5(bytes, expected.toUpperCase()), true)
  assert.equal(verifyChunkMd5(bytes, '0'.repeat(32)), false)
  assert.equal(verifyChunkMd5(bytes, ''), false)
  // 任意一个字节变化都必须失败
  const tampered = new Uint8Array(bytes)
  tampered[0] ^= 0xff
  assert.equal(verifyChunkMd5(tampered, expected), false)
})
