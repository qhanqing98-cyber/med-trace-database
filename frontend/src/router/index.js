import { createRouter, createWebHistory } from 'vue-router'
import { useUserStore } from '../stores/user'

/**
 * 路由表：每个页面都懒加载，首屏只下载登录/布局所需的代码。
 *
 * meta.roles 是"菜单可见性"的声明，不是安全边界：
 * 后端每个接口都会按角色再校验一次，前端拦不住也不该靠前端拦。
 */
const ALL = ['ADMIN', 'PURCHASER', 'WAREHOUSE', 'SALES', 'QA']

const routes = [
  {
    path: '/login',
    name: 'login',
    component: () => import('../views/LoginView.vue'),
    meta: { title: '登录', public: true },
  },
  {
    path: '/',
    component: () => import('../layouts/MainLayout.vue'),
    children: [
      { path: '', name: 'home', component: () => import('../views/HomeView.vue'), meta: { title: '工作台' } },
      {
        path: 'master/drugs',
        name: 'drugs',
        component: () => import('../views/master/DrugsView.vue'),
        meta: { title: '药品档案', roles: ['ADMIN'] },
      },
      {
        path: 'master/suppliers',
        name: 'suppliers',
        component: () => import('../views/master/SuppliersView.vue'),
        meta: { title: '供应商', roles: ['ADMIN'] },
      },
      {
        path: 'master/customers',
        name: 'customers',
        component: () => import('../views/master/CustomersView.vue'),
        meta: { title: '客户', roles: ['ADMIN'] },
      },
      {
        path: 'master/warehouses',
        name: 'warehouses',
        component: () => import('../views/master/WarehousesView.vue'),
        meta: { title: '仓库与库位', roles: ['ADMIN'] },
      },
      {
        path: 'purchase/orders',
        name: 'purchase-orders',
        component: () => import('../views/purchase/PurchaseOrdersView.vue'),
        meta: { title: '采购订单', roles: ['ADMIN', 'PURCHASER', 'WAREHOUSE'] },
      },
      {
        path: 'inbound/inbounds',
        name: 'inbounds',
        component: () => import('../views/inbound/InboundsView.vue'),
        meta: { title: '验收入库', roles: ['ADMIN', 'WAREHOUSE', 'PURCHASER'] },
      },
      {
        path: 'inventory',
        name: 'inventory',
        component: () => import('../views/inventory/InventoryView.vue'),
        meta: { title: '库存台账', roles: ALL },
      },
      {
        path: 'sales/orders',
        name: 'sales-orders',
        component: () => import('../views/sales/SalesOrdersView.vue'),
        meta: { title: '销售订单', roles: ['ADMIN', 'SALES', 'WAREHOUSE'] },
      },
      {
        path: 'sales/deliveries',
        name: 'deliveries',
        component: () => import('../views/sales/DeliveriesView.vue'),
        meta: { title: '出库单', roles: ['ADMIN', 'WAREHOUSE', 'SALES'] },
      },
      {
        path: 'returns',
        name: 'returns',
        component: () => import('../views/returns/ReturnsView.vue'),
        meta: { title: '退货与质检', roles: ALL },
      },
      {
        path: 'recalls',
        name: 'recalls',
        component: () => import('../views/recall/RecallsView.vue'),
        meta: { title: '召回管理', roles: ALL },
      },
      {
        path: 'finance/receivables',
        name: 'receivables',
        component: () => import('../views/finance/ReceivablesView.vue'),
        meta: { title: '应收与收款', roles: ['ADMIN', 'SALES'] },
      },
      {
        path: 'reports/stock-flow',
        name: 'stock-flow',
        component: () => import('../views/report/StockFlowView.vue'),
        meta: { title: '收发存报表', roles: ALL },
      },
      {
        path: 'reports/turnover',
        name: 'turnover',
        component: () => import('../views/report/TurnoverView.vue'),
        meta: { title: '购销与毛利', roles: ALL },
      },
      {
        path: 'reports/quality',
        name: 'quality',
        component: () => import('../views/report/QualityView.vue'),
        meta: { title: '质量看板', roles: ALL },
      },
      {
        path: 'reports/trace',
        name: 'trace',
        component: () => import('../views/report/TraceView.vue'),
        meta: { title: '批次追溯', roles: ALL },
      },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach(async (to) => {
  const store = useUserStore()
  if (to.meta.public) {
    return store.token ? { path: '/' } : true
  }
  if (!store.token) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  // 有 token 但没用户信息（例如手删了 localStorage 里的 user）时补拉一次
  if (!store.user) {
    try {
      await store.loadMe()
    } catch {
      store.logout()
      return { path: '/login', query: { redirect: to.fullPath } }
    }
  }
  if (to.meta.roles && !store.hasRole(to.meta.roles)) {
    return { path: '/' }
  }
  return true
})

router.afterEach((to) => {
  document.title = to.meta.title
    ? `${to.meta.title} · 药品追溯系统`
    : '药品批次购销与质量追溯管理系统'
})

export default router
