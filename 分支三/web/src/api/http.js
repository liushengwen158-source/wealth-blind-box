import axios from 'axios'
import { mockRequest } from './mock/index.js'

const TOKEN_KEY = 'wbb_token'
export const USE_MOCK = import.meta.env.VITE_USE_MOCK !== 'false'
const API_BASE = import.meta.env.VITE_API_BASE || '/api/v1'

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || ''
}
export function setToken(token) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
}
export function clearToken() {
  localStorage.removeItem(TOKEN_KEY)
}

const http = axios.create({
  baseURL: API_BASE,
  timeout: 15000
})

http.interceptors.request.use((config) => {
  const token = getToken()
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

// 非 2xx 响应：把后端统一错误结构归一化为 { code, message, httpStatus }
http.interceptors.response.use(
  (res) => res,
  (error) => {
    const body = error.response?.data
    const err = new Error(body?.message || error.message || '请求失败')
    err.code = body?.code || 'INTERNAL_ERROR'
    err.httpStatus = error.response?.status
    if (err.httpStatus === 401) clearToken()
    return Promise.reject(err)
  }
)

function unwrapBody(body) {
  if (body && body.code === 0) return body.data
  const err = new Error(body?.message || '请求失败')
  err.code = body?.code || 'INTERNAL_ERROR'
  throw err
}

function unwrap(response) {
  return unwrapBody(response?.data)
}

/**
 * 统一请求入口。Mock 模式走本地示例数据，否则走真实后端。
 * @param {'GET'|'POST'|'PUT'|'DELETE'} method
 * @param {string} url 不含 /api/v1
 * @param {object} [options]
 */
export async function request(method, url, options = {}) {
  const { params, data } = options

  if (USE_MOCK) {
    const body = await mockRequest(method, url, params || {}, data || {})
    return unwrapBody(body)
  }

  const res = await http.request({ method, url, params, data })
  return unwrap(res)
}

export default request
