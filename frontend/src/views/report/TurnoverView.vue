<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { turnover } from '../../api/report'
import { fmtMoney, fmtQty } from '../../utils/format'

/**
 * 购销与毛利报表。
 *
 * 口径来源：后端 /reports/turnover，销售、退货、采购三块各自按药品聚合后在服务层合并：
 * - 销售：已确认出库单（delivery.status = CONFIRMED）按 shipped_at 落在区间内，
 *   销售额 = qty × 销售单价，销售成本 = qty × 批次单位成本，毛利 = 销售额 − 销售成本；
 * - 退货：只统计已结案退货（sales_return.status = CLOSED），按原单价冲减收入；
 * - 净销售额 = 销售额 − 已结案退货额（未结案的退货还在质检，不能冲收入）；
 * - 采购：已确认入库单按 confirmed_at 落在区间内，采购额 = qty × 进价。
 * 服务层只做加法，不做任何金额重算，因此这里展示的每一列都能在业务单据上查到出处。
 */
const loading = ref(false)
const rows = ref([])
const totals = ref(null)
const dateRange = ref(defaultRange())

/** 默认最近 30 天（含今天），与后端不传日期时的默认区间保持一致 */
function defaultRange() {
  const today = new Date()
  const from = new Date(today.getTime() - 29 * 24 * 60 * 60 * 1000)
  return [isoDate(from), isoDate(today)]
}

/** 用本地时区拼日期，避免 toISOString() 的 UTC 偏移把日期算错一天 */
function isoDate(date) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

const cards = computed(() => {
  const t = totals.value || {}
  return [
    { label: '销售额', value: `¥ ${fmtMoney(t.sale_amount)}`, hint: '已确认出库单的销售金额', color: '#1f6feb' },
    { label: '毛利', value: `¥ ${fmtMoney(t.gross_profit)}`, hint: '销售额 − 销售成本', color: '#16a34a' },
    { label: '退货额', value: `¥ ${fmtMoney(t.return_amount)}`, hint: '仅已结案退货', color: '#dc2626' },
    { label: '净销售额', value: `¥ ${fmtMoney(t.net_amount)}`, hint: '销售额 − 已结案退货', color: '#7c3aed' },
    { label: '采购额', value: `¥ ${fmtMoney(t.purchase_amount)}`, hint: '已确认入库单的进价合计', color: '#d97706' },
  ]
})

const MONEY_PROPS = ['sale_amount', 'sale_cost', 'gross_profit', 'return_amount', 'net_amount', 'purchase_amount']
const QTY_PROPS = ['sale_qty', 'return_qty', 'purchase_qty']

/** 表尾合计：金额与数量分开格式化，直接取后端 totals，不在前端再求和 */
function summaryMethod({ columns }) {
  const t = totals.value
  return columns.map((col, index) => {
    if (index === 0) return '合计'
    if (!t) return ''
    if (MONEY_PROPS.includes(col.property)) return fmtMoney(t[col.property])
    if (QTY_PROPS.includes(col.property)) return fmtQty(t[col.property])
    return ''
  })
}

async function load() {
  if (!dateRange.value || dateRange.value.length !== 2) {
    ElMessage.warning('请选择日期区间')
    return
  }
  loading.value = true
  try {
    const data = await turnover({
      date_from: dateRange.value[0],
      date_to: dateRange.value[1],
    })
    rows.value = data.items
    totals.value = data.totals
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <h2 class="page__title">购销与毛利</h2>
    <p class="page__desc">
      按药品合并销售、退货、采购三块单据。毛利用出库时锁定的批次成本计算，
      退货只认已结案的（未结案还在质检，不冲收入），所以净销售额 = 销售 − 已结案退货。
    </p>

    <div class="card">
      <div class="toolbar">
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          :clearable="false"
          style="width: 260px"
        />
        <el-button type="primary" @click="load">
          <el-icon><Search /></el-icon>查询
        </el-button>
      </div>

      <div class="cards">
        <div v-for="card in cards" :key="card.label" class="stat">
          <div class="stat__label">{{ card.label }}</div>
          <div class="stat__value num" :style="{ color: card.color }">{{ card.value }}</div>
          <div class="stat__hint">{{ card.hint }}</div>
        </div>
      </div>

      <el-table
        v-loading="loading"
        :data="rows"
        border
        stripe
        show-summary
        :summary-method="summaryMethod"
        empty-text="所选区间没有购销单据"
      >
        <el-table-column prop="drug_code" label="药品编码" width="110" fixed />
        <el-table-column prop="generic_name" label="通用名" min-width="150" fixed />
        <el-table-column prop="base_unit" label="单位" width="70" align="center" />
        <el-table-column prop="sale_qty" label="销售数量" width="110" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.sale_qty) }}</template>
        </el-table-column>
        <el-table-column prop="sale_amount" label="销售额" width="130" align="right" class-name="num">
          <template #default="{ row }">{{ fmtMoney(row.sale_amount) }}</template>
        </el-table-column>
        <el-table-column prop="sale_cost" label="销售成本" width="130" align="right" class-name="num">
          <template #default="{ row }">{{ fmtMoney(row.sale_cost) }}</template>
        </el-table-column>
        <el-table-column prop="gross_profit" label="毛利" width="130" align="right" class-name="num">
          <template #default="{ row }">
            <span :style="{ color: Number(row.gross_profit) < 0 ? '#dc2626' : 'inherit' }">
              {{ fmtMoney(row.gross_profit) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="return_qty" label="退货数量" width="110" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.return_qty) }}</template>
        </el-table-column>
        <el-table-column prop="return_amount" label="退货额" width="130" align="right" class-name="num">
          <template #default="{ row }">{{ fmtMoney(row.return_amount) }}</template>
        </el-table-column>
        <el-table-column prop="net_amount" label="净销售额" width="130" align="right" class-name="num">
          <template #default="{ row }">{{ fmtMoney(row.net_amount) }}</template>
        </el-table-column>
        <el-table-column prop="purchase_qty" label="采购数量" width="110" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.purchase_qty) }}</template>
        </el-table-column>
        <el-table-column prop="purchase_amount" label="采购额" width="130" align="right" class-name="num">
          <template #default="{ row }">{{ fmtMoney(row.purchase_amount) }}</template>
        </el-table-column>
      </el-table>

      <p class="muted note">
        净销售额 = 销售 − 已结案退货。退货按原销售单价冲减，未结案（待质检/质检中）的退货不参与冲减；
        采购额与销售额口径不同源，两者相减不是毛利，毛利只看出库成本。
      </p>
    </div>
  </div>
</template>

<style scoped>
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}
.stat {
  padding: 12px 14px;
  border: 1px solid #f0f2f5;
  border-radius: 8px;
}
.stat__label {
  color: var(--med-muted);
  font-size: 13px;
}
.stat__value {
  font-size: 22px;
  font-weight: 700;
  margin: 6px 0 2px;
}
.stat__hint {
  color: var(--med-muted);
  font-size: 12px;
}
.note {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.7;
}
</style>
