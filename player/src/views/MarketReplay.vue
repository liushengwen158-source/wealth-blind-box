<template>
  <div class="page">
    <header class="topbar">
      <div class="brand">
        财富盲盒
        <span class="sub">历史行情回放</span>
      </div>
      <div class="right">
        <input v-model="token" class="token" placeholder="管理员令牌（可选）" />
      </div>
    </header>

    <main class="layout">
      <aside class="card sidebar">
        <div class="side-head">
          <h3>我经历过的行情</h3>
          <span class="muted">{{ events.length }} 个</span>
        </div>
        <div class="event-list">
          <button
            v-for="event in events"
            :key="event.id"
            class="event-item"
            :class="{ active: event.id === selectedId }"
            @click="selectEvent(event.id)"
          >
            <span class="row1">
              <span class="date mono">{{ event.date }}</span>
              <span class="tag" :class="event.category.toLowerCase()">{{ categoryText(event.category) }}</span>
            </span>
            <span class="title">{{ event.title }}</span>
            <span class="row2">
              <span class="era">{{ event.era }}</span>
              <span class="dir" :class="event.direction === 'BULL' ? 'up' : 'down'">
                {{ event.direction === 'BULL' ? '上行' : '下行' }}
              </span>
              <span class="quality">{{ event.dataQuality === 'DAILY' ? '日线数据' : '分钟数据' }}</span>
            </span>
          </button>
        </div>
      </aside>

      <section class="content">
        <div v-if="error" class="card error">{{ error }}</div>

        <div v-if="!error && events.length === 0" class="card empty-state">
          <el-empty description="你还没有经历过任何历史行情。完成比赛回合后，这里会显示你亲自交易过的行情。" />
        </div>

        <div v-if="detail" class="card hero">
          <div class="hero-top">
            <div>
              <h1>{{ detail.title }}</h1>
              <div class="meta muted">
                {{ detail.date }} · {{ detail.era }} · 回放 {{ detail.window.start }} 至 {{ detail.window.end }} · 数据来源：{{ detail.dataSource }}
              </div>
            </div>
            <div class="benchmark" v-if="benchmark">
              <span class="muted">{{ benchmark.name }}</span>
              <b class="mono">{{ benchmark.last.toFixed(2) }}</b>
              <span class="mono" :class="tone(benchmark.changePct)">{{ percent(benchmark.changePct) }}</span>
            </div>
          </div>
          <p class="summary">{{ detail.summary }}</p>
          <div class="facts">
            <span v-for="item in detail.timeline" :key="item.date" class="fact">
              <b class="mono">{{ item.date }}</b>
              {{ item.fact }}
            </span>
          </div>
        </div>

        <div class="grid" v-if="detail">
          <div class="card chart-card">
            <div class="chart-head">
              <div class="tabs">
                <button :class="{ on: view === 'intraday' }" @click="view = 'intraday'">分时</button>
                <button :class="{ on: view === 'daily' }" @click="view = 'daily'">日 K</button>
              </div>
              <div class="symbols">
                <button
                  v-for="item in symbolNames"
                  :key="item.symbol"
                  class="symbol"
                  :class="{ on: item.symbol === activeSymbol }"
                  @click="activeSymbol = item.symbol"
                >
                  {{ item.name }}
                </button>
              </div>
            </div>

            <p v-if="view === 'intraday' && flatDay" class="flat-note">
              全天一字{{ flatDay === 'up' ? '涨停' : '跌停' }}，四价合一（开=高=低=收 {{ yuan(intraday[0].close) }}），分时是一条直线——这是真实盘面，不是图表坏了。
            </p>

            <IntradayChart
              v-if="view === 'intraday'"
              :bars="intraday"
              :prevClose="prevClose"
              height="340px"
            />
            <KLineChart v-else :bars="daily" height="340px" />

            <div class="chart-foot muted">
              <template v-if="view === 'intraday'">
                分时：日线开高低收为真实数据，盘中路径按 {{ detail.dataQuality === 'DAILY' ? '日线 OHLC' : '分钟数据' }} 确定性还原，仅用于教学回放。
              </template>
              <template v-else>
                日 K：{{ detail.window.start }} 至 {{ detail.window.end }}，不复权真实成交价。
              </template>
            </div>
          </div>

          <aside class="card quote-card">
            <div class="side-head">
              <h3>股票池</h3>
              <span class="muted">{{ snapshot.simDate || '待开始' }}</span>
            </div>
            <SymbolBoard :quotes="quotes" :activeSymbol="activeSymbol" @select="activeSymbol = $event" />
            <div class="limits" v-if="activeQuote">
              <div><span class="muted">昨收</span><b class="mono">{{ yuan(activeQuote.prevClose) }}</b></div>
              <div><span class="muted">涨停</span><b class="mono up">{{ yuan(activeLimit.up) }}</b></div>
              <div><span class="muted">跌停</span><b class="mono down">{{ yuan(activeLimit.down) }}</b></div>
            </div>
          </aside>
        </div>

        <div v-if="events.length" class="card card-pad">
          <ReplayControls
            :snapshot="snapshot"
            :events="events"
            :selected-id="selectedId"
            :speed="speed"
            :round-seconds="roundSeconds"
            :busy="busy"
            @select="selectEvent"
            @start="startReplay"
            @pause="control('pause')"
            @resume="control('resume')"
            @skip="control('skip')"
            @speed="changeSpeed"
            @seek="seek"
          />
        </div>

        <p class="footnote muted">
          数据来自新浪财经历史行情（不复权），逐日与同花顺交叉校验；仅限社团内部教学使用。
        </p>
      </section>
    </main>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import IntradayChart from '../components/IntradayChart.vue'
