<template>
  <div class="page-container trade">
    <!-- 账户概览条 -->
    <section class="card account-strip">
      <div class="strip-item">
        <span class="strip-label">可用资金</span>
        <span class="strip-value">¥ {{ fmtMoney(account?.cash) }}</span>
      </div>
      <div class="strip-item">
        <span class="strip-label">市值</span>
        <span class="strip-value">¥ {{ fmtMoney(account?.marketValue) }}</span>
      </div>
      <div class="strip-item">
        <span class="strip-label">总资产</span>
        <span class="strip-value">¥ {{ fmtMoney(account?.totalAssets) }}</span>
      </div>
      <div class="strip-item">
        <span class="strip-label">收益率</span>
        <span class="strip-value" :class="trendClass(account?.pnlPct)">{{ fmtPct(account?.pnlPct) }}</span>
      </div>
    </section>

    <div class="trade-grid">
      <!-- 行情列表 -->
      <section class="card">
        <h2 class="section-title">行情列表</h2>
        <el-table :data="quotes" size="small" stripe highlight-current-row @row-click="onSelect">
          <el-table-column label="名称 / 代码" min-width="130">
            <template #default="{ row }">
              <div class="symbol-name">{{ row.name }}</div>
              <div class="symbol-code">{{ row.symbol }}</div>
            </template>
          </el-table-column>
          <el-table-column label="现价" width="90">
            <template #default="{ row }">¥ {{ fenToYuan(row.last) }}</template>
          </el-table-column>
          <el-table-column label="涨跌额" width="100">
            <template #default="{ row }">
              <span :class="trendClass(row.change)">{{ fmtSignedYuan(row.change) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="涨跌幅" width="90">
            <template #default="{ row }">
              <span :class="trendClass(row.changePct)">{{ fmtPct(row.changePct) }}</span>
            </template>
          </el-table-column>
        </el-table>
      </section>

      <div class="right-column">
        <!-- K 线 -->
        <section class="card">
          <h2 class="section-title">
            {{ selected?.name || 'K 线走势' }}
            <span class="kline-symbol">{{ selected?.symbol }}</span>
          </h2>
          <div ref="klineEl" class="kline-chart"></div>
        </section>

        <!-- 下单面板 -->
        <section class="card">
          <h2 class="section-title">下单委托</h2>
          <el-radio-group v-model="orderForm.side" class="side-group">
            <el-radio-button value="BUY">买入</el-radio-button>
            <el-radio-button value="SELL">卖出</el-radio-button>
          </el-radio-group>

          <el-form label-position="top" class="order-form">
            <el-form-item label="价格（元）">
              <el-input-number v-model="priceYuan" :precision="2" :step="0.01" :min="0" controls-position="right" style="width: 100%" />
            </el-form-item>
            <el-form-item>
              <template #label>数量（股，整手 {{ selected?.lotSize || 100 }} 股）</template>
              <el-input-number v-model="orderForm.quantity" :step="selected?.lotSize || 100" :min="0" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-form>

          <el-alert
            v-if="selected && selected.tradable === false"
            type="warning"
            :closable="false"
            show-icon
            title="该标的当前停牌或不在本回合股票池，不可交易。"
            style="margin-bottom: 12px"
          />

          <div class="fee-estimate">
            <div>预估成交金额：¥ {{ fmtMoney(estimatedAmount) }}</div>
            <div>预估费用：¥ {{ fmtMoney(estimatedFee) }}</div>
          </div>

          <el-button
            :type="orderForm.side === 'BUY' ? 'danger' : 'success'"
            size="large"
            class="submit-btn"
            :loading="submitting"
            :disabled="selected && selected.tradable === false"
            @click="onSubmit"
          >
            确认{{ orderForm.side === 'BUY' ? '买入' : '卖出' }}
          </el-button>
        </section>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, ref, nextTick } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import * as echarts from 'echarts'
import { marketApi, tradeApi } from '@/api/modules.js'
import { appState, setAccount } from '@/stores/app.js'
import { fenToYuan, fmtMoney, fmtPct, fmtSignedYuan, trendClass } from '@/utils/format.js'

const account = computed(() => appState.account)
const symbols = ref([])
const quotes = ref([])
const selected = ref(null)

const orderForm = ref({ side: 'BUY', quantity: 100 })
const priceYuan = ref(24.8)
const submitting = ref(false)

const klineEl = ref(null)
let chart = null
let quoteTimer = null

async function loadSymbols() {
  try {
    const data = await marketApi.symbols()
    symbols.value = data.items || []
  } catch {
    symbols.value = []
  }
}

async function loadQuotes() {
  try {
    const data = await marketApi.quotes(symbols.value.map((s) => s.symbol).join(','))
  // 行情快照不带名称/行业，合并股票池元数据
  quotes.value = (data.items || []).map((q) => {
    const meta = symbols.value.find((s) => s.symbol === q.symbol) || {}
    return { ...q, name: meta.name, sector: meta.sector, lotSize: meta.lotSize }
  })
  if (!selected.value && quotes.value.length) onSelect(quotes.value[0])
  } catch {
    quotes.value = []
  }
}

function onSelect(quote) {
  selected.value = symbols.value.find((s) => s.symbol === quote.symbol) || quote
  priceYuan.value = Number((quote.last / 100).toFixed(2))
  loadKline(quote.symbol)
}

async function loadKline(symbol) {
  try {
    const data = await marketApi.kline({ symbol, period: '1d', limit: 60 })
    renderKline(data.bars || [])
  } catch {
    renderKline([])
  }
}

// 契约里的价格是「分」，K 线渲染统一换算成「元」，与行情表、下单面板保持一致
const toYuan = (fen) => Number((Number(fen) / 100).toFixed(2))

function renderKline(bars) {
  nextTick(() => {
    if (!klineEl.value) return
    chart ||= echarts.init(klineEl.value)
    chart.setOption(
      {
        grid: { left: 52, right: 8, top: 16, bottom: 28 },
        xAxis: {
          type: 'category',
          data: bars.map((b) => b.ts.slice(11, 16)),
          boundaryGap: true,
          axisLabel: { color: '#909399' },
          axisLine: { lineStyle: { color: '#dcdfe6' } }
        },
        yAxis: {
          scale: true,
          splitLine: { lineStyle: { color: '#eee' } },
          axisLabel: { color: '#909399', formatter: (v) => v.toFixed(2) }
        },
        tooltip: {
          trigger: 'axis',
          formatter: (params) => {
            const bar = bars[params[0].dataIndex]
            if (!bar) return ''
            return [
              bar.ts.slice(11, 16),
              `开 ${toYuan(bar.open)}`,
              `收 ${toYuan(bar.close)}`,
              `高 ${toYuan(bar.high)}`,
              `低 ${toYuan(bar.low)}`
            ].join('<br/>')
          }
        },
        series: [
          {
            type: 'candlestick',
            data: bars.map((b) => [toYuan(b.open), toYuan(b.close), toYuan(b.low), toYuan(b.high)]),
            itemStyle: { color: '#e5484d', color0: '#18a058', borderColor: '#e5484d', borderColor0: '#18a058' }
          }
        ]
      },
      { notMerge: true }
    )
  })
}

// 费用预估：买入收佣金；卖出收佣金 + 印花税 + 过户费（费率取契约示例值）
const estimatedAmount = computed(() => Math.round(priceYuan.value * 100 * orderForm.value.quantity))
const estimatedFee = computed(() => {
  const amount = estimatedAmount.value
  const commission = Math.max(amount * 0.0003, 500)
  const stamp = orderForm.value.side === 'SELL' ? amount * 0.0005 : 0
  const transfer = amount * 0.00001
  return Math.round(commission + stamp + transfer)
})

async function onSubmit() {
  if (!selected.value) return
  if (selected.value.tradable === false) {
    ElMessage.warning('该标的当前不可交易')
    return
  }
  const lotSize = selected.value.lotSize || 100
  const quantity = orderForm.value.quantity
  if (!quantity || quantity <= 0) {
    ElMessage.warning('请输入交易数量')
    return
  }
  if (quantity % lotSize !== 0) {
    ElMessage.warning(`数量需为 ${lotSize} 股的整数倍`)
    return
  }
  const price = Math.round(priceYuan.value * 100)
  if (!price || price <= 0) {
    ElMessage.warning('请输入有效价格')
    return
  }
  const payload = {
    clientOrderId: `u${appState.user?.id || 0}-${Date.now()}`,
    symbol: selected.value.symbol,
    side: orderForm.value.side,
    type: 'LIMIT',
    price,
    quantity: orderForm.value.quantity
  }

  try {
    await ElMessageBox.confirm(
      `确认以 ¥${priceYuan.value} 委托${orderForm.value.side === 'BUY' ? '买入' : '卖出'} ${orderForm.value.quantity} 股 ${selected.value.name}？`,
      '二次确认',
      { type: 'warning', confirmButtonText: '确认', cancelButtonText: '取消' }
    )
  } catch {
    return
  }

  submitting.value = true
  try {
    await tradeApi.placeOrder(payload)
    ElMessage.success('委托已提交')
    // 下单后刷新账户与行情
    tradeApi.account().then(setAccount).catch(() => {})
    loadQuotes()
  } catch (e) {
    ElMessage.error(e.message || '下单失败')
  } finally {
    submitting.value = false
  }
}

function refreshAccount() {
  tradeApi.account().then(setAccount).catch(() => {})
}

function onResize() {
  chart?.resize()
}

onMounted(async () => {
  await loadSymbols()
  await loadQuotes()
  refreshAccount()
  quoteTimer = setInterval(loadQuotes, 5000)
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  clearInterval(quoteTimer)
  window.removeEventListener('resize', onResize)
  chart?.dispose()
})
</script>

<style scoped>
.trade {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.account-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 32px;
}
.strip-label {
  display: block;
  font-size: 13px;
  color: var(--color-text-secondary);
  margin-bottom: 4px;
}
.strip-value {
  font-size: 18px;
  font-weight: 600;
}

.trade-grid {
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: 16px;
}
.right-column {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.symbol-name {
  font-weight: 600;
}
.symbol-code {
  font-size: 12px;
  color: var(--color-text-muted);
}

.kline-chart {
  height: 280px;
}

.side-group {
  margin-bottom: 16px;
  width: 100%;
}
.side-group .el-radio-button {
  width: 50%;
}
.side-group .el-radio-button__inner {
  width: 100%;
}

.fee-estimate {
  display: flex;
  justify-content: space-between;
  font-size: 13px;
  color: var(--color-text-secondary);
  padding: 10px 0;
  border-top: 1px dashed var(--color-border);
  border-bottom: 1px dashed var(--color-border);
  margin-bottom: 16px;
}

.submit-btn {
  width: 100%;
}

@media (max-width: 768px) {
  .trade-grid {
    grid-template-columns: 1fr;
  }
}
</style>
