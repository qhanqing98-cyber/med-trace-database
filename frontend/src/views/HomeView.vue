<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { quality, receivables } from '../api/report'
import { useUserStore } from '../stores/user'
import { fmtMoney, fmtQty } from '../utils/format'

const router = useRouter()
const store = useUserStore()
const loading = ref(false)
const summary = ref(null)
const finance = ref(null)

const canSeeFinance = computed(() => store.hasRole(['ADMIN', 'SALES']))

const cards = computed(() => {
  // 注意层级：数字都在 quality().summary 里，清单在外层
  const s = summary.value?.summary || {}
  return [
    { label: '库存总量', value: fmtQty(s.total_on_hand), hint: '全部批次账面量合计', color: '#1f6feb' },
    { label: '临期批次', value: s.expiring_cnt ?? '-', hint: '90 天内到期且有库存', color: '#d97706' },
    { label: '冻结/隔离', value: s.frozen_cnt ?? '-', hint: '召回/过期/待检不可售', color: '#dc2626' },
    { label: '召回进行中', value: s.active_recall_cnt ?? '-', hint: '未关闭的召回单', color: '#7c3aed' },
  ]
})

const shortcuts = computed(() =>
  [
    { title: '采购下单', path: '/purchase/orders', roles: ['ADMIN', 'PURCHASER', 'WAREHOUSE'], icon: 'ShoppingCart' },
    { title: '验收入库', path: '/inbound/inbounds', roles: ['ADMIN', 'WAREHOUSE', 'PURCHASER'], icon: 'Box' },
    { title: '销售出库', path: '/sales/orders', roles: ['ADMIN', 'SALES', 'WAREHOUSE'], icon: 'Sell' },
    { title: '退货质检', path: '/returns', roles: null, icon: 'RefreshLeft' },
    { title: '召回处置', path: '/recalls', roles: null, icon: 'Warning' },
    { title: '质量看板', path: '/reports/quality', roles: null, icon: 'DataLine' },
  ].filter((item) => store.hasRole(item.roles)),
)

async function load() {
  loading.value = true
  try {
    summary.value = await quality()
    if (canSeeFinance.value) {
      finance.value = await receivables()
    }
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page" v-loading="loading">
    <h2 class="page__title">工作台</h2>
    <p class="page__desc">
      这里汇总"今天需要处理的质量风险"。数字全部来自报表接口，与库存台账、应收台账同源，不存在两套算法。
    </p>

    <el-row :gutter="14">
      <el-col v-for="card in cards" :key="card.label" :xs="24" :sm="12" :md="6">
        <div class="card stat">
          <div class="stat__label">{{ card.label }}</div>
          <div class="stat__value" :style="{ color: card.color }">{{ card.value }}</div>
          <div class="stat__hint">{{ card.hint }}</div>
        </div>
      </el-col>
    </el-row>

    <el-row :gutter="14" style="margin-top: 14px">
      <el-col :xs="24" :md="16">
        <div class="card">
          <div class="section-title">
            质量风险清单
            <el-tag v-if="summary" :type="summary.summary.ledger_mismatch_cnt === 0 ? 'success' : 'danger'" size="small">
              对账差异 {{ summary.summary.ledger_mismatch_cnt }}
            </el-tag>
          </div>
          <el-empty v-if="!summary || summary.expiring.length === 0" description="暂无临期批次" :image-size="70" />
          <el-table v-else :data="summary.expiring.slice(0, 5)" size="small">
            <el-table-column prop="batch_no" label="批号" min-width="120" />
            <el-table-column prop="generic_name" label="药品" min-width="140" />
            <el-table-column prop="days_left" label="剩余天数" width="100" align="right">
              <template #default="{ row }">
                <span style="color: #d97706">{{ row.days_left }}</span>
              </template>
            </el-table-column>
            <el-table-column label="账面量" width="110" align="right">
              <template #default="{ row }">{{ fmtQty(row.qty_on_hand) }}</template>
            </el-table-column>
          </el-table>
        </div>
      </el-col>
      <el-col :xs="24" :md="8">
        <div class="card finance">
          <div class="section-title">应收概览</div>
          <template v-if="finance">
            <div class="finance__row">
              <span>应收总额</span>
              <b class="num">¥ {{ fmtMoney(finance.totals.ar_total) }}</b>
            </div>
            <div class="finance__row">
              <span>已收</span>
              <b class="num">¥ {{ fmtMoney(finance.totals.received_total) }}</b>
            </div>
            <div class="finance__row">
              <span>未收</span>
              <b class="num" style="color: #dc2626">¥ {{ fmtMoney(finance.totals.outstanding) }}</b>
            </div>
            <el-button text type="primary" @click="router.push('/finance/receivables')">去收款 →</el-button>
          </template>
          <div v-else class="muted" style="font-size: 13px">当前岗位不涉及财务视图</div>
        </div>
      </el-col>
    </el-row>

    <div class="card" style="margin-top: 14px">
      <div class="section-title">快捷入口</div>
      <div class="shortcuts">
        <div v-for="item in shortcuts" :key="item.path" class="shortcut" @click="router.push(item.path)">
          <el-icon :size="20"><component :is="item.icon" /></el-icon>
          <span>{{ item.title }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stat {
  margin-bottom: 4px;
}
.stat__label {
  color: var(--med-muted);
  font-size: 13px;
}
.stat__value {
  font-size: 26px;
  font-weight: 700;
  margin: 6px 0 2px;
  font-variant-numeric: tabular-nums;
}
.stat__hint {
  color: var(--med-muted);
  font-size: 12px;
}
.section-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-weight: 600;
  margin-bottom: 12px;
}
.finance__row {
  display: flex;
  justify-content: space-between;
  padding: 8px 0;
  border-bottom: 1px dashed #e5e7eb;
  font-size: 13px;
}
.shortcuts {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 10px;
}
.shortcut {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 14px;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  cursor: pointer;
  font-size: 13px;
  transition: all 0.15s;
}
.shortcut:hover {
  border-color: var(--med-primary);
  color: var(--med-primary);
  background: #f5f8ff;
}
</style>
