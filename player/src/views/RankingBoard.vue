<script setup lang="ts">
import { computed, onMounted, type Ref } from 'vue'
import { useRanking } from '../useRanking'
import { avatarText, clockTime, pct, toneClass, yuan, yuanCompact } from '../format'
import type { RankItem } from '../types'

const props = defineProps<{
  token: string
  /** 当前登录选手，用于高亮自己那一行 */
  me?: number | null
}>()

const tokenRef = computed(() => props.token) as Ref<string>
const { items, updatedAt, status, deltas, start } = useRanking(tokenRef)

onMounted(start)

const STATUS_TEXT: Record<string, string> = {
  idle: '待连接',
  connecting: '连接中',
  online: '实时推送',
  reconnecting: '重连中',
  polling: '轮询兜底',
}

const statusKind = computed(() => {
  if (status.value === 'online') return 'ok'
  if (status.value === 'reconnecting' || status.value === 'polling') return 'warn'
  return 'idle'
})

const top3 = computed(() => items.value.slice(0, 3))
/** 领奖台从左到右：亚军、冠军、季军 */
const podium = computed(() => {
  const [first, second, third] = top3.value
  return [second, first, third].filter(Boolean) as RankItem[]
})

const updatedClock = computed(() => clockTime(updatedAt.value))

function deltaText(delta: number): string {
  return delta > 0 ? `↑${delta}` : `↓${Math.abs(delta)}`
}

function deltaClass(delta: number): string {
  return delta > 0 ? 'up' : 'down'
}

function podiumClass(item?: RankItem): string {
  return item ? `podium__card--rank${item.rank}` : ''
}
</script>

<template>
  <div class="board">
    <header class="board__head">
      <div class="board__title">
        <p class="eyebrow">WEALTH BLIND BOX · LIVE</p>
        <h1>实时排行榜</h1>
        <p class="sub">个人总榜 · 全场共用同一份榜单 · 按累计收益率排名，并列比最大回撤与交易次数</p>
      </div>

      <div class="board__meta">
        <span class="status" :class="`status--${statusKind}`">
          <i class="dot" />
          {{ STATUS_TEXT[status] ?? '未知状态' }}
        </span>
        <dl class="meta">
          <div>
            <dt>参赛人数</dt>
            <dd>{{ items.length }}</dd>
          </div>
          <div>
            <dt>更新于</dt>
            <dd class="mono">{{ updatedClock }}</dd>
          </div>
        </dl>
      </div>
    </header>

    <section v-if="podium.length === 3" class="podium" aria-label="前三名">
      <article
        v-for="item in podium"
        :key="item.userId"
        class="podium__card"
        :class="[podiumClass(item), { 'podium__card--me': item.userId === me }]"
      >
        <span class="podium__crown">{{ item.rank === 1 ? '冠军' : item.rank === 2 ? '亚军' : '季军' }}</span>
        <div class="podium__who">
          <span class="avatar avatar--lg">{{ avatarText(item.nickname) }}</span>
          <h2 class="podium__name">{{ item.nickname }}</h2>
        </div>
        <p class="podium__assets mono">{{ yuanCompact(item.totalAssets) }}</p>
        <p class="podium__pct mono" :class="toneClass(item.returnPct)">{{ pct(item.returnPct) }}</p>
      </article>
    </section>

    <section class="sheet">
      <div class="sheet__head">
        <span>名次</span>
        <span>选手</span>
        <span class="num">总资产（元）</span>
        <span class="num hide-sm">累计收益率</span>
        <span class="num hide-sm">本回合</span>
        <span class="num hide-sm">交易次数</span>
      </div>

      <TransitionGroup name="row" tag="div" class="sheet__body">
        <div
          v-for="item in items"
          :key="item.userId"
          class="row"
          :class="{ 'row--me': item.userId === me, 'row--top': item.rank <= 3 }"
        >
          <span class="row__rank">
            <b :class="`rank rank--${Math.min(item.rank, 4)}`">{{ item.rank }}</b>
            <em v-if="deltas[item.userId]" class="delta" :class="deltaClass(deltas[item.userId])">
              {{ deltaText(deltas[item.userId]) }}
            </em>
          </span>

          <span class="row__name">
            <i class="avatar avatar--sm">{{ avatarText(item.nickname) }}</i>
            <span class="row__who">
              <span class="row__nickname">
                {{ item.nickname }}
                <small v-if="item.userId === me" class="badge">你</small>
              </span>
              <span class="row__pct-sm num" :class="toneClass(item.returnPct)">{{ pct(item.returnPct) }}</span>
            </span>
          </span>

          <span class="num mono">{{ yuan(item.totalAssets) }}</span>
          <span class="num mono hide-sm" :class="toneClass(item.returnPct)">{{ pct(item.returnPct) }}</span>
          <span class="num mono hide-sm" :class="toneClass(item.roundReturnPct)">
            {{ pct(item.roundReturnPct) }}
          </span>
          <span class="num mono hide-sm">{{ item.trades }}</span>
        </div>
      </TransitionGroup>

      <el-empty v-if="!items.length" description="榜单准备中，开赛后自动刷新" :image-size="88" />
    </section>

    <footer class="board__foot">
      <span>WebSocket 实时推送，最多每秒更新一次；断线后自动重连并临时切到 3 秒轮询</span>
      <span v-if="status === 'polling'" class="board__warn">当前为轮询兜底，数据可能略有延迟</span>
    </footer>
  </div>
