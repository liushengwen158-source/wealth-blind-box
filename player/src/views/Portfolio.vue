<template>
  <div class="page-container">
    <section class="card">
      <el-alert
        v-if="forcedTrades.length"
        class="forced-alert"
        type="warning"
        :closable="false"
        show-icon
        :title="`回合结束，系统已按最后价强制平仓 ${forcedTrades.length} 笔（免手续费），明细在「成交」里可以看到。`"
      />
      <el-tabs v-model="activeTab">
        <el-tab-pane label="持仓" name="positions" />
        <el-tab-pane label="委托" name="orders" />
        <el-tab-pane label="成交" name="trades" />
      </el-tabs>

      <!-- 持仓 -->
      <template v-if="activeTab === 'positions'">
      <el-table v-if="positions.length" :data="positions" size="small" stripe>
        <el-table-column label="名称 / 代码" min-width="140">
          <template #default="{ row }">
            <div class="p-name">{{ row.name }}</div>
            <div class="p-code">{{ row.symbol }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="quantity" label="持仓量" width="90" />
        <el-table-column width="90">
          <template #header>可用<Tip term="可用" /></template>
          <template #default="{ row }">{{ row.availableQty }}</template>
        </el-table-column>
        <el-table-column width="100">
          <template #header>成本价<Tip term="成本价" /></template>
          <template #default="{ row }">¥ {{ fenToYuan(row.avgCost) }}</template>
        </el-table-column>
        <el-table-column label="现价" width="100">
          <template #default="{ row }">¥ {{ fenToYuan(row.last) }}</template>
        </el-table-column>
        <el-table-column width="120">
          <template #header>市值<Tip term="市值" /></template>
          <template #default="{ row }">¥ {{ fmtMoney(row.marketValue) }}</template>
        </el-table-column>
        <el-table-column label="盈亏" width="110">
          <template #default="{ row }">
            <span :class="trendClass(row.pnl)">¥ {{ fmtMoney(row.pnl) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="盈亏比例" width="110">
          <template #default="{ row }">
            <span :class="trendClass(row.pnlPct)">{{ fmtPct(row.pnlPct) }}</span>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-else description="你还没有持仓，去买入第一只股票吧">
        <router-link to="/trade"><el-button type="primary">去交易</el-button></router-link>
      </el-empty>
      </template>

      <!-- 委托 -->
      <template v-else-if="activeTab === 'orders'">
      <el-table v-if="orders.length" :data="orders" size="small" stripe>
        <el-table-column prop="orderId" label="委托编号" min-width="170" />
        <el-table-column prop="symbol" label="代码" width="90" />
        <el-table-column label="方向" width="110">
          <template #default="{ row }">
            <el-tag :type="row.side === 'BUY' ? 'danger' : 'success'" size="small">
              {{ row.side === 'BUY' ? '买入' : '卖出' }}
            </el-tag>
            <el-tag v-if="row.forced" type="warning" size="small" class="forced-tag">强平</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="价格" width="100">
          <template #default="{ row }">¥ {{ fenToYuan(row.price) }}</template>
        </el-table-column>
        <el-table-column prop="quantity" label="数量" width="80" />
        <el-table-column prop="filledQty" label="已成" width="80" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">{{ orderStatusText(row.status) }}</template>
        </el-table-column>
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ fmtDateTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="90" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'PENDING' || row.status === 'PARTIAL'"
              type="danger"
              link
              size="small"
              @click="onCancel(row)"
            >
              撤单
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-else description="暂无委托记录" />
      </template>

      <!-- 成交 -->
      <template v-else>
      <el-table v-if="trades.length" :data="trades" size="small" stripe>
        <el-table-column prop="tradeId" label="成交编号" min-width="170" />
        <el-table-column prop="symbol" label="代码" width="90" />
        <el-table-column label="方向" width="110">
          <template #default="{ row }">
            <el-tag :type="row.side === 'BUY' ? 'danger' : 'success'" size="small">
              {{ row.side === 'BUY' ? '买入' : '卖出' }}
            </el-tag>
            <el-tag v-if="row.forced" type="warning" size="small" class="forced-tag">强平</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="价格" width="100">
          <template #default="{ row }">¥ {{ fenToYuan(row.price) }}</template>
        </el-table-column>
        <el-table-column prop="quantity" label="数量" width="80" />
        <el-table-column label="金额" width="120">
          <template #default="{ row }">¥ {{ fmtMoney(row.amount) }}</template>
        </el-table-column>
        <el-table-column label="费用合计" width="110">
          <template #default="{ row }">¥ {{ fmtMoney(row.fee + row.tax + row.transferFee) }}</template>
        </el-table-column>
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ fmtDateTime(row.ts) }}</template>
        </el-table-column>
      </el-table>
      <el-empty v-else description="暂无成交记录" />
      </template>
    </section>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { tradeApi } from '@/api/modules.js'
import { fenToYuan, fmtMoney, fmtPct, trendClass, fmtDateTime } from '@/utils/format.js'
import Tip from '@/components/Tip.vue'

const activeTab = ref('positions')
const positions = ref([])
const orders = ref([])
const trades = ref([])
// 回合结束系统强平的那几笔成交，用来在页面顶部给个提示
const forcedTrades = computed(() => trades.value.filter((t) => t.forced))

const statusMap = {
  PENDING: '待成交',
  PARTIAL: '部分成交',
  FILLED: '已成交',
  CANCELED: '已撤单',
  REJECTED: '已拒绝'
}
const orderStatusText = (s) => statusMap[s] || s

async function loadPositions() {
  try {
    const data = await tradeApi.positions()
    positions.value = data.items || []
  } catch {
    positions.value = []
  }
}
async function loadOrders() {
  try {
    const data = await tradeApi.orders()
    orders.value = data.items || []
  } catch {
    orders.value = []
  }
}
async function loadTrades() {
  try {
    const data = await tradeApi.trades()
    trades.value = data.items || []
  } catch {
    trades.value = []
  }
}

async function onCancel(order) {
  try {
    await tradeApi.cancelOrder(order.orderId)
    ElMessage.success('已提交撤单')
    loadOrders()
  } catch (e) {
    ElMessage.error(e.message || '撤单失败')
  }
}

let timer = null
onMounted(() => {
  loadPositions()
  loadOrders()
  loadTrades()
  // 行情在动，持仓市值/盈亏要跟着刷新；委托与成交也保持最新
  timer = setInterval(() => {
    loadPositions()
    loadOrders()
    loadTrades()
  }, 5000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<style scoped>
.forced-alert {
  margin-bottom: 12px;
}
.forced-tag {
  margin-left: 4px;
}
.p-name {
  font-weight: 600;
}
.p-code {
  font-size: 12px;
  color: var(--color-text-muted);
}
</style>
