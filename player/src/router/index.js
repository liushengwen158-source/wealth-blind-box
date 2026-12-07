import { createRouter, createWebHistory } from 'vue-router'
import { getToken } from '@/api/http.js'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'login', component: () => import('@/views/Login.vue'), meta: { public: true } },
    {
      path: '/',
      component: () => import('@/layouts/PlayerLayout.vue'),
      children: [
        { path: '', redirect: '/lobby' },
        { path: 'lobby', name: 'lobby', component: () => import('@/views/Lobby.vue'), meta: { title: '比赛大厅' } },
        { path: 'trade', name: 'trade', component: () => import('@/views/Trade.vue'), meta: { title: '交易大厅' } },
        { path: 'portfolio', name: 'portfolio', component: () => import('@/views/Portfolio.vue'), meta: { title: '持仓 / 委托 / 成交' } },
        { path: 'box', name: 'box', component: () => import('@/views/Box.vue'), meta: { title: '财富盲盒' } },
        { path: 'news', name: 'news', component: () => import('@/views/News.vue'), meta: { title: '新闻快讯' } },
        { path: 'equity', name: 'equity', component: () => import('@/views/Equity.vue'), meta: { title: '资产曲线' } },
        { path: 'ranking', name: 'ranking', component: () => import('@/views/Ranking.vue'), meta: { title: '实时排行榜' } },
        {
          path: 'market',
          name: 'market',
          component: () => import('@/views/MarketReplay.vue'),
          meta: { title: '历史行情回放', full: true }
        }
      ]
    },
    { path: '/:pathMatch(.*)*', redirect: '/lobby' }
  ]
})

router.beforeEach((to) => {
  if (!to.meta.public && !getToken()) {
    return { name: 'login' }
  }
  if (to.name === 'login' && getToken()) {
    return { name: 'lobby' }
  }
  return true
})

router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} · 财富盲盒` : '财富盲盒 · 选手端'
})

export default router