import KLineChart from '../components/KLineChart.vue'
import ReplayControls from '../components/ReplayControls.vue'
import SymbolBoard from '../components/SymbolBoard.vue'
import { api, percent, tone, wsUrl, yuan } from '../api/market'
import { gameApi } from '@/api/modules.js'

const allEvents = ref([])
const experiencedIds = ref(new Set())
const selectedId = ref('')
const events = computed(() => allEvents.value.filter((e) => experiencedIds.value.has(e.id)))
const detail = ref(null)
const snapshot = ref({ status: 'IDLE', progress: 0 })
const quotes = ref([])
const benchmark = ref(null)
const symbolsMeta = ref([])
const activeSymbol = ref('')
const intraday = ref([])
const daily = ref([])
const view = ref('intraday')
const busy = ref(false)
const error = ref('')
const wsState = ref('connecting')
const speed = ref(1)
const roundSeconds = ref(300)
const token = ref('')

let socket = null
let reconnectTimer = null
let pollTimer = null
let lastMinute = -1
let currentDay = ''
let alive = true

const categoryText = (value) => ({ CRISIS: '危机', POLICY: '政策' })[value] || value

// 只有已结算（真正经历完）的事件才算数；进行中的回合在交易页看，不进历史行情
function isExperienced(id) {
  return Boolean(id && experiencedIds.value.has(id))
}

const symbolNames = computed(() =>
  (detail.value?.symbols || []).map((symbol) => ({
    symbol,
    name: symbolsMeta.value.find((item) => item.symbol === symbol)?.name || symbol
  }))
)

const activeQuote = computed(() => quotes.value.find((item) => item.symbol === activeSymbol.value))

const prevClose = computed(() => {
  if (activeQuote.value) return activeQuote.value.prevClose
  const meta = symbolsMeta.value.find((item) => item.symbol === activeSymbol.value)
  return meta?.prevClose || 0
})

const flatDay = computed(() => {
  if (!intraday.value.length) return ''
  const first = intraday.value[0]
  if (!intraday.value.every((bar) => bar.close === first.close)) return ''
  if (!prevClose.value) return 'up'
  return first.close >= prevClose.value ? 'up' : 'down'
})

