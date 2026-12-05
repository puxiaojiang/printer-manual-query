/**
 * 离线包分块缓存（断点续传/重试复用）
 *
 * - APP-PLUS：把已校验的分块以 base64 文本写入 _doc/，App 被杀后再次同步可复用，
 *   实现「分块级断点续传」；写入/读取失败时自动退化为内存缓存（不影响同步正确性）。
 * - H5：内存 Map（预览环境）。
 *
 * 注意：缓存内容仍会重新做 MD5 校验，缓存损坏只会触发重新下载。
 */

const B64_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
const FILE_PREFIX = 'ywt_chunk_'

export function bytesToBase64(bytes) {
  if (!bytes || !bytes.length) return ''
  let out = ''
  for (let i = 0; i < bytes.length; i += 3) {
    const b0 = bytes[i]
    const b1 = i + 1 < bytes.length ? bytes[i + 1] : 0
    const b2 = i + 2 < bytes.length ? bytes[i + 2] : 0
    const triplet = (b0 << 16) | (b1 << 8) | b2
    out += B64_CHARS[(triplet >> 18) & 63]
    out += B64_CHARS[(triplet >> 12) & 63]
    out += i + 1 < bytes.length ? B64_CHARS[(triplet >> 6) & 63] : '='
    out += i + 2 < bytes.length ? B64_CHARS[triplet & 63] : '='
  }
  return out
}

export function base64ToBytes(text) {
  const clean = String(text || '').replace(/[^A-Za-z0-9+/=]/g, '')
  const out = []
  for (let i = 0; i < clean.length; i += 4) {
    const c0 = B64_CHARS.indexOf(clean[i])
    const c1 = B64_CHARS.indexOf(clean[i + 1])
    if (c0 < 0 || c1 < 0) break
    const c2 = clean[i + 2] === '=' || clean[i + 2] === undefined ? -1 : B64_CHARS.indexOf(clean[i + 2])
    const c3 = clean[i + 3] === '=' || clean[i + 3] === undefined ? -1 : B64_CHARS.indexOf(clean[i + 3])
    const triplet = (c0 << 18) | (c1 << 12) | ((c2 < 0 ? 0 : c2) << 6) | (c3 < 0 ? 0 : c3)
    out.push((triplet >> 16) & 0xff)
    if (c2 >= 0) out.push((triplet >> 8) & 0xff)
    if (c3 >= 0) out.push(triplet & 0xff)
  }
  return new Uint8Array(out)
}

function cacheFileName(version, seq) {
  const safeVersion = String(version || '').replace(/[^0-9A-Za-z._-]/g, '_')
  return `${FILE_PREFIX}${safeVersion}_${seq}.b64`
}

function createMemoryChunkCache() {
  const store = new Map()
  return {
    kind: 'memory',
    async get(version, seq) {
      const key = `${version}:${seq}`
      const bytes = store.get(key)
      return bytes ? new Uint8Array(bytes) : null
    },
    async put(version, seq, bytes) {
      store.set(`${version}:${seq}`, new Uint8Array(bytes))
    },
    async clear(version) {
      const prefix = `${version}:`
      for (const key of Array.from(store.keys())) {
        if (!version || key.startsWith(prefix)) store.delete(key)
      }
    },
  }
}

/* ---------------- APP-PLUS：_doc 文件缓存 ---------------- */

let plusChunkCacheFactory = null

// #ifdef APP-PLUS
plusChunkCacheFactory = function createPlusChunkCache() {
  const docRoot = () =>
    new Promise((resolve, reject) => {
      try {
        plus.io.resolveLocalFileSystemURL('_doc/', resolve, () => reject(new Error('无法访问 _doc 目录')))
      } catch (e) {
        reject(e)
      }
    })

  const getFileEntry = (root, name, create) =>
    new Promise((resolve, reject) => {
      try {
        root.getFile(name, { create: Boolean(create) }, resolve, (error) => reject(error || new Error('getFile 失败')))
      } catch (e) {
        reject(e)
      }
    })

  const readText = (entry) =>
    new Promise((resolve, reject) => {
      try {
        entry.file(
          (file) => {
            try {
              const reader = new plus.io.FileReader()
              reader.onload = () => resolve(String(reader.result || ''))
              reader.onerror = () => reject(new Error('读取分块缓存失败'))
              reader.readAsText(file, 'utf-8')
            } catch (e) {
              reject(e)
            }
          },
          () => reject(new Error('读取分块缓存文件失败'))
        )
      } catch (e) {
        reject(e)
      }
    })

  const writeText = (entry, text) =>
    new Promise((resolve, reject) => {
      try {
        entry.createWriter(
          (writer) => {
            let settled = false
            const finish = () => {
              if (settled) return
              settled = true
              resolve()
            }
            writer.onwrite = finish
            writer.onwriteend = finish
            writer.onerror = () => reject(new Error('写入分块缓存失败'))
            try {
              writer.write(text)
            } catch (e) {
              reject(e)
            }
          },
          () => reject(new Error('创建分块缓存写入器失败'))
        )
      } catch (e) {
        reject(e)
      }
    })

  const removeEntry = (entry) =>
    new Promise((resolve) => {
      try {
        entry.remove(resolve, resolve)
      } catch (e) {
        resolve()
      }
    })

  return {
    kind: 'file',
    async get(version, seq) {
      try {
        const root = await docRoot()
        const entry = await getFileEntry(root, cacheFileName(version, seq), false)
        const text = await readText(entry)
        const bytes = base64ToBytes(text)
        return bytes.length ? bytes : null
      } catch (e) {
        return null
      }
    },
    async put(version, seq, bytes) {
      try {
        const root = await docRoot()
        const name = cacheFileName(version, seq)
        const existing = await getFileEntry(root, name, false).catch(() => null)
        if (existing) await removeEntry(existing)
        const entry = await getFileEntry(root, name, true)
        await writeText(entry, bytesToBase64(bytes))
      } catch (e) {
        // 缓存失败不影响同步
      }
    },
    async clear(version) {
      try {
        const root = await docRoot()
        const reader = root.createReader()
        const entries = await new Promise((resolve) => {
          try {
            reader.readEntries(resolve, () => resolve([]))
          } catch (e) {
            resolve([])
          }
        })
        const safeVersion = version ? String(version).replace(/[^0-9A-Za-z._-]/g, '_') : ''
        const prefix = safeVersion ? `${FILE_PREFIX}${safeVersion}_` : FILE_PREFIX
        for (const entry of entries || []) {
          if (entry && entry.name && entry.name.startsWith(prefix)) await removeEntry(entry)
        }
      } catch (e) {
        // ignore
      }
    },
  }
}
// #endif

function createPlatformChunkCache() {
  if (typeof plusChunkCacheFactory === 'function') {
    try {
      return plusChunkCacheFactory()
    } catch (e) {
      // fall through to memory
    }
  }
  return createMemoryChunkCache()
}

let sharedCache = null

export function getChunkCache() {
  if (!sharedCache) sharedCache = createPlatformChunkCache()
  return sharedCache
}

export { cacheFileName, createMemoryChunkCache }

export default { getChunkCache, bytesToBase64, base64ToBytes }
