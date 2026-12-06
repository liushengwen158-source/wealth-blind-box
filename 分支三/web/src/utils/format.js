// 展示层格式化工具。契约约定：金额/价格为整数（单位：分），费率为小数。

/** 分 -> 元字符串，保留两位小数 */
export function fenToYuan(fen) {
  if (fen === null || fen === undefined || Number.isNaN(Number(fen))) return '--'
  return (Number(fen) / 100).toFixed(2)
}

/** 分 -> 带千分位的金额字符串（元） */
export function fmtMoney(fen) {
  if (fen === null || fen === undefined || Number.isNaN(Number(fen))) return '--'
  const yuan = Number(fen) / 100
  return yuan.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/** 分 -> 带符号金额字符串（元），如 -2000 -> -¥20.00 */
export function fmtSignedYuan(fen) {
  const n = Number(fen)
  if (fen === null || fen === undefined || Number.isNaN(n)) return '--'
  const abs = (Math.abs(n) / 100).toLocaleString('zh-CN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  })
  const sign = n > 0 ? '+' : n < 0 ? '-' : ''
  return `${sign}¥${abs}`
}

/** 收益率小数 -> 百分比字符串，如 -0.01991 -> -1.99% */
export function fmtPct(ratio) {
  if (ratio === null || ratio === undefined || Number.isNaN(Number(ratio))) return '--'
  return (Number(ratio) * 100).toFixed(2) + '%'
}

/** 根据涨跌返回配色语义类名（A 股：涨红跌绿） */
export function trendClass(value) {
  if (value > 0) return 'text-up'
  if (value < 0) return 'text-down'
  return 'text-flat'
}

/** 剩余毫秒 -> mm:ss（超过 1 小时为 hh:mm:ss） */
export function fmtDuration(ms) {
  if (ms === null || ms === undefined) return '--'
  const total = Math.max(0, Math.ceil(Number(ms) / 1000))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const pad = (n) => String(n).padStart(2, '0')
  return h > 0 ? `${pad(h)}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`
}

/** ISO 时间 -> MM-DD HH:mm */
export function fmtTime(iso) {
  if (!iso) return '--'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n) => String(n).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** ISO 时间 -> YYYY-MM-DD HH:mm */
export function fmtDateTime(iso) {
  if (!iso) return '--'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}
