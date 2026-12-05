/**
 * 离线包 manifest 签名校验（HMAC-SHA256 + canonical JSON）
 *
 * 契约（需后端一致，见交付报告「与后端契约不一致/需要配合的点」）：
 *   signature = HMAC-SHA256(OFFLINE_SIGN_KEY, canonical_json(manifest_without_signature))
 *   canonical_json 规则：JSON 对象 key 按字典序升序递归排序；数组保持原序；
 *   无空白（分隔符 "," 和 ":"）；UTF-8；不转义非 ASCII 字符。
 *   （等价 Python：json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
 *
 * 安全说明：这是共享密钥校验，用于发现网络篡改/传输损坏/分块错位；
 * 不是证书体系，APK 内置密钥可被逆向，不能作为唯一可信来源。
 */

import { hmacSha256Hex, hmacSha256Bytes } from './sha256.js'
import { md5Hex } from './md5.js'

function sortValue(value) {
  if (Array.isArray(value)) return value.map(sortValue)
  if (value && typeof value === 'object') {
    const out = {}
    const keys = Object.keys(value).sort()
    for (const key of keys) {
      if (value[key] === undefined) continue
      out[key] = sortValue(value[key])
    }
    return out
  }
  return value
}

/** 稳定序列化（canonical JSON） */
export function canonicalJson(value) {
  return JSON.stringify(sortValue(value))
}

/** 去掉顶层 signature 字段的 manifest 副本 */
export function manifestWithoutSignature(manifest) {
  if (!manifest || typeof manifest !== 'object') return {}
  const copy = Array.isArray(manifest) ? manifest.slice() : { ...manifest }
  if (!Array.isArray(copy)) delete copy.signature
  return copy
}

/** 参与签名的字符串 */
export function manifestSigningPayload(manifest) {
  return canonicalJson(manifestWithoutSignature(manifest))
}

/** 生成签名（hex，小写）；测试与调试用 */
export function signManifest(manifest, verifyKey) {
  return hmacSha256Hex(manifestSigningPayload(manifest), String(verifyKey || ''))
}

function timingSafeEqualHex(a, b) {
  const left = String(a || '').toLowerCase()
  const right = String(b || '').toLowerCase()
  if (left.length !== right.length) return false
  let diff = 0
  for (let i = 0; i < left.length; i += 1) {
    diff |= left.charCodeAt(i) ^ right.charCodeAt(i)
  }
  return diff === 0
}

/**
 * 校验 manifest 签名。
 * @param {object} manifest 服务端 manifest（含 signature 字段）
 * @param {string} verifyKey 内置共享密钥
 * @returns {boolean} 是否通过
 */
export function verifyManifestSignature(manifest, verifyKey) {
  if (!manifest || typeof manifest !== 'object') return false
  const signature = String(manifest.signature || '').trim()
  if (!signature || !verifyKey) return false
  return timingSafeEqualHex(signManifest(manifest, verifyKey), signature)
}

/**
 * 校验分块 MD5（manifest.chunks[].md5 与下载内容）。
 * 这里只做 hex 归一化比较，避免大小写/前缀差异误判。
 */
export function verifyChunkMd5(bytes, expectedMd5) {
  const expected = String(expectedMd5 || '').trim().toLowerCase()
  if (!expected) return false
  return timingSafeEqualHex(md5Hex(bytes), expected)
}

/** HMAC 原始字节（供更强的扩展校验使用） */
export function manifestSignatureBytes(manifest, verifyKey) {
  return hmacSha256Bytes(manifestSigningPayload(manifest), String(verifyKey || ''))
}

export default {
  canonicalJson,
  manifestWithoutSignature,
  manifestSigningPayload,
  signManifest,
  verifyManifestSignature,
  verifyChunkMd5,
}
