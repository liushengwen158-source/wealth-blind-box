// 内置 Mock 数据：字段与 docs/api.md 契约保持一致。
// 金额/价格为整数（分），数量为整数股，费率为小数。

export const mockUser = {
  id: 12,
  studentNo: '20260001',
  nickname: '小王',
  role: 'PLAYER',
  status: 'ACTIVE'
}

export const mockGameState = {
  status: 'RUNNING',
  roundIndex: 2,
  totalRounds: 12,
  roundRemainMs: 240000,
  simDate: '2015-06-15',
  serverNow: new Date().toISOString(),
  event: {
    id: 'EV201506_LEVERAGE_CRASH',
    title: '2015 年 6 月去杠杆股灾',
    date: '2015-06-12',
    category: 'CRISIS',
    summary: '清查场外配资，杠杆资金撤离，指数快速回落。',
    direction: 'BEAR',
    dataQuality: 'DAILY'
  }
}

export const mockAccount = {
  initialCash: 100000000,
  cash: 95000000,
  frozenCash: 0,
  marketValue: 4800000,
  totalAssets: 99800000,
  pnl: -200000,
  pnlPct: -0.002,
  positionCount: 1
}

export const mockPositions = {
  items: [
    {
      symbol: '600030',
      name: '中信证券',
      quantity: 200,
      availableQty: 0,
      avgCost: 2480,
      last: 2490,
      marketValue: 498000,
      pnl: 2000,
      pnlPct: 0.004
    },
    {
      symbol: '601688',
      name: '华泰证券',
      quantity: 100,
      availableQty: 100,
      avgCost: 1830,
      last: 1805,
      marketValue: 180500,
      pnl: -2500,
      pnlPct: -0.0137
    }
  ]
}

export const mockOrders = {
  items: [
    {
      orderId: 'ORD20261104123456',
      clientOrderId: 'u12-20261104-0001',
      symbol: '600030',
      side: 'BUY',
      type: 'LIMIT',
      price: 2480,
      quantity: 100,
      filledQty: 100,
      status: 'FILLED',
      rejectReason: null,
      createdAt: '2026-11-04T19:24:00+08:00'
    },
    {
      orderId: 'ORD20261104123457',
      clientOrderId: 'u12-20261104-0002',
      symbol: '601688',
      side: 'SELL',
      type: 'LIMIT',
      price: 1820,
      quantity: 100,
      filledQty: 0,
      status: 'PENDING',
      rejectReason: null,
      createdAt: '2026-11-04T19:26:00+08:00'
    }
  ],
  page: 1,
  pageSize: 20,
  total: 2
}

export const mockTrades = {
  items: [
    {
      tradeId: 'TRD20261104123456',
      orderId: 'ORD20261104123456',
      symbol: '600030',
      side: 'BUY',
      price: 2480,
      quantity: 100,
      amount: 248000,
      fee: 744,
      tax: 0,
      transferFee: 2,
      ts: '2026-11-04T19:24:01+08:00'
    }
  ],
  page: 1,
  pageSize: 20,
  total: 1
}

export const mockSymbols = {
  items: [
    { symbol: '600030', name: '中信证券', sector: '证券', lotSize: 100, prevClose: 2450, limitUp: 2695, limitDown: 2205, tradable: true },
    { symbol: '601688', name: '华泰证券', sector: '证券', lotSize: 100, prevClose: 1830, limitUp: 2013, limitDown: 1647, tradable: true },
    { symbol: '300059', name: '东方财富', sector: '互联网金融', lotSize: 100, prevClose: 1620, limitUp: 1782, limitDown: 1458, tradable: true },
    { symbol: '600519', name: '贵州茅台', sector: '白酒', lotSize: 100, prevClose: 158000, limitUp: 173800, limitDown: 142200, tradable: false }
  ]
}

