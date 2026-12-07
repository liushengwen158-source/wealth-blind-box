import type { LoginResult, RankingSnapshot } from './types'

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''

export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string = 'INTERNAL_ERROR',
  ) {
    super(message)
  }
}

async function request<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('Content-Type', 'application/json; charset=utf-8')
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const response = await fetch(`${API_BASE}${path}`, { ...init, headers })
  const body = await response.json().catch(() => null)
  if (!response.ok || !body || body.code !== 0) {
    const code = body?.code ?? `HTTP_${response.status}`
    const message = body?.message ?? `请求失败（${response.status}）`
    throw new ApiError(String(message), String(code))
  }
  return body.data as T
}

export function fetchRanking(token: string, limit = 100): Promise<RankingSnapshot> {
  return request<RankingSnapshot>(`/api/v1/ranking?limit=${limit}`, { method: 'GET' }, token)
}

export function login(nickname: string): Promise<LoginResult> {
  return request<LoginResult>('/api/v1/auth/login', {
    method: 'POST',
    body: JSON.stringify({ nickname }),
  })
}

export function rankingWebSocketUrl(token: string): string {
  const configured = import.meta.env.VITE_WS_BASE as string | undefined
  const origin =
    configured ||
    `${window.location.protocol === 'https:' ? 'wss' : 'ws'}://${window.location.host}`
  return `${origin}/api/v1/ws/ranking?token=${encodeURIComponent(token)}`
}
