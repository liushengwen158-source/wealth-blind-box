<script setup lang="ts">
import { ref } from 'vue'
import RankingBoard from './views/RankingBoard.vue'
import { login } from './api'
import type { LoginResult } from './types'

const STORAGE_KEY = 'wb.ranking.token'
const USER_KEY = 'wb.ranking.user'

/** 大屏场景可以直接用 ?token=xxx 打开，跳过登录 */
const urlToken = new URLSearchParams(window.location.search).get('token') ?? ''

const token = ref(urlToken || localStorage.getItem(STORAGE_KEY) || '')
const nickname = ref('')
const me = ref<number | null>(readUserId())
const loading = ref(false)
const error = ref('')

function readUserId(): number | null {
  try {
    const raw = localStorage.getItem(USER_KEY)
    if (raw) return JSON.parse(raw).id as number
  } catch {
    // 忽略损坏的本地缓存
  }
  // 大屏用 ?token= 打开时没有本地用户，直接从 JWT 载荷里取 sub
  return userIdFromToken(urlToken || localStorage.getItem(STORAGE_KEY) || '')
}

function userIdFromToken(value: string): number | null {
  try {
    const payload = value.split('.')[1]
    if (!payload) return null
    const normalized = payload.replace(/-/g, '+').replace(/_/g, '/')
    const sub = JSON.parse(atob(normalized)).sub
    return sub === undefined ? null : Number(sub)
  } catch {
    return null
  }
}

function remember(result: LoginResult) {
  token.value = result.token
  me.value = result.user.id
  localStorage.setItem(STORAGE_KEY, result.token)
  localStorage.setItem(USER_KEY, JSON.stringify(result.user))
  if (urlToken) {
    // 用 URL 进来的不写 localStorage 也能用，但保留会话方便刷新
  }
}

async function handleLogin() {
  const name = nickname.value.trim()
  if (!name) {
    error.value = '先输入昵称'
    return
  }
  loading.value = true
  error.value = ''
  try {
    remember(await login(name))
  } catch (exc) {
    error.value = exc instanceof Error ? exc.message : '登录失败，请重试'
  } finally {
    loading.value = false
  }
}

function switchAccount() {
  token.value = ''
  me.value = null
  localStorage.removeItem(STORAGE_KEY)
  localStorage.removeItem(USER_KEY)
  const url = new URL(window.location.href)
  url.searchParams.delete('token')
  window.history.replaceState({}, '', url)
}
</script>

<template>
  <div class="shell">
    <RankingBoard v-if="token" :token="token" :me="me" />
    <button v-if="token && me" class="switch" type="button" @click="switchAccount">切换账号</button>

    <div v-if="!token" class="login">
      <p class="login__eyebrow">WEALTH BLIND BOX</p>
      <h1>实时排行榜</h1>
      <p class="login__sub">输入昵称进入观榜，所有选手看到同一份榜单</p>

      <form class="login__form" @submit.prevent="handleLogin">
        <el-input
          v-model="nickname"
          size="large"
          placeholder="例如：小王"
          maxlength="12"
          clearable
          @keyup.enter="handleLogin"
        />
        <el-button type="primary" size="large" :loading="loading" @click="handleLogin">
          进入榜单
        </el-button>
      </form>

      <p v-if="error" class="login__error">{{ error }}</p>
      <p class="login__hint">比赛进行中请勿刷新页面，断线会自动重连</p>
    </div>
  </div>
</template>

<style scoped>
.shell {
  min-height: 100vh;
}

.login {
  width: min(420px, calc(100% - 40px));
  margin: 0 auto;
  padding-top: 18vh;
  text-align: center;
}

.login__eyebrow {
  margin: 0 0 10px;
  font-size: 12px;
  letter-spacing: 0.2em;
  color: var(--wb-accent);
  font-weight: 600;
}

.login h1 {
  margin: 0;
  font-size: 34px;
  color: var(--wb-ink);
}

.login__sub {
  margin: 10px 0 26px;
  color: var(--wb-muted);
  font-size: 14px;
}

.login__form {
  display: flex;
  gap: 10px;
}

.login__form :deep(.el-input) {
  flex: 1;
}

.login__error {
  margin: 12px 0 0;
  color: #dc2626;
  font-size: 13px;
}

.login__hint {
  margin: 18px 0 0;
  font-size: 12px;
  color: var(--wb-muted);
}

.switch {
  position: fixed;
  right: 20px;
  bottom: 20px;
  padding: 8px 14px;
  border-radius: 999px;
  border: 1px solid var(--wb-line);
  background: rgba(255, 255, 255, 0.9);
  color: var(--wb-muted);
  font-size: 12px;
  cursor: pointer;
  backdrop-filter: blur(6px);
}

.switch:hover {
  color: var(--wb-accent);
  border-color: var(--wb-accent);
}
</style>
