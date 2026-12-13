<template>
  <el-tooltip :content="content" placement="top" :show-after="200" effect="light">
    <el-icon class="tip-icon"><QuestionFilled /></el-icon>
  </el-tooltip>
</template>

<script setup>
import { computed } from 'vue'
import { JARGON } from '@/utils/jargon.js'

const props = defineProps({
  // 词典里的术语 key，例如 term="强制平仓"
  term: String,
  // 也可以直接传一段自定义解释
  text: String,
})

const content = computed(() => props.text || JARGON[props.term] || '')
</script>

<style scoped>
.tip-icon {
  font-size: 14px;
  color: var(--color-text-muted, #c0c4cc);
  cursor: help;
  vertical-align: -2px;
  margin-left: 3px;
  transition: color 0.2s;
}
.tip-icon:hover {
  color: var(--color-primary, #409eff);
}
</style>
