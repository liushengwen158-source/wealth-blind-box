<template>
  <div class="controls">
    <div class="line">
      <select
        class="select"
        :value="selectedId"
        :disabled="['RUNNING', 'PAUSED'].includes(snapshot.status)"
        @change="$emit('select', $event.target.value)"
      >
        <option v-for="event in events" :key="event.id" :value="event.id">
          {{ event.date }}　{{ event.title }}
        </option>
      </select>

      <select v-model.number="localSeconds" class="select small" :disabled="snapshot.status !== 'IDLE' && snapshot.status !== 'FINISHED'">
        <option :value="120">回合 2 分钟</option>
        <option :value="300">回合 5 分钟</option>
        <option :value="600">回合 10 分钟</option>
      </select>

      <button
        v-if="snapshot.status === 'IDLE' || snapshot.status === 'FINISHED'"
        class="primary"
        :disabled="busy || !selectedId"
        @click="start"
      >
        开始回放
      </button>

      <template v-else>
        <button v-if="snapshot.status === 'RUNNING'" @click="$emit('pause')" :disabled="busy">暂停</button>
        <button v-else class="primary" @click="$emit('resume')" :disabled="busy">继续</button>
        <button @click="$emit('skip')" :disabled="busy">跳过本回合</button>
      </template>

      <div class="speeds">
        <button
          v-for="option in [1, 2, 4]"
          :key="option"
          class="speed"
          :class="{ on: speed === option }"
          @click="$emit('speed', option)"
        >
          {{ option }}×
        </button>
      </div>
    </div>

    <div class="line progress-line">
      <span class="status" :class="statusTone">{{ statusText }}</span>
      <input
        class="range"
        type="range"
        min="0"
        max="1000"
        :value="Math.round((snapshot.progress || 0) * 1000)"
        :disabled="snapshot.status === 'IDLE' || busy"
        @change="$emit('seek', Number($event.target.value) / 1000)"
      />
      <span class="mono muted small-text">{{ Math.round((snapshot.progress || 0) * 100) }}%</span>
      <span class="mono small-text" v-if="snapshot.simDate">
        {{ snapshot.simDate }} {{ snapshot.simTime }}
      </span>
      <span class="mono muted small-text">剩余 {{ remainText }}</span>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({
  snapshot: { type: Object, default: () => ({ status: 'IDLE', progress: 0 }) },
  events: { type: Array, default: () => [] },
  selectedId: { type: String, default: '' },
  speed: { type: Number, default: 1 },
  roundSeconds: { type: Number, default: 300 },
  busy: { type: Boolean, default: false }
})

const emit = defineEmits(['select', 'start', 'pause', 'resume', 'skip', 'speed', 'seek'])
const localSeconds = ref(props.roundSeconds)

watch(
  () => props.roundSeconds,
  (value) => {
    localSeconds.value = value
  }
)

const statusText = computed(
  () =>
    ({
      IDLE: '未开始',
      RUNNING: '回放中',
      PAUSED: '已暂停',
      FINISHED: '本回合结束'
    })[props.snapshot.status] || props.snapshot.status
)

const statusTone = computed(() => (props.snapshot.status === 'RUNNING' ? 'live' : ''))

const remainText = computed(() => {
  const seconds = Math.ceil((props.snapshot.roundRemainMs || 0) / 1000)
  if (!seconds) return '—'
  const minute = Math.floor(seconds / 60)
  const second = String(seconds % 60).padStart(2, '0')
  return `${minute}:${second}`
})

function start() {
  emit('start', { roundSeconds: localSeconds.value })
}
</script>

<style scoped>
.controls { display: flex; flex-direction: column; gap: 10px; }
.line { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.select {
  flex: 1;
  min-width: 240px;
  padding: 7px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: #fff;
  color: var(--color-text);
  font: inherit;
}
.select.small { flex: none; min-width: 130px; }
.speeds { display: flex; gap: 4px; margin-left: auto; }
.speed { padding: 4px 10px; font-size: 12px; }
.speed.on { border-color: var(--color-primary); color: var(--color-primary); background: var(--color-primary-soft); }
.progress-line { gap: 10px; }
.range { flex: 1; min-width: 140px; accent-color: var(--color-primary); }
.status {
  font-size: 12px;
  padding: 2px 10px;
  border-radius: 999px;
  background: #f1f5f9;
  color: var(--color-text-secondary);
  white-space: nowrap;
}
.status.live { background: #ecfdf5; color: #047857; }
.small-text { font-size: 12px; white-space: nowrap; }
</style>