const activeLimit = computed(() => {
  const meta = symbolsMeta.value.find((item) => item.symbol === activeSymbol.value)
  return { up: meta?.limitUp || 0, down: meta?.limitDown || 0 }
})

// ---------------- 数据加载 ----------------
async function loadExperienced() {
  // 只展示这个选手亲自经历过（已结算）的事件；进行中的回合在交易页看，不算历史
  const ids = new Set()
  try {
    const res = await gameApi.resultsMe()
    ;(res.rounds || []).forEach((r) => r.eventId && ids.add(r.eventId))
  } catch { /* 未登录或后端未启动时，列表留空 */ }
  experiencedIds.value = ids
}

async function loadEvents() {
  const data = await api('/events?pageSize=100')
  allEvents.value = data.items || []
  await loadExperienced()
  if (events.value.length && !selectedId.value) await selectEvent(events.value[0].id)
}

async function selectEvent(eventId) {
  if (!eventId) return
  selectedId.value = eventId
  error.value = ''
  try {
    detail.value = await api(`/events/${eventId}`)
    if (!detail.value.symbols.includes(activeSymbol.value)) {
      activeSymbol.value = detail.value.symbols[0]
    }
    await Promise.all([loadSymbols(), loadDaily()])
    await Promise.all([loadIntraday(), loadPreviewQuotes()])
  } catch (exc) {
    error.value = exc.message
  }
}

async function loadSymbols() {
  if (!selectedId.value) return
  const data = await api(`/market/symbols?eventId=${selectedId.value}`)
  symbolsMeta.value = data.items
}

async function loadDaily() {
  if (!selectedId.value || !activeSymbol.value) return
  const data = await api(
    `/market/kline?symbol=${activeSymbol.value}&period=1d&eventId=${selectedId.value}`
  )
  daily.value = data.bars
}

async function loadIntraday() {
  if (!selectedId.value || !activeSymbol.value) return
  const isActive = snapshot.value.eventId === selectedId.value
  const limit = isActive ? 240 : 2000
  const data = await api(
    `/market/kline?symbol=${activeSymbol.value}&period=1m&limit=${limit}&eventId=${selectedId.value}`
  )
  if (isActive) {
    intraday.value = data.bars.filter((bar) => bar.ts.startsWith(snapshot.value.simDate || ''))
    lastMinute = snapshot.value.minuteIndex ?? -1
    currentDay = snapshot.value.simDate || ''
  } else {
    // 未开赛：预览事件发生当天的分时，比预览窗口第一天更有信息量
    const eventDay = detail.value?.date
    intraday.value = data.bars.filter((bar) => bar.ts.startsWith(eventDay))
    if (!intraday.value.length && detail.value?.tradingDays?.length) {
      intraday.value = data.bars.filter((bar) => bar.ts.startsWith(detail.value.tradingDays[1]))
    }
    lastMinute = -1
    currentDay = eventDay || ''
  }
}

async function loadPreviewQuotes() {
  if (snapshot.value.eventId === selectedId.value) return
  const eventDay = detail.value?.date
  const results = await Promise.all(
    detail.value.symbols.map((symbol) =>
      api(`/market/kline?symbol=${symbol}&period=1d&eventId=${selectedId.value}`).then((data) => ({
        symbol,
        bars: data.bars
      }))
    )
  )
  quotes.value = results.map(({ symbol, bars }) => {
    let index = bars.findIndex((bar) => bar.ts.startsWith(eventDay))
    if (index < 1) index = bars.length - 1
    const bar = bars[index]
    const prev = bars[index - 1] || bar
    const meta = symbolsMeta.value.find((item) => item.symbol === symbol)
    return {
      symbol,
      name: meta?.name || symbol,
      last: bar.close,
      open: bar.open,
      high: bar.high,
      low: bar.low,
      prevClose: prev.close,
      change: bar.close - prev.close,
      changePct: bar.close / prev.close - 1,
      volume: bar.volume,
      ts: bar.ts
    }
  })
}