export const mockQuotes = {
  items: [
    { symbol: '600030', last: 2480, open: 2450, high: 2495, low: 2432, change: 30, changePct: 0.0122, volume: 1200000, ts: '2015-06-15T10:29:00+08:00' },
    { symbol: '601688', last: 1805, open: 1830, high: 1838, low: 1800, change: -25, changePct: -0.0137, volume: 860000, ts: '2015-06-15T10:29:00+08:00' },
    { symbol: '300059', last: 1655, open: 1620, high: 1660, low: 1610, change: 35, changePct: 0.0216, volume: 2100000, ts: '2015-06-15T10:29:00+08:00' },
    { symbol: '600519', last: 156000, open: 158000, high: 158500, low: 155000, change: -2000, changePct: -0.0127, volume: 32000, ts: '2015-06-15T10:29:00+08:00' }
  ]
}

// 生成 2015-06-15 当日 09:30 起的 1 分钟 K 线（Mock 用，价格单位仍为分）
function isoAt(date) {
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:00+08:00`
}

function buildKline(symbol) {
  const bars = []
  const seed = symbol.charCodeAt(3) % 5
  let close = 2440 + seed * 10
  const base = new Date('2015-06-15T09:30:00+08:00')
  for (let i = 0; i < 60; i++) {
    const open = close
    // 早盘冲高后回落，尾盘小幅反弹，贴近“去杠杆”当日的震荡走势
    const wave = Math.sin(i / 6) * 7 + (i < 25 ? 0.8 : -1.1) + (i > 48 ? 1.4 : 0)
    close = Math.round(open + wave)
    const high = Math.max(open, close) + 2 + (i % 3)
    const low = Math.min(open, close) - 2 - (i % 4)
    bars.push({
      ts: isoAt(new Date(base.getTime() + i * 60000)),
      open,
      high,
      low,
      close,
      volume: 8000 + (i % 9) * 1200
    })
  }
  return bars
}

export function mockKline(symbol) {
  return { symbol, period: '1d', bars: buildKline(symbol) }
}

export const mockBox = {
  box: {
    id: 3,
    status: 'UNOPENED',
    seedHash: '9f2c…',
    card: null
  }
}

export const mockNews = {
  items: [
    {
      id: 'N20150615001',
      eventId: 'EV201506_LEVERAGE_CRASH',
      ts: '2015-06-15T09:35:00+08:00',
      title: '监管要求券商自查场外配资',
      summary: '杠杆资金开始撤离，市场情绪转弱。',
      isHistorical: true,
      source: '历史事件摘要'
    },
    {
      id: 'N20150615002',
      eventId: 'EV201506_LEVERAGE_CRASH',
      ts: '2015-06-15T10:05:00+08:00',
      title: '两市早盘震荡回落',
      summary: '周期与金融板块承压，成长题材分化。',
      isHistorical: true,
      source: '历史事件摘要'
    }
  ]
}

export const mockRanking = {
  items: [
    { rank: 1, userId: 8, nickname: '小李', totalAssets: 112000000, returnPct: 0.12, roundReturnPct: 0.035, trades: 12 },
    { rank: 2, userId: 5, nickname: '小陈', totalAssets: 105300000, returnPct: 0.053, roundReturnPct: 0.012, trades: 7 },
    { rank: 3, userId: 12, nickname: '小王', totalAssets: 99800000, returnPct: -0.002, roundReturnPct: -0.01, trades: 3 },
    { rank: 4, userId: 21, nickname: '小赵', totalAssets: 97600000, returnPct: -0.024, roundReturnPct: -0.018, trades: 5 }
  ],
  updatedAt: '2026-11-04T19:25:00+08:00'
}

export const mockEquity = {
  points: [
    { ts: '2026-11-04T19:00:00+08:00', totalAssets: 100000000 },
    { ts: '2026-11-04T19:05:00+08:00', totalAssets: 100400000 },
    { ts: '2026-11-04T19:10:00+08:00', totalAssets: 100100000 },
    { ts: '2026-11-04T19:15:00+08:00', totalAssets: 101200000 },
    { ts: '2026-11-04T19:20:00+08:00', totalAssets: 100800000 },
    { ts: '2026-11-04T19:25:00+08:00', totalAssets: 99800000 }
  ]
}

export const mockResults = {
  rounds: [
    {
      roundIndex: 1,
      eventId: 'EV201506_LEVERAGE_CRASH',
      startEquity: 100000000,
      endEquity: 102000000,
      pnl: 2000000,
      pnlPct: 0.02,
      forcedClose: true
    }
  ],
  final: { totalAssets: 99800000, totalReturnPct: -0.002 }
}

