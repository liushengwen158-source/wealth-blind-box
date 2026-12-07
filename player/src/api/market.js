const BASE = import.meta.env.VITE_API_BASE || '/api/v1'

export async function api(path, { method = 'GET', body, token } = {}) {
  const headers = { 'Content-Type': 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`

  const response = await fetch(`${BASE}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body)
  })
  const payload = await response.json().catch(() => ({
    code: 'BAD_RESPONSE',
    message: '服务返回的不是 JSON'
  }))
  if (!response.ok || payload.code !== 0) {
    const error = new Error(payload.message || `请求失败（HTTP ${response.status}）`)
    error.code = payload.code
    error.status = response.status
    throw error
  }
  return payload.data
}

export function wsUrl(path) {
  const configured = import.meta.env.VITE_WS_BASE
  if (configured) return `${configured.replace(/\/$/, '')}${path}`
  const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${protocol}//${location.host}/api/v1${path}`
}

export const yuan = (cents) => (Number(cents) / 100).toFixed(2)

export const percent = (value) => {
  const n = Number(value) || 0
  return `${n >= 0 ? '+' : ''}${(n * 100).toFixed(2)}%`
}

export const tone = (value) => {
  const n = Number(value) || 0
  return n > 0 ? 'up' : n < 0 ? 'down' : 'flat'
}

export function shortVolume(volume) {
  const n = Number(volume) || 0
  if (n >= 1e8) return `${(n / 1e8).toFixed(2)} 亿`
  if (n >= 1e4) return `${(n / 1e4).toFixed(0)} 万`
  return String(n)
}