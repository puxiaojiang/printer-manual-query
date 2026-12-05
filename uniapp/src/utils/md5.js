/**
 * 纯 JS MD5 实现（RFC 1321），不依赖原生 crypto。
 * 用途：离线包分块完整性校验（服务端 Content-MD5 / manifest.chunks[].md5）。
 *
 * 用法：
 *   md5Hex('abc')                // '900150983cd24fb0d6963f7d28e17f72'
 *   md5Hex(new Uint8Array([1]))  // 二进制分块
 *   md5Bytes('abc')              // Uint8Array(16)
 */

const SHIFT_TABLE = [7, 12, 17, 22, 5, 9, 14, 20, 4, 11, 16, 23, 6, 10, 15, 21]

const K = new Uint32Array(64)
for (let i = 0; i < 64; i += 1) {
  K[i] = (Math.floor(Math.abs(Math.sin(i + 1)) * 4294967296) | 0) >>> 0
}

const HEX_CHARS = '0123456789abcdef'

function shiftFor(round) {
  const group = round >> 4
  return SHIFT_TABLE[group * 4 + (round & 3)]
}

/** 字符串 → UTF-8 字节（不依赖 TextEncoder，兼容老 WebView） */
export function utf8Encode(str) {
  if (typeof TextEncoder !== 'undefined') {
    try {
      return new TextEncoder().encode(str)
    } catch (e) {
      // ignore and use manual encoder
    }
  }
  const text = String(str)
  const bytes = []
  for (let i = 0; i < text.length; i += 1) {
    let code = text.charCodeAt(i)
    if (code < 0x80) {
      bytes.push(code)
    } else if (code < 0x800) {
      bytes.push(0xc0 | (code >> 6), 0x80 | (code & 0x3f))
    } else if (code >= 0xd800 && code <= 0xdbff && i + 1 < text.length) {
      const next = text.charCodeAt(i + 1)
      if (next >= 0xdc00 && next <= 0xdfff) {
        const point = 0x10000 + ((code - 0xd800) << 10) + (next - 0xdc00)
        bytes.push(
          0xf0 | (point >> 18),
          0x80 | ((point >> 12) & 0x3f),
          0x80 | ((point >> 6) & 0x3f),
          0x80 | (point & 0x3f)
        )
        i += 1
        continue
      }
      bytes.push(0xe0 | (code >> 12), 0x80 | ((code >> 6) & 0x3f), 0x80 | (code & 0x3f))
    } else {
      bytes.push(0xe0 | (code >> 12), 0x80 | ((code >> 6) & 0x3f), 0x80 | (code & 0x3f))
    }
  }
  return new Uint8Array(bytes)
}

function toBytes(input) {
  if (input instanceof Uint8Array) return input
  if (typeof ArrayBuffer !== 'undefined' && input instanceof ArrayBuffer) return new Uint8Array(input)
  if (Array.isArray(input)) return new Uint8Array(input)
  return utf8Encode(String(input == null ? '' : input))
}

export function bytesToHex(bytes) {
  let out = ''
  for (let i = 0; i < bytes.length; i += 1) {
    out += HEX_CHARS[(bytes[i] >> 4) & 0x0f]
    out += HEX_CHARS[bytes[i] & 0x0f]
  }
  return out
}

/** 计算 MD5，返回 16 字节 Uint8Array */
export function md5Bytes(input) {
  const message = toBytes(input)
  const bitLength = message.length * 8
  const paddedLength = (((message.length + 8) >> 6) + 1) << 6
  const padded = new Uint8Array(paddedLength)
  padded.set(message)
  padded[message.length] = 0x80

  const lowBits = bitLength >>> 0
  const highBits = Math.floor(bitLength / 4294967296) >>> 0
  for (let i = 0; i < 4; i += 1) {
    padded[paddedLength - 8 + i] = (lowBits >>> (8 * i)) & 0xff
    padded[paddedLength - 4 + i] = (highBits >>> (8 * i)) & 0xff
  }

  let h0 = 0x67452301
  let h1 = 0xefcdab89
  let h2 = 0x98badcfe
  let h3 = 0x10325476

  const words = new Uint32Array(16)
  for (let offset = 0; offset < paddedLength; offset += 64) {
    for (let i = 0; i < 16; i += 1) {
      const base = offset + i * 4
      words[i] =
        (padded[base] | (padded[base + 1] << 8) | (padded[base + 2] << 16) | (padded[base + 3] << 24)) >>> 0
    }

    let a = h0
    let b = h1
    let c = h2
    let d = h3

    for (let round = 0; round < 64; round += 1) {
      let f
      let g
      if (round < 16) {
        f = (b & c) | (~b & d)
        g = round
      } else if (round < 32) {
        f = (d & b) | (~d & c)
        g = (5 * round + 1) % 16
      } else if (round < 48) {
        f = b ^ c ^ d
        g = (3 * round + 5) % 16
      } else {
        f = c ^ (b | ~d)
        g = (7 * round) % 16
      }
      const sum = (f + a + K[round] + words[g]) >>> 0
      const shift = shiftFor(round)
      const rotated = ((sum << shift) | (sum >>> (32 - shift))) >>> 0
      const nextB = (b + rotated) >>> 0
      a = d
      d = c
      c = b
      b = nextB
    }

    h0 = (h0 + a) >>> 0
    h1 = (h1 + b) >>> 0
    h2 = (h2 + c) >>> 0
    h3 = (h3 + d) >>> 0
  }

  const digest = new Uint8Array(16)
  const h = [h0, h1, h2, h3]
  for (let i = 0; i < 4; i += 1) {
    digest[i * 4] = h[i] & 0xff
    digest[i * 4 + 1] = (h[i] >>> 8) & 0xff
    digest[i * 4 + 2] = (h[i] >>> 16) & 0xff
    digest[i * 4 + 3] = (h[i] >>> 24) & 0xff
  }
  return digest
}

/** 计算 MD5，返回 32 位小写 hex 字符串 */
export function md5Hex(input) {
  return bytesToHex(md5Bytes(input))
}

export default { md5Bytes, md5Hex, utf8Encode, bytesToHex }
