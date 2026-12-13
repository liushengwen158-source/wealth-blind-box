<template>
  <div class="page-container">
    <el-alert
      type="info"
      :closable="false"
      show-icon
      title="历史重演，仅用于教学"
      description="以下为历史真实摘要，随本回合行情推进逐步放出；已经出现过的新闻和已结束回合的新闻都会一直保留，不改变行情，不构成投资建议。"
      style="margin-bottom: 16px"
    />

    <section class="card news-list">
      <article v-for="item in news" :key="item.id" class="news-item">
        <div class="news-head">
          <span class="news-title">{{ item.title }}</span>
          <el-tag v-if="item.round" size="small" :type="item.finished ? 'info' : 'success'">
            第 {{ item.round }} 回合{{ item.finished ? ' · 已结束' : ' · 进行中' }}
          </el-tag>
          <el-tag size="small" type="info">{{ item.date || fmtDateTime(item.ts) }}</el-tag>
        </div>
        <p class="news-summary">{{ item.summary }}</p>
        <div class="news-meta">
          <span v-if="item.eventTitle">{{ item.eventTitle }}</span>
          <span v-if="simDate">模拟日期：{{ simDate }}</span>
          <span>来源：{{ item.source }}</span>
        </div>
      </article>
      <el-empty v-if="!news.length" description="还没有新闻，开赛后随行情推进陆续放出" />
    </section>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { newsApi } from '@/api/modules.js'
import { fmtDateTime } from '@/utils/format.js'

const news = ref([])
const simDate = ref('')
let timer = null

async function loadNews() {
  try {
    const data = await newsApi.list()
    news.value = data.items || []
    simDate.value = data.simDate || ''
  } catch (e) {
    news.value = []
  }
}

onMounted(() => {
  loadNews()
  // 回放推进时新新闻会自动出现，20 秒拉一次就够
  timer = setInterval(loadNews, 20000)
})

onBeforeUnmount(() => clearInterval(timer))
</script>

<style scoped>
.news-list {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.news-item {
  padding-bottom: 16px;
  border-bottom: 1px solid var(--color-border);
}
.news-item:last-child {
  border-bottom: none;
  padding-bottom: 0;
}
.news-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
}
.news-title {
  font-weight: 600;
  font-size: 15px;
}
.news-summary {
  margin: 0 0 8px;
  line-height: 1.7;
  color: var(--color-text);
}
.news-meta {
  display: flex;
  gap: 16px;
  font-size: 12px;
  color: var(--color-text-muted);
}
</style>
