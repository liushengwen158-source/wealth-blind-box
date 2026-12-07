<template>
  <div class="ranking-page">
    <RankingBoard :token="token" :me="me" />
  </div>
</template>

<script setup>
import { computed } from 'vue'
import RankingBoard from './RankingBoard.vue'
import { getToken } from '@/api/http.js'
import { appState } from '@/stores/app.js'

const token = computed(() => getToken())
const me = computed(() => appState.user?.id ?? null)
</script>

<style scoped>
.ranking-page {
  max-width: 1180px;
  margin: 0 auto;
  padding: 20px 24px 48px;
}
</style>
