<template>
  <div class="page-container">
    <section class="card">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="持仓" name="positions" />
        <el-tab-pane label="委托" name="orders" />
        <el-tab-pane label="成交" name="trades" />
      </el-tabs>

      <!-- 持仓 -->
      <el-table v-if="activeTab === 'positions'" :data="positions" size="small" stripe>
        <el-table-column label="名称 / 代码" min-width="140">
          <template #default="{ row }">
            <div class="p-name">{{ row.name }}</div>
            <div class="p-code">{{ row.symbol }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="quantity" label="持仓量" width="90" />
        <el-table-column prop="availableQty" label="可用" width="90" />
        <el-table-column label="成本价" width="100">
          <template #default="{ row }">¥ {{ fenToYuan(row.avgCost) }}</template>
        </el-table-column>
        <el-table-column label="现价" width="100">
          <template #default="{ row }">¥ {{ fenToYuan(row.last) }}</template>
        </el-table-column>
        <el-table-column label="市值" width="120">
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

      <!-- 委托 -->
      <el-table v-else-if="activeTab === 'orders'" :data="orders" size="small" stripe>
        <el-table-column prop="orderId" label="委托编号" min-width="170" />
        <el-table-column prop="symbol" label="代码" width="90" />
        <el-table-column label="方向" width="80">
          <template #default="{ row }">
            <el-tag :type="row.side === 'BUY' ? 'danger' : 'success'" size="small">
              {{ row.side === 'BUY' ? '买入' : '卖出' }}
            </el-tag>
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

      <!-- 成交 -->
      <el-table v-else :data="trades" size="small" stripe>
        <el-table-column prop="tradeId" label="成交编号" min-width="170" />
        <el-table-column prop="symbol" label="代码" width="90" />
        <el-table-column label="方向" width="80">
          <template #default="{ row }">
            <el-tag :type="row.side === 'BUY' ? 'danger' : 'success'" size="small">
              {{ row.side === 'BUY' ? '买入' : '卖出' }}
            </el-tag>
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
    </section>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { tradeApi } from '@/api/modules.js'
import { fenToYuan, fmtMoney, fmtPct, trendClass, fmtDateTime } from '@/utils/format.js'

const activeTab = ref('positions')
const positions = ref([])
const orders = ref([])
const trades = ref([])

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

onMounted(() => {
  loadPositions()
  loadOrders()
  loadTrades()
})
</script>

<style scoped>
.p-name {
  font-weight: 600;
}
.p-code {
  font-size: 12px;
  color: var(--color-text-muted);
}
</style>
