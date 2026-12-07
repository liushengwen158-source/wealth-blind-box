<template>
  <div class="layout">
    <header class="layout-header">
      <div class="header-inner">
        <div class="brand">
          <el-icon :size="22" color="var(--color-primary)"><Coin /></el-icon>
          <span>财富盲盒 · 选手端</span>
        </div>

        <nav class="desktop-nav">
          <router-link v-for="item in navItems" :key="item.path" :to="item.path" class="nav-link">
            {{ item.title }}
          </router-link>
        </nav>

        <div class="header-right">
          <el-tag :type="connTagType" size="small" effect="plain">{{ connText }}</el-tag>
          <el-dropdown v-if="appState.user" trigger="click">
            <span class="user-chip">
              <el-icon><User /></el-icon>
              {{ appState.user.nickname }}
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item @click="onLogout">退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </div>
    </header>

    <main class="layout-main">
      <router-view />
    </main>

    <nav class="mobile-tabbar">
      <router-link v-for="item in navItems" :key="item.path" :to="item.path" class="tab-item">
        <el-icon :size="20"><component :is="item.icon" /></el-icon>
        <span>{{ item.title }}</span>
      </router-link>
    </nav>
  </div>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { appState, fetchMe, logout } from '@/stores/app.js'
import { USE_MOCK } from '@/api/http.js'
import { tradeApi } from '@/api/modules.js'
import { ReconnectSocket, buildWsUrl } from '@/ws/client.js'

const router = useRouter()

const navItems = [
  { path: '/lobby', title: '大厅', icon: 'HomeFilled' },
  { path: '/trade', title: '交易', icon: 'TrendCharts' },
  { path: '/portfolio', title: '持仓', icon: 'Briefcase' },
  { path: '/box', title: '盲盒', icon: 'Present' },
  { path: '/news', title: '新闻', icon: 'Bell' },
  { path: '/equity', title: '资产', icon: 'PieChart' }
]

const connText = computed(() => {
  if (USE_MOCK) return '模拟数据'
  return { ONLINE: '已连接', OFFLINE: '未连接' }[appState.conn.status] || appState.conn.status
})
const connTagType = computed(() => {
  if (USE_MOCK) return 'info'
  return appState.conn.status === 'ONLINE' ? 'success' : 'danger'
})

let sockets = []

async function bootstrap() {
  try {
    await fetchMe()
  } catch (e) {
    // 只有认证失败才退出登录；网络异常/5xx 不应把选手踢回登录页
    if (e.httpStatus === 401) {
      logout()
      router.replace({ name: 'login' })
      return
    }
    ElMessage.error('网络异常，部分数据可能无法加载')
  }
  // 拉取账户与比赛概览，供大厅与头部展示
  tradeApi.account().then((acc) => (appState.account = acc)).catch(() => {})
}

function connectRealtime() {
  if (USE_MOCK) return
  const token = appState.token
  // 比赛状态 / 个人账户变化两条频道，断线由 ReconnectSocket 自动重连
  sockets = ['game', 'me'].map((channel) => {
    const sock = new ReconnectSocket(() => buildWsUrl(channel, token), {
      onOpen: () => {
        appState.conn.status = 'ONLINE'
        appState.conn.updatedAt = new Date().toISOString()
      },
      onClose: () => {
        appState.conn.status = 'OFFLINE'
        appState.conn.updatedAt = new Date().toISOString()
      }
    })
    sock.connect()
    return sock
  })
}

function onLogout() {
  logout()
  router.replace({ name: 'login' })
}

onMounted(() => {
  bootstrap()
  connectRealtime()
})

onBeforeUnmount(() => {
  sockets.forEach((s) => s.disconnect())
})
</script>

<style scoped>
.layout {
  min-height: 100%;
  display: flex;
  flex-direction: column;
}

.layout-header {
  position: sticky;
  top: 0;
  z-index: 100;
  background: var(--color-card);
  border-bottom: 1px solid var(--color-border);
}

.header-inner {
  max-width: 1200px;
  margin: 0 auto;
  height: var(--nav-height);
  padding: 0 24px;
  display: flex;
  align-items: center;
  gap: 24px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 700;
  font-size: 17px;
}

.desktop-nav {
  display: flex;
  gap: 4px;
  flex: 1;
}

.nav-link {
  padding: 8px 14px;
  border-radius: var(--radius-sm);
  color: var(--color-text-secondary);
  text-decoration: none;
  font-size: 14px;
}
.nav-link:hover {
  background: var(--color-primary-soft);
  color: var(--color-primary);
}
.nav-link.router-link-active {
  background: var(--color-primary-soft);
  color: var(--color-primary);
  font-weight: 600;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.user-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
  color: var(--color-text);
  font-size: 14px;
}

.layout-main {
  flex: 1;
}

.mobile-tabbar {
  display: none;
}

@media (max-width: 768px) {
  .desktop-nav {
    display: none;
  }
  .header-inner {
    padding: 0 12px;
  }
  .mobile-tabbar {
    position: fixed;
    left: 0;
    right: 0;
    bottom: 0;
    display: flex;
    background: var(--color-card);
    border-top: 1px solid var(--color-border);
    padding-bottom: env(safe-area-inset-bottom);
    z-index: 100;
  }
  .tab-item {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    padding: 8px 0;
    font-size: 11px;
    color: var(--color-text-secondary);
    text-decoration: none;
  }
  .tab-item.router-link-active {
    color: var(--color-primary);
  }
}
</style>
