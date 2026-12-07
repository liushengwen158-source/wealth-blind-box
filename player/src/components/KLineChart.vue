<template>
  <div ref="container" class="chart" :style="{ height }"></div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { shortVolume, yuan } from '../api/market'

const props = defineProps({
  bars: { type: Array, default: () => [] },
  height: { type: String, default: '320px' }
})

const container = ref(null)
let chart = null
let observer = null

function movingAverage(closes, days) {
  return closes.map((_, index) => {
    if (index < days - 1) return '-'
    const window = closes.slice(index - days + 1, index + 1)
    return window.reduce((sum, value) => sum + value, 0) / days
  })
}

function render() {
  if (!chart) return
  const bars = props.bars || []
  if (!bars.length) {
    chart.clear()
    return
  }
  const dates = bars.map((bar) => bar.ts.slice(0, 10))
  const candles = bars.map((bar) => [bar.open / 100, bar.close / 100, bar.low / 100, bar.high / 100])
  const closes = bars.map((bar) => bar.close / 100)
  const volumes = bars.map((bar) => ({
    value: bar.volume,
    itemStyle: { color: bar.close >= bar.open ? 'rgba(229,72,77,.55)' : 'rgba(24,160,88,.55)' }
  }))

  chart.setOption(
    {
      animation: false,
      legend: {
        top: 0,
        right: 10,
        itemWidth: 14,
        itemHeight: 8,
        textStyle: { color: '#6b7280', fontSize: 11 }
      },
      grid: [
        { left: 58, right: 20, top: 28, height: '56%' },
        { left: 58, right: 20, top: '72%', height: '12%' }
      ],
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        backgroundColor: 'rgba(255,255,255,.96)',
        borderColor: '#e5e7eb',
        textStyle: { color: '#1f2937', fontSize: 12 },
        formatter(params) {
          const candle = params.find((item) => item.seriesType === 'candlestick')
          if (!candle) return ''
          const [open, close, low, high] = candle.value
          const pct = ((close - open) / open) * 100
          return [
            `<b>${candle.axisValue}</b>`,
            `开盘 ${open.toFixed(2)}　收盘 ${close.toFixed(2)}`,
            `最高 ${high.toFixed(2)}　最低 ${low.toFixed(2)}`,
            `涨跌 ${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%（相对开盘）`
          ].join('<br/>')
        }
      },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      xAxis: [
        {
          type: 'category',
          data: dates,
          boundaryGap: true,
          axisLine: { lineStyle: { color: '#e5e7eb' } },
          axisLabel: { color: '#9ca3af', fontSize: 10 },
          axisTick: { show: false }
        },
        {
          type: 'category',
          gridIndex: 1,
          data: dates,
          boundaryGap: true,
          axisLabel: { show: false },
          axisLine: { lineStyle: { color: '#e5e7eb' } },
          axisTick: { show: false }
        }
      ],
      yAxis: [
        {
          scale: true,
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
      dataZoom: [{ type: 'inside', xAxisIndex: [0, 1], start: 0, end: 100 }],
      series: [
        {
          name: '日K',
          type: 'candlestick',
          data: candles,
          itemStyle: {
            color: '#e5484d',
            color0: '#18a058',
            borderColor: '#e5484d',
            borderColor0: '#18a058'
          }
        },
        {
          name: 'MA5',
          type: 'line',
          data: movingAverage(closes, 5),
          smooth: true,
          showSymbol: false,
          lineStyle: { width: 1, color: '#f59e0b' }
        },
        {
          name: 'MA10',
          type: 'line',
          data: movingAverage(closes, 10),
          smooth: true,
          showSymbol: false,
          lineStyle: { width: 1, color: '#2563eb' }
        },
        {
          name: '成交量',
          type: 'bar',
          xAxisIndex: 1,
          yAxisIndex: 1,
          data: volumes,
          barWidth: '50%'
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

watch(() => props.bars, render, { deep: true })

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