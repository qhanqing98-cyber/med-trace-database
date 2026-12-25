<script setup>
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useUserStore } from '../stores/user'

const route = useRoute()
const router = useRouter()
const store = useUserStore()

const formRef = ref()
const loading = ref(false)
const form = reactive({ username: 'admin', password: '123456' })

const rules = {
  username: [{ required: true, message: '请输入账号', trigger: 'blur' }],
  password: [{ required: true, message: '请输入口令', trigger: 'blur' }],
}

// 演示账号：课程设计答辩时直接点选，不用记五个账号
const accounts = [
  { username: 'admin', role: '管理员' },
  { username: 'caigou', role: '采购员' },
  { username: 'cangku', role: '仓管' },
  { username: 'xiaoshou', role: '销售员' },
  { username: 'zhijian', role: '质检' },
]

function pick(item) {
  form.username = item.username
  form.password = '123456'
}

async function submit() {
  await formRef.value.validate()
  loading.value = true
  try {
    const user = await store.login({ username: form.username, password: form.password })
    ElMessage.success(`欢迎，${user.real_name}`)
    router.replace(route.query.redirect || '/')
  } catch {
    // 错误提示由 http 拦截器统一弹出，这里只需要恢复按钮状态
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login">
    <div class="login__panel">
      <div class="login__intro">
        <el-icon :size="30"><FirstAidKit /></el-icon>
        <h1>药品批次购销与质量追溯管理系统</h1>
        <p>采购 → 验收入库 → FEFO 出库 → 退货质检 → 召回处置 → 追溯报表</p>
        <ul>
          <li>批次是最小追溯单元，库存按批次 × 库位记账</li>
          <li>可售量 = 质检合格 + 批次正常 + 未过期</li>
          <li>任何变动都写流水，报表与账面永远可对平</li>
        </ul>
      </div>

      <div class="login__form card">
        <h2>登录</h2>
        <el-form ref="formRef" :model="form" :rules="rules" label-position="top" @keyup.enter="submit">
          <el-form-item label="账号" prop="username">
            <el-input v-model="form.username" placeholder="请输入账号" :prefix-icon="'User'" />
          </el-form-item>
          <el-form-item label="口令" prop="password">
            <el-input
              v-model="form.password"
              type="password"
              show-password
              placeholder="请输入口令"
              :prefix-icon="'Lock'"
            />
          </el-form-item>
          <el-button type="primary" class="login__submit" :loading="loading" @click="submit">
            登录系统
          </el-button>
        </el-form>

        <div class="login__demo">
          <div class="muted">演示账号（口令 123456），点击即可填入：</div>
          <div class="login__chips">
            <el-tag
              v-for="item in accounts"
              :key="item.username"
              class="login__chip"
              effect="plain"
              @click="pick(item)"
            >
              {{ item.username }} · {{ item.role }}
            </el-tag>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.login {
  min-height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: radial-gradient(circle at 20% 20%, #1e3a8a 0%, #0f172a 55%, #020617 100%);
}
.login__panel {
  display: grid;
  grid-template-columns: 1.1fr 420px;
  gap: 48px;
  max-width: 1040px;
  width: 100%;
  align-items: center;
}
.login__intro {
  color: #e2e8f0;
}
.login__intro h1 {
  font-size: 26px;
  margin: 14px 0 10px;
  line-height: 1.4;
}
.login__intro p {
  color: #94a3b8;
  margin: 0 0 18px;
}
.login__intro ul {
  padding-left: 18px;
  color: #cbd5e1;
  line-height: 2;
  font-size: 13px;
}
.login__form h2 {
  margin: 0 0 4px;
  font-size: 20px;
}
.login__submit {
  width: 100%;
}
.login__demo {
  margin-top: 18px;
  font-size: 12px;
}
.login__chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
}
.login__chip {
  cursor: pointer;
}
@media (max-width: 900px) {
  .login__panel {
    grid-template-columns: 1fr;
    gap: 24px;
  }
  .login__intro ul {
    display: none;
  }
}
</style>
