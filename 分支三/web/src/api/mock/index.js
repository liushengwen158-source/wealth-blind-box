// Mock 适配器：在没有后端时按契约返回示例数据，联调后切换 VITE_USE_MOCK=false。
import {
  mockUser, mockGameState, mockAccount, mockPositions, mockOrders, mockTrades,
  mockSymbols, mockQuotes, mockKline, mockBox, mockNews, mockRanking, mockEquity, mockResults
} from './data.js'

const clone = (v) => JSON.parse(JSON.stringify(v))

// Mock 内存会话：登录后记住当前选手，/auth/me 返回同一用户，避免昵称被默认值覆盖
let sessionUser = null

function ok(data) {
  return Promise.resolve({ code: 0, message: 'ok', data: clone(data) })
}

function fail(code, message, httpStatus = 422) {
  const err = new Error(message)
  err.code = code
  err.message = message
  err.httpStatus = httpStatus
  return Promise.reject(err)
}

/**
 * 统一 Mock 入口
 * @param {string} method
 * @param {string} url 不含 /api/v1 前缀
 * @param {object} [query]
 * @param {object} [body]
 */
export function mockRequest(method, url, query = {}, body = {}) {
  const m = method.toUpperCase()

  switch (url) {
    case '/auth/login':
      if (!body.studentNo || !body.nickname) return fail('AUTH_INVALID', '学号或昵称不能为空', 401)
      sessionUser = { ...mockUser, studentNo: body.studentNo.trim(), nickname: body.nickname.trim() }
      return ok({
        token: 'mock-token-' + Date.now(),
        user: sessionUser
      })

    case '/auth/me': {
      let stored = null
      try {
        stored = JSON.parse(localStorage.getItem('wbb_user') || 'null')
      } catch {
        stored = null
      }
      return ok(sessionUser || stored || mockUser)
    }

    case '/game/state':
      return ok(mockGameState)

    case '/results/me':
      return ok(mockResults)

    case '/account/equity':
      return ok(mockEquity)

    case '/events':
      return ok({ items: [], page: 1, pageSize: 20, total: 0 })

    case '/market/symbols':
      return ok(mockSymbols)

    case '/market/quotes':
      return ok(mockQuotes)

    case '/market/kline':
      return ok(mockKline(query.symbol || '600030'))

    case '/orders':
      if (m === 'POST') {
        if (!body.clientOrderId) return fail('DUPLICATE_CLIENT_ORDER_ID', '缺少 clientOrderId', 409)
        return ok({
          orderId: 'ORD' + Date.now(),
          status: 'FILLED',
          filledQty: body.quantity,
          avgPrice: body.price,
          fee: 744,
          tax: body.side === 'SELL' ? 124 : 0,
          transferFee: 2
        })
      }
      return ok(mockOrders)

    case '/trades':
      return ok(mockTrades)

    case '/positions':
      return ok(mockPositions)

    case '/account':
      return ok(mockAccount)

    case '/boxes/me':
      return ok(mockBox)

    case '/boxes/open':
      return ok({
        boxId: 3,
        card: {
          code: 'NO_COMMISSION',
          name: '免佣卡',
          rarity: 'RARE',
          description: '本场前 3 笔交易免佣金',
          effect: { type: 'FEE_FREE', tradeCount: 3 }
        },
        seed: 'a1b2c3'
      })

    case '/news':
      return ok(mockNews)

    case '/ranking':
      return ok(mockRanking)

    default:
      if (url.startsWith('/orders/')) {
        // 撤单
        return ok({ orderId: url.split('/').pop(), status: 'CANCELED' })
      }
      return fail('NOT_FOUND', `Mock 未匹配接口: ${m} ${url}`, 404)
  }
}
