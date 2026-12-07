<template>
  <div class="page-container box-page">
    <section class="card box-card">
      <div v-if="!box" class="empty">
        <el-empty description="比赛开始后可开启本场盲盒" />
      </div>

      <template v-else-if="box.status === 'UNOPENED'">
        <div class="gift">
          <el-icon :size="72" color="var(--color-primary)"><Present /></el-icon>
          <h2>本场财富盲盒</h2>
          <p>开赛时抽取一次，卡片效果持续整场比赛。</p>
          <el-button type="primary" size="large" :loading="opening" @click="onOpen">
            立即开启
          </el-button>
        </div>
      </template>

      <template v-else>
        <div class="opened">
          <el-icon :size="72" color="var(--color-warning)"><Medal /></el-icon>
          <h2>{{ card?.name || '已开启' }}</h2>
          <el-tag :type="rarityType(card?.rarity)" effect="dark" size="small">
            {{ card?.rarity }}
          </el-tag>
          <p class="card-desc">{{ card?.description }}</p>
          <el-descriptions :column="1" border style="max-width: 420px; margin: 0 auto">
            <el-descriptions-item label="卡片编号">{{ card?.code }}</el-descriptions-item>
            <el-descriptions-item label="效果类型">{{ card?.effect?.type }}</el-descriptions-item>
            <el-descriptions-item label="生效次数">
              {{ card?.effect?.tradeCount ?? '—' }}
            </el-descriptions-item>
          </el-descriptions>
        </div>
      </template>
    </section>

    <section class="card rules-card">
      <h2 class="section-title">盲盒规则</h2>
      <ul class="rules">
        <li>开赛时抽取一次，每场仅一枚，卡片效果持续整场比赛。</li>
        <li>稀有度越高，效果越强：普通 &lt; 稀有 &lt; 史诗 &lt; 传说。</li>
        <li>卡片一经开启不可撤销、不可转让，结算时按实际生效次数计算。</li>
        <li>若盲盒尚未发放或比赛未开始，页面会提示等待。</li>
      </ul>
    </section>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { boxApi } from '@/api/modules.js'

const box = ref(null)
const card = ref(null)
const opening = ref(false)

function rarityType(rarity) {
  return { COMMON: 'info', RARE: 'success', EPIC: 'warning', LEGEND: 'danger' }[rarity] || 'info'
}

async function loadBox() {
  try {
    const data = await boxApi.me()
    box.value = data.box
    card.value = data.box?.card || null
  } catch (e) {
    ElMessage.error(e.message || '盲盒信息加载失败')
  }
}

async function onOpen() {
  opening.value = true
  try {
    const data = await boxApi.open()
    card.value = data.card
    box.value = { ...box.value, status: 'OPENED' }
    ElMessage.success(`开出卡片：${data.card.name}`)
  } catch (e) {
    ElMessage.error(e.message || '开启失败')
  } finally {
    opening.value = false
  }
}

onMounted(loadBox)
</script>

<style scoped>
.box-page {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
}
.box-card,
.rules-card {
  width: 100%;
  max-width: 720px;
}
.rules {
  margin: 0;
  padding-left: 18px;
  color: var(--color-text-secondary);
  line-height: 2;
  font-size: 14px;
}
.gift,
.opened {
  text-align: center;
  padding: 24px 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}
.gift p,
.card-desc {
  color: var(--color-text-secondary);
  margin: 0;
}
</style>
