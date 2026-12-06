import request from './http.js'

// 2. 认证
export const authApi = {
  login: (payload) => request('POST', '/auth/login', { data: payload }),
  me: () => request('GET', '/auth/me')
}

// 3. 比赛状态与回合
export const gameApi = {
  state: () => request('GET', '/game/state'),
  resultsMe: () => request('GET', '/results/me'),
  equity: () => request('GET', '/account/equity')
}

// 4. 历史事件
export const eventApi = {
  list: (params) => request('GET', '/events', { params }),
  detail: (id) => request('GET', `/events/${id}`)
}

// 5. 行情
export const marketApi = {
  symbols: (params) => request('GET', '/market/symbols', { params }),
  quotes: (symbols) => request('GET', '/market/quotes', { params: { symbols } }),
  kline: (params) => request('GET', '/market/kline', { params })
}

// 6. 交易与账户
export const tradeApi = {
  placeOrder: (payload) => request('POST', '/orders', { data: payload }),
  cancelOrder: (orderId) => request('DELETE', `/orders/${orderId}`),
  orders: (params) => request('GET', '/orders', { params }),
  trades: (params) => request('GET', '/trades', { params }),
  positions: () => request('GET', '/positions'),
  account: () => request('GET', '/account')
}

// 7. 盲盒
export const boxApi = {
  me: () => request('GET', '/boxes/me'),
  open: () => request('POST', '/boxes/open')
}

// 8. 新闻
export const newsApi = {
  list: (params) => request('GET', '/news', { params })
}

// 9. 排行榜
export const rankingApi = {
  list: (params) => request('GET', '/ranking', { params })
}
