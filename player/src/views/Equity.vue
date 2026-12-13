<template>
  <div class="page-container equity">
    <div class="summary-row">
      <section class="card summary-item">
        <div class="summary-label">最终总资产</div>
        <div class="summary-value">¥ {{ fmtMoney(final?.totalAssets) }}</div>
      </section>
      <section class="card summary-item">
        <div class="summary-label">累计收益率</div>
        <div class="summary-value" :class="trendClass(final?.totalReturnPct)">
          {{ fmtPct(final?.totalReturnPct) }}
        </div>
      </section>
      <section class="card summary-item">
        <div class="summary-label">已完成回合</div>
        <div class="summary-value">{{ rounds.length }}</div>
      </section>
    </div>

    <section class="card">
      <h2 class="section-title">资产曲线</h2>
      <div ref="chartEl" class="equity-chart"></div>
    </section>

    <section class="card">
      <h2 class="section-title">回合结算</h2>
      <el-table :data="rounds" size="small" stripe>
        <el-table-column prop="roundIndex" label="回合" width="80" />
        <el-table-column prop="eventId" label="事件" min-width="200" />
        <el-table-column label="起始资产" width="130">
          <template #default="{ row }">¥ {{ fmtMoney(row.startEquity) }}</template>
        </el-table-column>
        <el-table-column label="结束资产" width="130">
          <template #default="{ row }">¥ {{ fmtMoney(row.endEquity) }}</template>
        </el-table-column>
        <el-table-column label="回合盈亏" width="120">
          <template #default="{ row }">
            <span :class="trendClass(row.pnl)">¥ {{ fmtMoney(row.pnl) }}</span>
          </template>
        </el-table-column>
        <el-table-column width="120">
          <template #header>回合收益率<Tip term="收益率" /></template>
          <template #default="{ row }">
            <span :class="trendClass(row.pnlPct)">{{ fmtPct(row.pnlPct) }}</span>
          </template>
        </el-table-column>
        <el-table-column width="100">
          <template #header>强制平仓<Tip term="强制平仓" /></template>
          <template #default="{ row }">{{ row.forcedClose ? '是' : '否' }}</template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!rounds.length" description="比赛尚未结算，暂无回合数据" />
    </section>
  </div>
</template>

<script setup>
import { onMounted, onBeforeUnmount, ref, nextTick } from 'vue'
import * as echarts from 'echarts'
import { gameApi } from '@/api/modules.js'
import { fmtMoney, fmtPct, trendClass } from '@/utils/format.js'
import Tip from '@/components/Tip.vue'

const final = ref(null)
const rounds = ref([])
const chartEl = ref(null)
let chart = null

async function loadEquity() {
  let data
  try {
    data = await gameApi.equity()
  } catch {
    return
  }
  await nextTick()
  chart ||= echarts.init(chartEl.value)
  chart.setOption({
    grid: { left: 56, right: 16, top: 24, bottom: 28 },
    xAxis: { type: 'category', data: (data.points || []).map((p) => p.ts.slice(5, 16).replace('T', ' ')) },
    yAxis: { scale: true, splitLine: { lineStyle: { color: '#eee' } }, axisLabel: { formatter: (v) => `${(v / 10000).toFixed(0)}万` } },
    tooltip: { trigger: 'axis' },
    series: [
      {
        type: 'line',
        smooth: true,
        areaStyle: { opacity: 0.12 },
        data: (data.points || []).map((p) => p.totalAssets / 100)
      }
    ]
  })
}

async function loadResults() {
  try {
    const data = await gameApi.resultsMe()
    final.value = data.final
    rounds.value = data.rounds || []
  } catch {
    final.value = null
    rounds.value = []
  }
}

function onResize() {
  chart?.resize()
}

onMounted(() => {
  loadEquity()
  loadResults()
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  chart?.dispose()
})
</script>

<style scoped>
.equity {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.summary-row {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
}
.summary-label {
  font-size: 13px;
  color: var(--color-text-secondary);
  margin-bottom: 6px;
}
.summary-value {
  font-size: 22px;
  font-weight: 700;
}
.equity-chart {
  height: 320px;
}
@media (max-width: 768px) {
  .summary-row {
    grid-template-columns: 1fr;
  }
}
</style>
