<template>
  <div class="page-container lobby">
    <!-- 顶部状态条 -->
    <section class="card status-bar">
      <div class="status-left">
        <el-tag :type="statusTagType" effect="dark" size="large">{{ statusText }}</el-tag>
        <div class="round-info">
          <span class="round-index">第 {{ game?.roundIndex ?? '-' }} 回合</span>
          <span class="round-total">/ 共 {{ game?.totalRounds ?? '-' }} 回合</span>
        </div>
      </div>
      <div class="status-right">
        <span class="sim-date">模拟日期：{{ game?.simDate || '--' }}<Tip term="模拟日期" /></span>
      </div>
    </section>

    <div class="lobby-grid">
      <!-- 当前事件 -->
      <section class="card event-card">
        <h2 class="section-title">当前历史事件</h2>
        <template v-if="game?.event">
          <h3 class="event-title">{{ game.event.title }}</h3>
          <p class="event-intro">
            本轮行情取自这段真实历史，<strong>{{ directionText }}</strong>。在这个背景下买卖股票，比谁的收益更高。
          </p>
          <div class="event-meta">
            <el-tag size="small" type="info">{{ game.event.category }}</el-tag>
            <el-tag size="small" :type="game.event.direction === 'BEAR' ? 'danger' : 'success'">
              {{ game.event.direction === 'BEAR' ? '偏空' : '偏多' }}
            </el-tag>
            <Tip :term="game.event.direction === 'BEAR' ? '偏空' : '偏多'" />
            <span class="event-date">{{ game.event.date }}</span>
          </div>
          <p class="event-summary">{{ game.event.summary }}</p>
          <el-alert
            v-if="game.event.dataQuality === 'DAILY'"
            type="info"
            :closable="false"
            show-icon
            title="本轮只展示每天的走势，看不到当天盘中的分时波动，不影响你的交易。"
            style="margin-top: 12px"
          />
        </template>
        <el-empty v-else description="暂无可展示的事件" />
      </section>

      <!-- 回合倒计时 + 资产概览 -->
      <section class="card overview-card">
        <h2 class="section-title">回合倒计时</h2>
        <div class="countdown">{{ fmtDuration(remainMs) }}</div>
        <p class="countdown-tip">本回合结束后将强制平仓并结算收益<Tip term="强制平仓" /></p>

        <el-divider />

        <div class="asset-grid">
          <div class="asset-item">
            <div class="asset-label">累计资产<Tip term="总资产" /></div>
            <div class="asset-value">¥ {{ fmtMoney(account?.totalAssets) }}</div>
          </div>
          <div class="asset-item">
            <div class="asset-label">累计收益<Tip term="累计收益" /></div>
            <div class="asset-value" :class="trendClass(account?.pnl)">{{ fmtSignedYuan(account?.pnl) }}</div>
          </div>
          <div class="asset-item">
            <div class="asset-label">收益率<Tip term="收益率" /></div>
            <div class="asset-value" :class="trendClass(account?.pnlPct)">{{ fmtPct(account?.pnlPct) }}</div>
          </div>
          <div class="asset-item">
            <div class="asset-label">持仓数量<Tip term="持仓" /></div>
            <div class="asset-value">{{ account?.positionCount ?? '-' }}</div>
          </div>
        </div>
      </section>
    </div>

    <!-- 排行榜速览 -->
    <section class="card ranking-card">
      <h2 class="section-title">排行榜速览</h2>
      <el-table :data="ranking" size="small" stripe :row-class-name="rankRowClass">
        <el-table-column prop="rank" label="名次" width="70" />
        <el-table-column label="昵称" min-width="140">
          <template #default="{ row }">
            <span>{{ row.nickname }}</span>
            <el-tag v-if="isMe(row)" size="small" type="primary" effect="plain" class="me-tag">我</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="累计资产" width="140">
          <template #default="{ row }">¥ {{ fmtMoney(row.totalAssets) }}</template>
        </el-table-column>
        <el-table-column label="收益率" width="120">
          <template #default="{ row }">
            <span :class="trendClass(row.returnPct)">{{ fmtPct(row.returnPct) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="trades" label="交易次数" width="90" />
      </el-table>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { ElNotification } from 'element-plus'
import { gameApi, tradeApi, rankingApi } from '@/api/modules.js'
import { appState, setGame, setAccount } from '@/stores/app.js'
import { fmtDuration, fmtMoney, fmtPct, fmtSignedYuan, trendClass } from '@/utils/format.js'
import Tip from '@/components/Tip.vue'

const game = computed(() => appState.game)
const account = computed(() => appState.account)
const ranking = ref([])
const remainMs = ref(0)
// 记住上一次看到的回合序号，用来判断「刚结算完」并弹出强平提示
const 已知回合 = ref(0)

let timer = null
let pollTimer = null

const statusText = computed(() => {
  // 休市会自动冻结行情和回合计时，这时候不是管理员按了暂停，要说清楚原因
  if (game.value?.status === 'PAUSED' && game.value?.pausedByMarket) return '休市暂停'
  const map = { IDLE: '未开始', RUNNING: '进行中', PAUSED: '已暂停', SETTLED: '已结算' }
  return map[game.value?.status] || '未知'
})
const statusTagType = computed(() => {
  const map = { IDLE: 'info', RUNNING: 'success', PAUSED: 'warning', SETTLED: 'danger' }
  return map[game.value?.status] || 'info'
})
// 给选手的白话说明：当前这轮历史行情整体是涨还是跌
const directionText = computed(() => {
  return game.value?.event?.direction === 'BEAR'
    ? '整体偏跌，多数股票在走低'
    : '整体偏涨，多数股票在走高'
})

async function refreshGame() {
  try {
    const state = await gameApi.state()
    const 上一回合 = 已知回合.value
    setGame(state)
    remainMs.value = state.roundRemainMs ?? 0
    // 回合序号变大 = 上一回合已经结算，给选手一个明确提示，别以为是持仓丢了
    if (上一回合 && state.roundIndex > 上一回合) {
      ElNotification({
        title: `第 ${上一回合} 回合已结算`,
        message: '系统已按最后价强制平仓，成交记录可在「持仓 → 成交」里查看。',
        type: 'warning',
        duration: 8000
      })
    }
    已知回合.value = state.roundIndex
  } catch {
    /* 大厅轮询失败不打断页面，等待下次重连 */
  }
}

async function refreshAccount() {
  try {
    const acc = await tradeApi.account()
    setAccount(acc)
  } catch {
    /* noop */
  }
}

async function refreshRanking() {
  try {
    const data = await rankingApi.list({ limit: 5 })
    ranking.value = data.items || []
  } catch {
    /* noop */
  }
}

// 排行榜中高亮当前选手，避免选手找不到自己的名次
function isMe(row) {
  return Boolean(appState.user && Number(row.userId) === Number(appState.user.id))
}

function rankRowClass({ row }) {
  return isMe(row) ? 'rank-row-me' : ''
}

onMounted(() => {
  refreshGame()
  refreshAccount()
  refreshRanking()
  // 本地每秒递减倒计时，服务端状态每 5 秒回源校正
  timer = setInterval(() => {
    // 仅比赛进行中本地递减；暂停/结算时倒计时冻结，等待服务端回源
    if (appState.game?.status === 'RUNNING') {
      remainMs.value = Math.max(0, remainMs.value - 1000)
    }
  }, 1000)
  pollTimer = setInterval(() => {
    refreshGame()
    refreshAccount()
    refreshRanking()
  }, 5000)
})

onBeforeUnmount(() => {
  clearInterval(timer)
  clearInterval(pollTimer)
})
</script>

<style scoped>
.lobby {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.status-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.status-left {
  display: flex;
  align-items: center;
  gap: 16px;
}
.round-index {
  font-weight: 600;
  font-size: 16px;
}
.round-total {
  color: var(--color-text-secondary);
}
.sim-date {
  color: var(--color-text-secondary);
  font-size: 14px;
}

.lobby-grid {
  display: grid;
  grid-template-columns: 1.4fr 1fr;
  gap: 16px;
}

.event-title {
  margin: 0 0 12px;
  font-size: 20px;
}
.event-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}
.event-date {
  color: var(--color-text-secondary);
  font-size: 13px;
}
.event-summary {
  margin: 0;
  line-height: 1.8;
  color: var(--color-text);
}
.event-intro {
  margin: 0 0 12px;
  line-height: 1.7;
  color: var(--color-text);
  font-size: 14px;
}

.countdown {
  font-size: 40px;
  font-weight: 700;
  letter-spacing: 2px;
  color: var(--color-primary);
  text-align: center;
}
.countdown-tip {
  text-align: center;
  color: var(--color-text-muted);
  font-size: 12px;
  margin: 8px 0 0;
}

.asset-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 16px;
}
.asset-label {
  font-size: 13px;
  color: var(--color-text-secondary);
  margin-bottom: 4px;
}
.asset-value {
  font-size: 18px;
  font-weight: 600;
}

.me-tag {
  margin-left: 6px;
}

:deep(.rank-row-me) {
  --el-table-tr-bg-color: var(--color-primary-soft);
  font-weight: 600;
}

@media (max-width: 768px) {
  .lobby-grid {
    grid-template-columns: 1fr;
  }
}
</style>
