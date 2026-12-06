import { reactive } from 'vue'
import { authApi } from '@/api/modules.js'
import { getToken, setToken, clearToken } from '@/api/http.js'

const USER_KEY = 'wbb_user'

function readStoredUser() {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY) || 'null')
  } catch {
    return null
  }
}

function persistUser(user) {
  if (user) localStorage.setItem(USER_KEY, JSON.stringify(user))
  else localStorage.removeItem(USER_KEY)
}

// 全局轻量状态：当前用户、账户概览、比赛状态、连接情况
export const appState = reactive({
  user: readStoredUser(),
  token: getToken(),
  account: null,
  game: null,
  conn: { status: 'OFFLINE', updatedAt: null }
})

export async function login(payload) {
  const data = await authApi.login(payload)
  setToken(data.token)
  appState.token = data.token
  appState.user = data.user
  persistUser(data.user)
  return data.user
}

export async function fetchMe() {
  appState.user = await authApi.me()
  persistUser(appState.user)
  return appState.user
}

export function logout() {
  clearToken()
  persistUser(null)
  appState.token = ''
  appState.user = null
  appState.account = null
  appState.game = null
}

export function setAccount(account) {
  appState.account = account
}

export function setGame(game) {
  appState.game = game
}

export function setConn(status) {
  appState.conn.status = status
  appState.conn.updatedAt = new Date().toISOString()
}