async function resyncIntraday() {
  if (snapshot.value.status === 'IDLE') return
  // 只有「当前回放的就是这条事件」时才同步分时，否则会把历史预览刷成空
  if (!selectedId.value || !activeSymbol.value) return
  if (snapshot.value.eventId !== selectedId.value) return
  try {
    const data = await api(
      `/market/kline?symbol=${activeSymbol.value}&period=1m&limit=240&eventId=${selectedId.value}`
    )
    intraday.value = data.bars.filter((bar) => bar.ts.startsWith(snapshot.value.simDate || ''))
  } catch (exc) {
    /* 单次同步失败不打断回放，下一次 tick 继续 */
  }
}

// ---------------- WebSocket ----------------
function connect() {
  if (!alive) return
  wsState.value = 'connecting'
  socket = new WebSocket(wsUrl('/ws/market'))
  socket.onopen = () => {
    wsState.value = 'online'
    stopPolling()
  }
  socket.onmessage = (raw) => {
    try {
      handleMessage(JSON.parse(raw.data))
    } catch (exc) {
      /* 忽略无法解析的消息 */
    }
  }
  socket.onclose = () => {
    wsState.value = 'offline'
    startPolling()
    if (alive) reconnectTimer = setTimeout(connect, 2500)
  }
  socket.onerror = () => socket && socket.close()
}

function refreshExperienced() {
  return loadExperienced().then(() => {
    if (events.value.length && !events.value.some((e) => e.id === selectedId.value)) {
      selectEvent(events.value[0].id)
    }
  })
}

function handleMessage(message) {
  const data = message.data || {}
  if (message.type === 'tick') {
    onTick(data)
    return
  }
  if (['game_state', 'round_start', 'round_end'].includes(message.type)) {
    const previous = snapshot.value.status
    // 回合结束先刷新「我经历过的」，刚结算的这条可能正好要出现
    if (message.type === 'round_end') refreshExperienced()
    if (data.eventId && data.eventId !== selectedId.value) {
      if (isExperienced(data.eventId)) {
        snapshot.value = { ...snapshot.value, ...data }
        selectEvent(data.eventId)
      }
      // 正在进行的不是自己经历过的回合：不覆盖历史回放快照
      return
    }
    snapshot.value = { ...snapshot.value, ...data }
    if (message.type === 'round_start') {
      intraday.value = []
      lastMinute = -1
      currentDay = data.simDate || ''
      loadSymbols()
      loadDaily()
    }
    if (message.type === 'round_end' && previous !== 'FINISHED') {
      resyncIntraday()
    }
  }
}

function onTick(data) {
  if (data.eventId !== selectedId.value) return
  snapshot.value = {
    ...snapshot.value,
    status: data.status,
    eventId: data.eventId,
    progress: data.progress,
    minuteIndex: data.minuteIndex,
    simDate: data.simDate,
    simTime: data.simTime
  }
  quotes.value = data.quotes || []
  benchmark.value = data.benchmark || null

  const bar = data.bars?.[activeSymbol.value]
  if (!bar) return
  if (data.simDate !== currentDay) {
    currentDay = data.simDate
    lastMinute = data.minuteIndex
    intraday.value = [bar]
    return
  }
  if (data.minuteIndex === lastMinute) {
    if (intraday.value.length) intraday.value[intraday.value.length - 1] = bar
  } else if (data.minuteIndex === lastMinute + 1) {
    intraday.value.push(bar)
    lastMinute = data.minuteIndex
  } else {
    lastMinute = data.minuteIndex
    resyncIntraday()
  }
}