</template>

<style scoped>
.board {
  width: min(1180px, 100% - 32px);
  margin: 0 auto;
  padding: 40px 0 56px;
  display: flex;
  flex-direction: column;
  gap: 24px;
}

/* ---------------- 头部 ---------------- */
.board__head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
  flex-wrap: wrap;
}

.eyebrow {
  margin: 0 0 6px;
  font-size: 12px;
  letter-spacing: 0.18em;
  color: var(--wb-accent);
  font-weight: 600;
}

.board__title {
  min-width: 0;
  flex: 1 1 320px;
}

.board__title h1 {
  margin: 0;
  font-size: clamp(28px, 3.4vw, 40px);
  letter-spacing: -0.02em;
  color: var(--wb-ink);
}

.sub {
  margin: 8px 0 0;
  color: var(--wb-muted);
  font-size: 13px;
}

.board__meta {
  display: flex;
  align-items: center;
  gap: 20px;
  flex-wrap: wrap;
}

.status {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 14px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 600;
  background: #eef2f7;
  color: #475569;
}

.status .dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: currentColor;
}

.status--ok {
  background: #e8f7ef;
  color: #0f9d58;
}

.status--ok .dot {
  box-shadow: 0 0 0 0 rgba(15, 157, 88, 0.45);
  animation: pulse 2s infinite;
}

.status--warn {
  background: #fdf2e3;
  color: #b45309;
}

.status--idle {
  background: #eef2f7;
  color: #64748b;
}

.meta {
  display: flex;
  gap: 24px;
  margin: 0;
}

.meta dt {
  font-size: 12px;
  color: var(--wb-muted);
}

.meta dd {
  margin: 2px 0 0;
  font-size: 18px;
  font-weight: 700;
  color: var(--wb-ink);
}

/* ---------------- 领奖台 ---------------- */
.podium {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}

.podium__card {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 26px 18px 22px;
  border-radius: 20px;
  background: #fff;
  border: 1px solid var(--wb-line);
  box-shadow: var(--wb-shadow);
  transition: transform 0.4s cubic-bezier(0.2, 0.8, 0.2, 1);
}

