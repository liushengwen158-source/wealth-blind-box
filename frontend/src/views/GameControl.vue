<template>
  <div class="game-control">
    <el-row :gutter="16">
      <el-col :span="10">
        <el-card shadow="never">
          <template #header><span>开赛配置</span></template>
          <el-form label-width="110px" @submit.prevent>
            <el-form-item label="回合数">
              <el-input-number v-model="form.rounds" :min="1" :max="20" />
            </el-form-item>
            <el-form-item label="每回合时长">
              <el-input-number v-model="form.seconds" :min="10" :max="3600" :step="30" />
              <span class="unit">秒</span>
            </el-form-item>
            <el-form-item label="历史事件">
              <el-select
                v-model="form.eventIds"
                multiple
                filterable
                collapse-tags
                placeholder="不选则按时间顺序自动挑选"
                style="width: 100%"
              >
                <el-option
                  v-for="item in events"
                  :key="item.id"
                  :label="`${item.date} ${item.title}`"
                  :value="item.id"
                />
              </el-select>
            </el-form-item>
            <el-form-item>
              <el-button type="primary" :loading="busy" @click="start">开始比赛</el-button>
              <el-button :loading="busy" @click="practice">练习模式</el-button>
            </el-form-item>
          </el-form>
          <el-alert
            title="比赛按设定的回合时长推进，回合结束会强制平仓；行情来自真实历史数据回放。"
            type="info"
            :closable="false"
            show-icon
          />
        </el-card>
      </el-col>

      <el-col :span="14">
        <el-card shadow="never">
          <template #header>
            <div class="card-head">
              <span>比赛状态</span>
              <el-tag :type="statusTag" effect="dark">{{ statusText }}</el-tag>
            </div>
          </template>

          <el-descriptions :column="2" border>
            <el-descriptions-item label="当前回合">
              {{ state.roundIndex || 0 }} / {{ state.totalRounds || 0 }}
            </el-descriptions-item>
            <el-descriptions-item label="本回合剩余">
              {{ remainText }}
            </el-descriptions-item>
            <el-descriptions-item label="历史事件" :span="2">
              {{ state.event?.title || '未开始' }}
              <span v-if="state.event?.date" class="muted">（{{ state.event.date }}）</span>
            </el-descriptions-item>
            <el-descriptions-item label="最新日志" :span="2">
              {{ latestLog }}
            </el-descriptions-item>
          </el-descriptions>

          <div class="actions">
            <el-button :disabled="state.status !== 'RUNNING'" :loading="busy" @click="pause">
              暂停
            </el-button>
            <el-button :disabled="state.status !== 'PAUSED'" :loading="busy" @click="resume">
              继续
            </el-button>
            <el-button
              type="warning"
              :disabled="state.status !== 'RUNNING'"
              :loading="busy"
              @click="skip"
            >
              结束本回合
            </el-button>
            <el-button @click="refresh">刷新</el-button>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import request from '../api/request'

const form = reactive({ rounds: 3, seconds: 120, eventIds: [] })
const state = reactive({
  status: 'IDLE',
  roundIndex: 0,
  totalRounds: 0,
  roundRemainMs: 0,
  event: null,
  logs: []
})
const events = ref([])
const busy = ref(false)
let timer = null

const STATUS = {
  IDLE: '未开始',
  RUNNING: '进行中',
  PAUSED: '已暂停',
  SETTLED: '已结算',
  ENDED: '已结束',
  PRACTICE: '练习中'
}
const statusText = computed(() => STATUS[state.status] || state.status)
const statusTag = computed(() => {
  if (state.status === 'RUNNING') return 'success'
  if (state.status === 'PAUSED') return 'warning'
  return 'info'
})
const remainText = computed(() => {
  const s = Math.max(0, Math.ceil((state.roundRemainMs || 0) / 1000))
  return `${Math.floor(s / 60)} 分 ${String(s % 60).padStart(2, '0')} 秒`
})
const latestLog = computed(() => (state.logs?.length ? state.logs[state.logs.length - 1] : '—'))

// /api/v1/* 统一返回 {code,message,data}，这里只取 data
async function call(method, url, data) {
  const body = await request.request({ method, url, data })
  return body?.data ?? body
}

function apply(data) {
  Object.assign(state, data)
}

async function refresh() {
  try {
    apply(await call('get', '/v1/game/state'))
  } catch {
    /* 请求拦截器已提示 */
  }
}

async function loadEvents() {
  try {
    const data = await call('get', '/v1/events?pageSize=100')
    events.value = data.items || []
  } catch {
    events.value = []
  }
}

async function run(fn, okText) {
  busy.value = true
  try {
    apply(await fn())
    ElMessage.success(okText)
  } finally {
    busy.value = false
  }
}

function start() {
  return run(
    () => call('post', '/v1/admin/game/start', {
      rounds: form.rounds,
      seconds: form.seconds,
      eventIds: form.eventIds
    }),
    '比赛已开始'
  )
}

function practice() {
  return run(() => call('post', '/v1/admin/game/practice'), '练习模式已开始')
}

function pause() {
  return run(() => call('post', '/v1/admin/game/pause'), '已暂停')
}

function resume() {
  return run(() => call('post', '/v1/admin/game/resume'), '已继续')
}

async function skip() {
  try {
    await ElMessageBox.confirm('结束后会立即强制平仓并进入下一回合，确定吗？', '提示')
  } catch {
    return
  }
  return run(() => call('post', '/v1/admin/game/skip'), '本回合已结束')
}

onMounted(() => {
  loadEvents()
  refresh()
  timer = window.setInterval(refresh, 2000)
})

onBeforeUnmount(() => window.clearInterval(timer))
</script>

<style scoped>
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.unit {
  margin-left: 8px;
  color: #909399;
}
.actions {
  margin-top: 18px;
  display: flex;
  gap: 12px;
}
.muted {
  color: #909399;
  margin-left: 6px;
}
</style>
