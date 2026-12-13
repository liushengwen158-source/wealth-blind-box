/**
 * 排行榜数据源：WebSocket 优先，轮询兜底。
 *
 * 契约（docs/api.md 11）要求：
 * - 连接地址 /api/v1/ws/ranking?token=...
 * - 服务端每 30s 心跳，客户端 60s 收不到应重连
 *
 * 现场网络（尤其手机热点/校园网）一定会抖，所以这里做了三层兜底：
 * 1. 指数退避重连（1s → 8s，带抖动，避免所有人同时重连打崩服务端）
 * 2. 连续失败后同时开启 3s 轮询，页面至少还在动
 * 3. 页面切回前台立刻重连
 */
import { onBeforeUnmount, ref, type Ref } from 'vue'
import { fetchRanking, rankingWebSocketUrl } from './api'
import type { RankItem } from './types'

export type ConnStatus = 'idle' | 'connecting' | 'online' | 'reconnecting' | 'polling'

const HEARTBEAT_TIMEOUT = 60_000
const POLL_INTERVAL = 3_000
const MAX_BACKOFF = 8_000

export function useRanking(token: Ref<string>) {
  const items = ref<RankItem[]>([])
  const updatedAt = ref('')
  const status = ref<ConnStatus>('idle')
  /** 名次变化：正数=上升几名，负数=下降几名 */
  const deltas = ref<Record<number, number>>({})

  let socket: WebSocket | null = null
  let reconnectTimer: number | undefined
  let pollTimer: number | undefined
  let watchdogTimer: number | undefined
  let attempts = 0
  let disposed = false
  const previousRanks = new Map<number, number>()

  function applySnapshot(next: RankItem[], at: string) {
    const nextDeltas: Record<number, number> = {}
    for (const item of next) {
      const previous = previousRanks.get(item.userId)
      if (previous !== undefined && previous !== item.rank) {
        nextDeltas[item.userId] = previous - item.rank
      }
    }
    previousRanks.clear()
    for (const item of next) previousRanks.set(item.userId, item.rank)

    items.value = next
    updatedAt.value = at
    deltas.value = nextDeltas
  }

  function armWatchdog() {
    window.clearTimeout(watchdogTimer)
    watchdogTimer = window.setTimeout(() => {
      // 60s 没有任何消息（含心跳）→ 主动重连
      socket?.close()
    }, HEARTBEAT_TIMEOUT)
  }

  function stopPolling() {
    window.clearInterval(pollTimer)
    pollTimer = undefined
  }

  function startPolling() {
    if (pollTimer !== undefined) return
    status.value = 'polling'
    pollTimer = window.setInterval(async () => {
      try {
        const snapshot = await fetchRanking(token.value)
        applySnapshot(snapshot.items ?? [], snapshot.updatedAt ?? '')
      } catch {
        // 轮询失败就保持现状，等下一次
      }
    }, POLL_INTERVAL)
  }

  function scheduleReconnect() {
    if (disposed) return
    attempts += 1
    status.value = 'reconnecting'
    // 连续失败两次就开轮询，别让大屏一直空着
    if (attempts >= 2) startPolling()

    const backoff = Math.min(1000 * 2 ** (attempts - 1), MAX_BACKOFF)
    const delay = backoff * (0.7 + Math.random() * 0.6)
    window.clearTimeout(reconnectTimer)
    reconnectTimer = window.setTimeout(connect, delay)
  }

  function connect() {
    if (disposed || !token.value) return
    window.clearTimeout(reconnectTimer)

    try {
      socket?.close()
    } catch {
      /* ignore */
    }

    status.value = attempts === 0 ? 'connecting' : 'reconnecting'
    let ws: WebSocket
    try {
      ws = new WebSocket(rankingWebSocketUrl(token.value))
    } catch {
      scheduleReconnect()
      return
    }
    socket = ws

    ws.onopen = () => {
      attempts = 0
      status.value = 'online'
      stopPolling()
      armWatchdog()
    }

    ws.onmessage = (event: MessageEvent<string>) => {
      armWatchdog()
      let message: { type?: string; ts?: string; data?: unknown }
      try {
        message = JSON.parse(event.data)
      } catch {
        return
      }
      if (message.type === 'ranking') {
        const data = message.data as { items?: RankItem[]; updatedAt?: string } | undefined
        applySnapshot(data?.items ?? [], data?.updatedAt ?? message.ts ?? '')
      }
      // heartbeat：只用来重置看门狗，没有其他处理
    }

    ws.onerror = () => {
      ws.close()
    }

    ws.onclose = () => {
      if (socket === ws) socket = null
      scheduleReconnect()
    }
  }

  function handleVisibility() {
    if (document.visibilityState === 'visible' && (!socket || socket.readyState > 1)) {
      attempts = 0
      connect()
    }
  }

  async function primeFromRest() {
    // 先用 REST 拉一版，首屏不用等 WS 握手；WS 建立后会自动覆盖
    if (!token.value) return
    try {
      const snapshot = await fetchRanking(token.value)
      applySnapshot(snapshot.items ?? [], snapshot.updatedAt ?? '')
    } catch {
      // 拉不到就交给 WS 与轮询兜底
    }
  }

  function start() {
    disposed = false
    document.addEventListener('visibilitychange', handleVisibility)
    void primeFromRest()
    connect()
  }

  function dispose() {
    disposed = true
    document.removeEventListener('visibilitychange', handleVisibility)
    window.clearTimeout(reconnectTimer)
    window.clearTimeout(watchdogTimer)
    stopPolling()
    socket?.close()
    socket = null
  }

  onBeforeUnmount(dispose)

  return { items, updatedAt, status, deltas, start, dispose }
}