.podium__card--rank1 {
  background: linear-gradient(180deg, #fff8e6 0%, #ffffff 58%);
  border-color: #f5d68a;
  transform: translateY(-10px);
}

.podium__card--rank2 {
  background: linear-gradient(180deg, #f4f7fb 0%, #ffffff 58%);
}

.podium__card--rank3 {
  background: linear-gradient(180deg, #fdf1e8 0%, #ffffff 58%);
}

.podium__card--me {
  outline: 2px solid var(--wb-accent);
  outline-offset: 2px;
}

.podium__crown {
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--wb-muted);
}

.podium__card--rank1 .podium__crown {
  color: #b8860b;
}

.podium__name {
  margin: 0;
  font-size: 18px;
  color: var(--wb-ink);
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.podium__who {
  display: flex;
  align-items: center;
  gap: 10px;
  max-width: 100%;
}

.podium__assets {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
  color: var(--wb-ink);
}

.podium__pct {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
}

/* ---------------- 榜单 ---------------- */
.sheet {
  background: #fff;
  border: 1px solid var(--wb-line);
  border-radius: 20px;
  box-shadow: var(--wb-shadow);
  overflow: hidden;
}

.sheet__head,
.row {
  display: grid;
  grid-template-columns: 76px minmax(140px, 1.3fr) 1.2fr 1fr 0.85fr 0.6fr;
  align-items: center;
  gap: 8px;
  padding: 0 22px;
}

.sheet__head {
  height: 46px;
  font-size: 12px;
  color: var(--wb-muted);
  background: #f8fafc;
  border-bottom: 1px solid var(--wb-line);
}

.sheet__body {
  position: relative;
}

.row {
  height: 60px;
  border-bottom: 1px solid #f1f5f9;
  font-size: 15px;
  background: #fff;
  transition: background 0.2s;
}

.row > * {
  min-width: 0;
}

.row:last-child {
  border-bottom: none;
}

.row:hover {
  background: #f9fbff;
}

.row--top {
  background: linear-gradient(90deg, #fffdf6 0%, #ffffff 55%);
}

.row--me {
  background: #eef5ff;
  box-shadow: inset 3px 0 0 var(--wb-accent);
}

.row__rank {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.rank {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 9px;
  font-size: 14px;
  font-variant-numeric: tabular-nums;
  color: var(--wb-muted);
  background: #f1f5f9;
}

.rank--1 {
  background: linear-gradient(135deg, #f7c948, #e0a800);
  color: #fff;
}

.rank--2 {
  background: linear-gradient(135deg, #c3ccd8, #9aa6b6);
  color: #fff;
}

.rank--3 {
  background: linear-gradient(135deg, #e2a06d, #c47a44);
  color: #fff;
}

.delta {
  font-size: 11px;
  font-style: normal;
  font-weight: 700;
}

.row__name {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.row__nickname {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--wb-ink);
  font-weight: 500;
}

/* 手机端把收益率塞到名字下面，桌面端隐藏 */
.row__who {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.row__pct-sm {
  display: none;
}

.badge {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--wb-accent);
  color: #fff;
  font-size: 11px;
}

.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.up {
  color: var(--wb-up);
}

.down {
  color: var(--wb-down);
}

.flat {
  color: var(--wb-muted);
}

.board__foot {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  font-size: 12px;
  color: var(--wb-muted);
  flex-wrap: wrap;
}

.board__warn {
  color: #b45309;
}

/* ---------------- 动画 ---------------- */
.row-move,
.row-enter-active,
.row-leave-active {
  transition:
    transform 0.45s cubic-bezier(0.2, 0.8, 0.2, 1),
    opacity 0.3s ease;
}

.row-enter-from,
.row-leave-to {
  opacity: 0;
  transform: translateY(10px);
}

.row-leave-active {
  position: absolute;
  left: 0;
  right: 0;
}

@keyframes pulse {
  0% {
    box-shadow: 0 0 0 0 rgba(15, 157, 88, 0.4);
  }
  70% {
    box-shadow: 0 0 0 8px rgba(15, 157, 88, 0);
  }
  100% {
    box-shadow: 0 0 0 0 rgba(15, 157, 88, 0);
  }
}

/* ---------------- 手机适配 ---------------- */
@media (max-width: 720px) {
  .board {
    width: calc(100% - 20px);
    padding: 20px 0 32px;
  }

  .board__head {
    gap: 12px;
  }

  .sub {
    font-size: 12px;
    line-height: 1.6;
  }

  .podium {
    grid-template-columns: 1fr;
    gap: 10px;
  }

  .podium__card {
    padding: 18px 14px 16px;
  }

  .podium__card--rank1 {
    transform: none;
    order: -1;
  }

  /* 手机改用 flex，彻底避开 grid 最小宽度导致的横向溢出 */
  .sheet__head,
  .row {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 0 12px;
  }

  .sheet__head {
    font-size: 11px;
  }

  .row {
    font-size: 13px;
    height: 56px;
  }

  .row__rank {
    flex: 0 0 34px;
  }

  .row__name {
    flex: 1 1 auto;
    min-width: 0;
  }

  .row .num {
    flex: 0 0 auto;
    max-width: 46%;
  }

  .row__nickname {
    font-size: 13px;
  }

  .row__pct-sm {
    display: block;
    font-size: 11.5px;
    font-weight: 600;
    line-height: 1.3;
  }

  .avatar--sm {
    display: none;
  }

  .num {
    font-size: 12.5px;
  }

  .hide-sm {
    display: none;
  }

  .meta {
    gap: 16px;
  }

  .meta dd {
    font-size: 16px;
  }
}
</style>

