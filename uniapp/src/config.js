/**
 * 印维通 UniApp 客户端配置（仅客户端可见的公开配置）
 *
 * 说明：
 * - 所有值都可以用 Vite 环境变量（.env.local，不提交仓库）覆盖；
 * - OFFLINE_VERIFY_KEY 是 App 内置的共享密钥（HMAC-SHA256），用于校验离线包
 *   manifest 的完整性与防网络篡改/损坏。**它不是证书体系，也不是机密**：
 *   APK 可被逆向拿到该密钥，安全边界是「防止传输链路/存储损坏与中间人改包」，
 *   真正的数据可信来源仍是服务端审核流程。
 * - 密钥更换必须随 App 发版同步（见 docs/08 第 7、10 节）。
 */

const env =
  typeof import.meta !== 'undefined' && import.meta && import.meta.env ? import.meta.env : {}

const pick = (value, fallback) => (typeof value === 'string' && value.trim() ? value.trim() : fallback)

export const APP_VERSION = '2.0.0'
export const CONTRACT_VERSION = '2026-12-01'
export const APP_NAME = '印维通'

/** 常用品牌（沿用旧首页的品牌快捷入口，允许后续从服务端下发覆盖） */
export const COMMON_BRANDS = [
  '惠普',
  '佳能',
  '兄弟',
  '爱普生',
  '富士施乐',
  '理光',
  '柯尼卡美能达',
  '京瓷',
  '东芝',
  '夏普',
  '三星',
  '联想',
  '奔图',
  '利盟',
  '震旦',
  '得力',
]

export const config = {
  /** 后端 FastAPI 地址（/api/v2/*）。部署时改成正式域名。 */
  apiBaseUrl: pick(env.VITE_API_BASE_URL, 'https://manual-api.example.com'),
  /** 设备注册 X-App-Key（打包进 App，非机密，仅防匿名刷）。 */
  appKey: pick(env.VITE_APP_KEY, 'dev-app-key-please-replace'),
  /** 离线包 manifest HMAC 校验密钥（共享密钥，防篡改/损坏；非证书体系）。 */
  offlineVerifyKey: pick(env.VITE_OFFLINE_VERIFY_KEY, 'dev-offline-verify-key-please-replace'),

  /** 网络超时/重试 */
  requestTimeoutMs: 12000,
  uploadTimeoutMs: 20000,
  chunkTimeoutMs: 45000,
  requestRetries: 1,
  chunkRetries: 3,
  retryBaseDelayMs: 400,

  /** 搜索 */
  searchLimit: 24,
  queryMaxLength: 150,
  localLimit: 20,
  historyLimit: 50,
  commonModelLimit: 8,

  /** 埋点 */
  telemetryBatchSize: 100,
  telemetryQueueLimit: 500,
  telemetryFlushIntervalMs: 60000,
  telemetryFlushThreshold: 20,

  /** 离线库 */
  dbName: 'ywt_offline',
  dbPath: '_doc/ywt_offline.db',
  dbChunkTempDir: '_doc/ywt_offline_chunks',
  dbSchemaVersion: '1',
  autoUpdateIntervalMs: 24 * 60 * 60 * 1000,

  /** 对外展示的契约版本/应用名 */
  appName: APP_NAME,
  contractVersion: CONTRACT_VERSION,
  version: APP_VERSION,
}

/** 供设置页展示（不展示密钥） */
export function getPublicConfigInfo() {
  return {
    appName: config.appName,
    version: config.version,
    contractVersion: config.contractVersion,
    apiBaseUrl: config.apiBaseUrl,
  }
}
