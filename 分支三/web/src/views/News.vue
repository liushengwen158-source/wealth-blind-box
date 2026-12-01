<template>
  <div class="page-container">
    <el-alert
      type="info"
      :closable="false"
      show-icon
      title="历史重演，仅用于教学"
      description="以下新闻均为真实历史摘要，不改变当前行情，不构成任何投资建议。"
      style="margin-bottom: 16px"
    />

    <section class="card news-list">
      <article v-for="item in news" :key="item.id" class="news-item">
        <div class="news-head">
          <span class="news-title">{{ item.title }}</span>
          <el-tag size="small" type="info">{{ item.eventId }}</el-tag>
        </div>
        <p class="news-summary">{{ item.summary }}</p>
        <div class="news-meta">
          <span>{{ fmtDateTime(item.ts) }}</span>
          <span>来源：{{ item.source }}</span>
        </div>
      </article>
      <el-empty v-if="!news.length" description="暂无新闻" />
    </section>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { newsApi } from '@/api/modules.js'
import { fmtDateTime } from '@/utils/format.js'

const news = ref([])

async function loadNews() {
  try {
    const data = await newsApi.list()
    news.value = data.items || []
  } catch (e) {
    news.value = []
  }
}

onMounted(loadNews)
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
