/** 展示格式化：金额一律从"分"转"元"，百分比保留两位。 */

const yuanFormatter = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

export function yuan(fen: number): string {
  if (!Number.isFinite(fen)) return '—'
  return yuanFormatter.format(fen / 100)
}

/** 大屏用：超过 100 万时压缩成"172.72 万"，避免数字太长挤爆一行 */
export function yuanCompact(fen: number): string {
  if (!Number.isFinite(fen)) return '—'
  const value = fen / 100
  if (Math.abs(value) < 1_000_000) return yuan(fen)
  return `${(value / 10_000).toFixed(2)} 万`
}

export function pct(value: number): string {
  if (!Number.isFinite(value)) return '—'
  const sign = value > 0 ? '+' : ''
  return `${sign}${(value * 100).toFixed(2)}%`
}

export function toneClass(value: number): string {
  if (value > 0) return 'up'
  if (value < 0) return 'down'
  return 'flat'
}

/** 头像文字：去掉"选手/玩家"这类公共前缀，"选手26"显示"26"，"小王"显示"小" */
export function avatarText(name: string): string {
  const trimmed = (name || '?').trim()
  const cleaned = trimmed.replace(/^(选手|玩家|用户|测试|压测)+/, '').trim() || trimmed
  if (/^[A-Za-z0-9]/.test(cleaned)) return cleaned.slice(0, 2).toUpperCase()
  return cleaned.slice(0, 1)
}

export function clockTime(iso: string): string {
  if (!iso) return '--:--:--'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '--:--:--'
  return date.toLocaleTimeString('zh-CN', { hour12: false })
}
