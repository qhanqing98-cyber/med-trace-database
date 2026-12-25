<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { useUserStore } from '../stores/user'

const route = useRoute()
const router = useRouter()
const store = useUserStore()

/**
 * 菜单：显式声明结构而不是从路由表反推。
 * 反推虽然省代码，但"分组、顺序、图标"这些展示信息还是要单独配一遍，
 * 不如一次写清楚，读的人能直接看到整个系统的功能地图。
 */
const MENUS = [
  { path: '/', title: '工作台', icon: 'HomeFilled' },
  {
    title: '主数据',
    icon: 'Files',
    roles: ['ADMIN'],
    children: [
      { path: '/master/drugs', title: '药品档案' },
      { path: '/master/suppliers', title: '供应商' },
      { path: '/master/customers', title: '客户' },
      { path: '/master/warehouses', title: '仓库与库位' },
    ],
  },
  {
    title: '采购与入库',
    icon: 'ShoppingCart',
    roles: ['ADMIN', 'PURCHASER', 'WAREHOUSE'],
    children: [
      { path: '/purchase/orders', title: '采购订单' },
      { path: '/inbound/inbounds', title: '验收入库' },
    ],
  },
  { path: '/inventory', title: '库存台账', icon: 'Box', roles: ['ADMIN', 'PURCHASER', 'WAREHOUSE', 'SALES', 'QA'] },
  {
    title: '销售',
    icon: 'Sell',
    roles: ['ADMIN', 'SALES', 'WAREHOUSE'],
    children: [
      { path: '/sales/orders', title: '销售订单' },
      { path: '/sales/deliveries', title: '出库单' },
    ],
  },
  {
    title: '质量管理',
    icon: 'FirstAidKit',
    roles: ['ADMIN', 'PURCHASER', 'WAREHOUSE', 'SALES', 'QA'],
    children: [
      { path: '/returns', title: '退货与质检' },
      { path: '/recalls', title: '召回管理' },
    ],
  },
  { path: '/finance/receivables', title: '应收与收款', icon: 'Money', roles: ['ADMIN', 'SALES'] },
  {
    title: '报表中心',
    icon: 'DataLine',
    roles: ['ADMIN', 'PURCHASER', 'WAREHOUSE', 'SALES', 'QA'],
    children: [
      { path: '/reports/stock-flow', title: '收发存报表' },
      { path: '/reports/turnover', title: '购销与毛利' },
      { path: '/reports/quality', title: '质量看板' },
      { path: '/reports/trace', title: '批次追溯' },
    ],
  },
]

const menus = computed(() => MENUS.filter((item) => store.hasRole(item.roles)))
const activePath = computed(() => route.path)
const currentTitle = computed(() => route.meta.title || '工作台')

const ROLE_LABEL = {
  ADMIN: '管理员',
  PURCHASER: '采购员',
  WAREHOUSE: '仓管',
  SALES: '销售员',
  QA: '质检',
}

async function handleLogout() {
  await ElMessageBox.confirm('确定退出登录吗？', '提示', { type: 'warning' })
  store.logout()
  router.replace('/login')
}
</script>

<template>
  <el-container class="layout">
    <el-aside width="220px" class="layout__aside">
      <div class="brand">
        <el-icon :size="22"><FirstAidKit /></el-icon>
        <div>
          <div class="brand__name">药品追溯</div>
          <div class="brand__sub">批次购销 · 质量管理</div>
        </div>
      </div>
      <el-menu :default-active="activePath" router class="layout__menu">
        <template v-for="item in menus" :key="item.title">
          <el-sub-menu v-if="item.children" :index="item.title">
            <template #title>
              <el-icon><component :is="item.icon" /></el-icon>
              <span>{{ item.title }}</span>
            </template>
            <el-menu-item v-for="child in item.children" :key="child.path" :index="child.path">
              {{ child.title }}
            </el-menu-item>
          </el-sub-menu>
          <el-menu-item v-else :index="item.path">
            <el-icon><component :is="item.icon" /></el-icon>
            <span>{{ item.title }}</span>
          </el-menu-item>
        </template>
      </el-menu>
    </el-aside>

    <el-container>
      <el-header class="layout__header">
        <div class="crumb">
          <span class="muted">首页</span>
          <el-icon><ArrowRight /></el-icon>
          <span>{{ currentTitle }}</span>
        </div>
        <el-dropdown trigger="click">
          <div class="user">
            <el-avatar :size="30">{{ (store.user?.real_name || 'U').slice(0, 1) }}</el-avatar>
            <div class="user__meta">
              <div class="user__name">{{ store.user?.real_name || store.user?.username }}</div>
              <div class="user__role">{{ ROLE_LABEL[store.user?.role_code] || store.user?.role_code }}</div>
            </div>
            <el-icon><ArrowDown /></el-icon>
          </div>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item @click="handleLogout">退出登录</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </el-header>

      <el-main class="layout__main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.layout {
  height: 100%;
}
.layout__aside {
  background: #0f172a;
  color: #cbd5e1;
  display: flex;
  flex-direction: column;
}
.brand {
  display: flex;
  gap: 10px;
  align-items: center;
  padding: 18px 16px;
  color: #e2e8f0;
  border-bottom: 1px solid rgba(148, 163, 184, 0.18);
}
.brand__name {
  font-size: 16px;
  font-weight: 600;
  letter-spacing: 1px;
}
.brand__sub {
  font-size: 11px;
  color: #94a3b8;
  margin-top: 2px;
}
.layout__menu {
  border-right: none;
  background: transparent;
  --el-menu-bg-color: transparent;
  --el-menu-text-color: #cbd5e1;
  --el-menu-hover-bg-color: rgba(148, 163, 184, 0.12);
  --el-menu-active-color: #ffffff;
  flex: 1;
}
.layout__menu :deep(.el-menu-item.is-active) {
  background: var(--med-primary);
}
.layout__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: #fff;
  border-bottom: 1px solid #e5e7eb;
  height: 56px;
}
.crumb {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
}
.user {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
}
.user__meta {
  line-height: 1.2;
}
.user__name {
  font-size: 13px;
  font-weight: 600;
}
.user__role {
  font-size: 11px;
  color: var(--med-muted);
}
.layout__main {
  padding: 0;
  background: var(--med-bg);
  overflow-y: auto;
}
</style>
