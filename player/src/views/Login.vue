<template>
  <div class="login-page">
    <div class="login-card card">
      <div class="login-brand">
        <el-icon :size="30" color="var(--color-primary)"><Coin /></el-icon>
        <h1>财富盲盒</h1>
        <p>模拟投资比赛 · 选手登录</p>
      </div>

      <el-form ref="formRef" :model="form" :rules="rules" label-position="top" @submit.prevent>
        <el-form-item label="姓名" prop="name">
          <el-input v-model="form.name" placeholder="请输入真实姓名" maxlength="20" />
        </el-form-item>
        <el-form-item label="学号" prop="studentNo">
          <el-input v-model="form.studentNo" placeholder="请输入学号" maxlength="32" />
        </el-form-item>
        <el-form-item label="昵称" prop="nickname">
          <el-input v-model="form.nickname" placeholder="请输入昵称" maxlength="20" />
        </el-form-item>
        <el-form-item label="邀请码" prop="inviteCode">
          <el-input v-model="form.inviteCode" placeholder="请输入管理员提供的邀请码" maxlength="32" />
        </el-form-item>

        <el-button
          type="primary"
          size="large"
          class="login-btn"
          :loading="loading"
          @click="onSubmit"
        >
          进入比赛
        </el-button>
      </el-form>

      <p class="login-tip">本页面仅用于模拟教学，不涉及任何真实资金交易。</p>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { login } from '@/stores/app.js'

const router = useRouter()
const formRef = ref()
const loading = ref(false)

const form = ref({ name: '', studentNo: '', nickname: '', inviteCode: '' })

const rules = {
  name: [{ required: true, message: '请输入姓名', trigger: 'blur' }],
  studentNo: [{ required: true, message: '请输入学号', trigger: 'blur' }],
  nickname: [{ required: true, message: '请输入昵称', trigger: 'blur' }],
  inviteCode: [{ required: true, message: '请输入邀请码', trigger: 'blur' }]
}

async function onSubmit() {
  await formRef.value.validate(async (valid) => {
    if (!valid) return
    loading.value = true
    try {
      await login(form.value)
      ElMessage.success('登录成功')
      router.replace({ name: 'lobby' })
    } catch (e) {
      ElMessage.error(e.message || '登录失败')
    } finally {
      loading.value = false
    }
  })
}
</script>

<style scoped>
.login-page {
  min-height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: linear-gradient(135deg, #eff4ff 0%, #f3f5f9 60%);
}

.login-card {
  width: 100%;
  max-width: 400px;
  padding: 32px 28px;
}

.login-brand {
  text-align: center;
  margin-bottom: 24px;
}
.login-brand h1 {
  margin: 10px 0 4px;
  font-size: 24px;
}
.login-brand p {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: 14px;
}

.login-btn {
  width: 100%;
}

.login-tip {
  margin: 16px 0 0;
  text-align: center;
  font-size: 12px;
  color: var(--color-text-muted);
}
</style>