// ---------------- 轮询兜底 ----------------
function startPolling() {
  if (pollTimer) return
  pollTimer = setInterval(async () => {
    try {
      const state = await api('/market/replay')
      if (state.eventId && state.eventId !== selectedId.value) {
        if (isExperienced(state.eventId)) {
          snapshot.value = state
          selectEvent(state.eventId)
        }
        // 进行中的不是自己经历过的回合：不覆盖历史回放快照
        return
      }
      snapshot.value = { ...snapshot.value, ...state }
      if (state.minuteIndex !== undefined) await resyncIntraday()
    } catch (exc) {
      /* 后端未启动时保持安静，页面顶部会显示连接状态 */
    }
  }, 3000)
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

// ---------------- 控制 ----------------
async function startReplay({ roundSeconds: seconds }) {
  busy.value = true
  error.value = ''
  roundSeconds.value = seconds
  try {
    const state = await api('/admin/replay/start', {
      method: 'POST',
      body: { eventId: selectedId.value, roundSeconds: seconds, speed: speed.value },
      token: token.value
    })
    snapshot.value = { ...snapshot.value, ...state }
    intraday.value = []
    lastMinute = -1
    currentDay = state.simDate || ''
  } catch (exc) {
    error.value =
      exc.code === 'FORBIDDEN'
        ? '后端设置了管理员令牌，请先在右上角填写'
        : exc.message
  } finally {
    busy.value = false
  }
}

async function control(action) {
  busy.value = true
  error.value = ''
  try {
    const state = await api(`/admin/replay/${action}`, { method: 'POST', token: token.value })
    snapshot.value = { ...snapshot.value, ...state }
    if (action === 'skip') await resyncIntraday()
  } catch (exc) {
    error.value = exc.message
  } finally {
    busy.value = false
  }
}

async function changeSpeed(value) {
  speed.value = value
  if (snapshot.value.status !== 'RUNNING' && snapshot.value.status !== 'PAUSED') return
  try {
    const state = await api('/admin/replay/speed', {
      method: 'PUT',
      body: { speed: value },
      token: token.value
    })
    snapshot.value = { ...snapshot.value, ...state }
  } catch (exc) {
    error.value = exc.message
  }
}

async function seek(progress) {
  try {
    const state = await api('/admin/replay/seek', {
      method: 'PUT',
      body: { progress },
      token: token.value
    })
    snapshot.value = { ...snapshot.value, ...state }
    await resyncIntraday()
  } catch (exc) {
    error.value = exc.message
  }
}

onMounted(async () => {
  try {
    await loadEvents()
  } catch (exc) {
    error.value = `无法连接后端（${exc.message}）。请先启动 uvicorn app.main:app --port 8000`
  }
  connect()
})

onBeforeUnmount(() => {
  alive = false
  stopPolling()
  if (reconnectTimer) clearTimeout(reconnectTimer)
  if (socket) socket.close()
})
</script>

<style scoped>
.page { max-width: 1360px; margin: 0 auto; padding: 18px 20px 40px; }
.topbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 16px; }
.brand { font-size: 20px; font-weight: 700; letter-spacing: 0.5px; }
.brand { white-space: nowrap; }
.brand .sub { font-size: 13px; font-weight: 500; color: var(--color-text-secondary); margin-left: 8px; }
.right { display: flex; align-items: center; gap: 10px; }
.token { padding: 6px 10px; border: 1px solid var(--color-border); border-radius: var(--radius-sm); font: inherit; font-size: 12px; width: 170px; }
.layout { display: grid; grid-template-columns: 286px minmax(0, 1fr); gap: 16px; align-items: start; }
.content { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
.sidebar { padding: 12px; position: sticky; top: 12px; max-height: calc(100vh - 90px); display: flex; flex-direction: column; }
.side-head { display: flex; align-items: baseline; justify-content: space-between; padding: 2px 4px 8px; }
.side-head h3 { margin: 0; font-size: 14px; }
.side-head span { font-size: 12px; }
.event-list { overflow: auto; display: flex; flex-direction: column; gap: 6px; padding-bottom: 4px; scrollbar-width: thin; }
.event-list::-webkit-scrollbar { width: 6px; }
.event-list::-webkit-scrollbar-thumb { background: #dbe2ea; border-radius: 3px; }
.event-item { display: flex; flex-direction: column; gap: 4px; padding: 9px 10px; border: 1px solid transparent; background: #fff; border-radius: var(--radius-sm); text-align: left; }
.event-item:hover { background: #f8fafc; border-color: var(--color-border); }
.event-item.active { background: var(--color-primary-soft); border-color: #c7d7fe; }
.row1 { display: flex; justify-content: space-between; align-items: center; }
.date { font-size: 12px; color: var(--color-text-secondary); }
.title { font-size: 13px; font-weight: 600; line-height: 1.35; }
.row2 { display: flex; gap: 8px; font-size: 11px; color: var(--color-text-muted); }
.dir.up { color: var(--color-up); }
.dir.down { color: var(--color-down); }
.hero { padding: 16px 18px; }
.hero-top { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; }
.hero h1 { font-size: 19px; margin: 0 0 4px; }
.meta { font-size: 12px; }
.benchmark { display: flex; flex-direction: column; align-items: flex-end; font-size: 12px; min-width: 120px; }
.benchmark b { font-size: 17px; }
.summary { margin: 10px 0; color: var(--color-text); font-size: 13.5px; }
.facts { display: flex; flex-wrap: wrap; gap: 6px 14px; }
.fact { font-size: 12px; color: var(--color-text-secondary); background: #f8fafc; border-radius: 999px; padding: 3px 10px; }
.fact b { color: var(--color-text); margin-right: 4px; font-weight: 600; }
.grid { display: grid; grid-template-columns: minmax(0, 1fr) 310px; gap: 14px; align-items: start; }
.chart-card { padding: 12px 14px 8px; }
.chart-head { display: flex; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 4px; }
.tabs { display: flex; gap: 4px; }
.tabs button { padding: 4px 12px; font-size: 12px; }
.tabs button.on { background: var(--color-primary); border-color: var(--color-primary); color: #fff; }
.symbols { display: flex; gap: 4px; flex-wrap: wrap; }
.symbol { padding: 3px 10px; font-size: 12px; }
.symbol.on { background: var(--color-primary-soft); border-color: #c7d7fe; color: var(--color-primary-dark); }
.chart-foot { font-size: 11px; padding: 4px 2px 6px; }
.flat-note { margin: 4px 2px 0; font-size: 12px; color: #b45309; background: #fffbeb; border: 1px solid #fde68a; border-radius: var(--radius-sm); padding: 6px 10px; }
.quote-card { padding: 12px 8px; }
.quote-card .side-head { padding: 0 8px 6px; }
.limits { display: flex; justify-content: space-between; gap: 6px; padding: 10px 8px 2px; border-top: 1px solid var(--color-border); margin-top: 6px; font-size: 12px; }
.limits div { display: flex; flex-direction: column; }
.limits b { font-size: 13px; }
.card-pad { padding: 14px 16px; }
.error { padding: 10px 14px; color: #b91c1c; background: #fef2f2; border-color: #fecaca; font-size: 13px; }
.empty-state { padding: 36px 20px; text-align: center; }
.footnote { font-size: 11px; margin: 2px 2px 0; }
@media (max-width: 720px) {
  .page { padding: 12px 12px 32px; }
  .brand { font-size: 17px; }
  .brand .sub { font-size: 12px; margin-left: 4px; }
  .token { width: 130px; }
  .hero h1 { font-size: 17px; }
  .hero-top { flex-direction: column; }
  .benchmark { align-items: flex-start; }
}
@media (max-width: 1100px) {
  .layout { grid-template-columns: 1fr; }
  .sidebar { position: static; max-height: none; }
  .event-list { max-height: 260px; }
  .grid { grid-template-columns: 1fr; }
}
</style>