<template>
  <div ref="container" class="chart" :style="{ height }"></div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { shortVolume, yuan } from '../api/market'

const props = defineProps({
  bars: { type: Array, default: () => [] },
  prevClose: { type: Number, default: 0 },
  height: { type: String, default: '320px' }
})

const container = ref(null)
let chart = null
let observer = null

const UP = '#e5484d'
const DOWN = '#18a058'
const FLAT = '#6b7280'

function render() {
  if (!chart) return
  const bars = props.bars || []
  if (!bars.length) {
    chart.clear()
    return
  }
  const times = bars.map((bar) => bar.ts.slice(11, 16))
  const closes = bars.map((bar) => bar.close / 100)
  const volumes = bars.map((bar) => ({
    value: bar.volume,
    itemStyle: { color: bar.close >= bar.open ? 'rgba(229,72,77,.55)' : 'rgba(24,160,88,.55)' }
  }))
  const last = bars[bars.length - 1].close
  const color = !props.prevClose ? FLAT : last > props.prevClose ? UP : last < props.prevClose ? DOWN : FLAT
  const flat = new Set(closes).size === 1

  // 手工给 y 轴留白：一字板时如果交给 scale:true，会拉出 6~27 这种没信息量的坐标
  const anchor = props.prevClose ? props.prevClose / 100 : closes[0]
  const low = Math.min(...closes, anchor)
  const high = Math.max(...closes, anchor)
  const pad = Math.max((high - low) * 0.12, anchor * 0.008)

  chart.setOption(
    {
      animation: false,
      grid: [
        { left: 58, right: 58, top: 26, height: '58%' },
        { left: 58, right: 58, top: '76%', height: '14%' }
      ],
      axisPointer: { link: [{ xAxisIndex: 'all' }], label: { backgroundColor: '#6b7280' } },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        backgroundColor: 'rgba(255,255,255,.96)',
        borderColor: '#e5e7eb',
        textStyle: { color: '#1f2937', fontSize: 12 },
        formatter(params) {
          const bar = bars[params[0].dataIndex]
          const base = props.prevClose || bar.open
          const pct = ((bar.close - base) / base) * 100
          return [
            `<b>${bar.ts.slice(11, 16)}</b>`,
            `价格 ${yuan(bar.close)}`,
            `涨跌 ${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%`,
            `最高 ${yuan(bar.high)}　最低 ${yuan(bar.low)}`,
            `成交量 ${shortVolume(bar.volume)}`
          ].join('<br/>')
        }
      },
      xAxis: [
        {
          type: 'category',
          data: times,
          boundaryGap: false,
          axisLine: { lineStyle: { color: '#e5e7eb' } },
          axisLabel: { show: false },
          axisTick: { show: false }
        },
        {
          type: 'category',
          gridIndex: 1,
          data: times,
          boundaryGap: false,
          axisLine: { lineStyle: { color: '#e5e7eb' } },
          axisLabel: { color: '#9ca3af', fontSize: 10, interval: Math.max(0, Math.floor(times.length / 6) - 1) },
          axisTick: { show: false }
        }
      ],
      yAxis: [
        {
          min: Math.floor((low - pad) * 10) / 10,
          max: Math.ceil((high + pad) * 10) / 10,
          splitNumber: 4,
          axisLabel: { color: '#9ca3af', fontSize: 10, formatter: (value) => value.toFixed(2) },
          splitLine: { lineStyle: { color: '#f1f5f9' } }
        },
        {
          gridIndex: 1,
          splitNumber: 1,
          axisLabel: { show: false },
          splitLine: { show: false },
          axisLine: { show: false },
          axisTick: { show: false }
        }
      ],
      series: [
        {
          name: '价格',
          type: 'line',
          data: closes,
          showSymbol: false,
          lineStyle: { width: 1.6, color },
          itemStyle: { color },
          areaStyle: flat ? undefined : {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: color === UP ? 'rgba(229,72,77,.22)' : 'rgba(24,160,88,.22)' },
              { offset: 1, color: 'rgba(255,255,255,0)' }
            ])
          },
          markLine: props.prevClose
            ? {
                symbol: 'none',
                silent: true,
                data: [{ yAxis: props.prevClose / 100 }],
                lineStyle: { type: 'dashed', color: '#cbd5e1' },
                label: {
                  position: 'insideEndTop',
                  color: '#9ca3af',
                  fontSize: 10,
                  formatter: `昨收 ${yuan(props.prevClose)}`
                }
              }
            : undefined
        },
        {
          name: '成交量',
          type: 'bar',
          xAxisIndex: 1,
          yAxisIndex: 1,
          data: volumes,
          barWidth: '55%'
        }
      ]
    },
    { notMerge: true }
  )
}

onMounted(() => {
  chart = echarts.init(container.value)
  render()
  observer = new ResizeObserver(() => chart && chart.resize())
  observer.observe(container.value)
})

watch(() => [props.bars, props.prevClose], render, { deep: true })

onBeforeUnmount(() => {
  if (observer) observer.disconnect()
  if (chart) chart.dispose()
})
</script>

<style scoped>
.chart {
  width: 100%;
}
</style>