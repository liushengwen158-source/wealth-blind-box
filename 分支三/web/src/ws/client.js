// 带心跳检测与自动重连的 WebSocket 封装。
// 契约：服务端每 30 秒发 {"type":"heartbeat"}；客户端 60 秒未收到任何消息应重连。

const HEARTBEAT_TIMEOUT = 60_000
const CHECK_INTERVAL = 10_000
const MAX_BACKOFF = 10_000

export class ReconnectSocket {
  /**
   * @param {() => string} urlBuilder 返回带 token 的完整 ws/wss 地址
   * @param {{ onMessage?: (msg: object) => void, onOpen?: () => void, onClose?: () => void }} handlers
   */
  constructor(urlBuilder, handlers = {}) {
    this.urlBuilder = urlBuilder
    this.handlers = handlers
    this.socket = null
    this.closedByUser = false
    this.backoff = 0
    this.lastMessageAt = Date.now()
    this.watchTimer = null
    this.retryTimer = null
  }

  connect() {
    this.closedByUser = false
    this._open()
  }

  _open() {
    let ws
    try {
      ws = new WebSocket(this.urlBuilder())
    } catch (e) {
      this._scheduleRetry()
      return
    }
    this.socket = ws
    this.lastMessageAt = Date.now()

    ws.onopen = () => {
      this.backoff = 0
      this.handlers.onOpen?.()
    }

    ws.onmessage = (event) => {
      this.lastMessageAt = Date.now()
      let msg
      try {
        msg = JSON.parse(event.data)
      } catch {
        return
      }
      if (msg.type !== 'heartbeat') this.handlers.onMessage?.(msg)
    }

    ws.onclose = () => {
      if (!this.closedByUser) this._scheduleRetry()
      this.handlers.onClose?.()
    }
    ws.onerror = () => ws.close()

    this._startWatchdog()
  }

  _startWatchdog() {
    clearInterval(this.watchTimer)
    this.watchTimer = setInterval(() => {
      if (Date.now() - this.lastMessageAt > HEARTBEAT_TIMEOUT) {
        // 心跳超时：主动断开并触发重连
        try { this.socket?.close() } catch { /* noop */ }
      }
    }, CHECK_INTERVAL)
  }

  _scheduleRetry() {
    clearTimeout(this.retryTimer)
    this.backoff = Math.min(this.backoff * 2 + 1000, MAX_BACKOFF)
    this.retryTimer = setTimeout(() => {
      if (!this.closedByUser) this._open()
    }, this.backoff)
  }

  send(data) {
    if (this.socket?.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(data))
    }
  }

  disconnect() {
    this.closedByUser = true
    clearInterval(this.watchTimer)
    clearTimeout(this.retryTimer)
    try { this.socket?.close() } catch { /* noop */ }
    this.socket = null
  }
}

/** 按契约拼接频道地址 */
export function buildWsUrl(channel, token) {
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${location.host}/api/v1/ws/${channel}?token=${encodeURIComponent(token)}`
}
