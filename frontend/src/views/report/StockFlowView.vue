<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { stockFlow } from '../../api/report'
import { loadOptions } from '../../api/masterdata'
import { fmtQty } from '../../utils/format'

/**
 * 收发存报表。
 *
 * 口径来源：后端 /reports/stock-flow，全部从库存流水 stock_ledger 现算，不读任何汇总表：
 * - 期初 = 区间开始之前的流水净额（direction × change_qty）；
 * - 入库 = PURCHASE_IN / SALE_RETURN_IN / RECALL_RETURN_IN；
 * - 出库 = SALE_OUT / RECALL_DISPOSE；
 * - 调整 = 其余业务（召回冻结、放行、隔离、过期、库存调整）；
 * - 期末 = 区间结束之前的所有流水净额。
 *
 * 三类归集互斥且穷尽，所以恒等式必然成立：期初 + 入 − 出 + 调 = 期末；
 * 期末合计 = 库存账面合计。一旦不等，说明有流水漏归类——这就是本页的对账价值。
 */
const loading = ref(false)
const rows = ref([])
const totals = ref(null)
const drugs = ref([])
const dateRange = ref(defaultRange())
const drugId = ref(null)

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
    { label: '入库合计', value: fmtQty(t.in_qty), hint: '采购入库 + 退货/召回退回', color: '#16a34a' },
    { label: '出库合计', value: fmtQty(t.out_qty), hint: '销售出库 + 召回处置', color: '#d97706' },
    { label: '调整合计', value: fmtQty(t.adjust_qty), hint: '冻结 / 放行 / 隔离 / 过期等其它流水', color: '#7c3aed' },
    { label: '期末合计', value: fmtQty(t.closing_qty), hint: '应等于库存账面合计', color: '#1f6feb' },
  ]
})

const SUM_PROPS = ['opening_qty', 'in_qty', 'out_qty', 'adjust_qty', 'closing_qty']

/** 表尾合计：直接用后端给的 totals，前端不再二次求和，避免两套算法 */
function summaryMethod({ columns }) {
  const t = totals.value
  return columns.map((col, index) => {
    if (index === 0) return '合计'
    if (!t || !SUM_PROPS.includes(col.property)) return ''
    return fmtQty(t[col.property])
  })
}

async function load() {
  if (!dateRange.value || dateRange.value.length !== 2) {
    ElMessage.warning('请选择日期区间')
    return
  }
  loading.value = true
  try {
    const data = await stockFlow({
      date_from: dateRange.value[0],
      date_to: dateRange.value[1],
      // drug_id 为空表示全部药品，不能传空串，否则会被后端当成非法整数
      drug_id: drugId.value || undefined,
    })
    rows.value = data.items
    totals.value = data.totals
  } finally {
    loading.value = false
  }
}

async function loadDrugs() {
  const options = await loadOptions()
  drugs.value = options.drugs
}

onMounted(() => {
  load()
  // 下拉只是辅助条件，拉取失败不阻塞查表；错误提示由 http 拦截器统一弹出
  loadDrugs().catch(() => {})
})
</script>

<template>
  <div class="page">
    <h2 class="page__title">收发存报表</h2>
    <p class="page__desc">
      期初 + 入 − 出 + 调 = 期末。数字全部由库存流水现算，按药品合并；期末合计必须等于库存账面合计，
      不等就说明某类流水没有被归类，需要先修流水再看报表。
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
        <el-select v-model="drugId" placeholder="全部药品" clearable filterable style="width: 220px">
          <el-option
            v-for="item in drugs"
            :key="item.id"
            :label="`${item.code} ${item.generic_name}`"
            :value="item.id"
          />
        </el-select>
        <el-button type="primary" @click="load">
          <el-icon><Search /></el-icon>查询
        </el-button>
      </div>

      <el-row :gutter="12" class="cards">
        <el-col v-for="card in cards" :key="card.label" :xs="24" :sm="12" :md="6">
          <div class="stat">
            <div class="stat__label">{{ card.label }}</div>
            <div class="stat__value num" :style="{ color: card.color }">{{ card.value }}</div>
            <div class="stat__hint">{{ card.hint }}</div>
          </div>
        </el-col>
      </el-row>

      <el-table
        v-loading="loading"
        :data="rows"
        border
        stripe
        show-summary
        :summary-method="summaryMethod"
        empty-text="所选区间没有发生库存流水"
      >
        <el-table-column prop="drug_code" label="药品编码" width="120" />
        <el-table-column prop="generic_name" label="通用名" min-width="160" />
        <el-table-column prop="base_unit" label="单位" width="80" align="center" />
        <el-table-column prop="opening_qty" label="期初" width="110" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.opening_qty) }}</template>
        </el-table-column>
        <el-table-column prop="in_qty" label="入库" width="110" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.in_qty) }}</template>
        </el-table-column>
        <el-table-column prop="out_qty" label="出库" width="110" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.out_qty) }}</template>
        </el-table-column>
        <el-table-column prop="adjust_qty" label="调整" width="110" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.adjust_qty) }}</template>
        </el-table-column>
        <el-table-column prop="closing_qty" label="期末" width="110" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.closing_qty) }}</template>
        </el-table-column>
      </el-table>

      <p class="muted note">
        恒等式：期初 + 入 − 出 + 调 = 期末；期末合计 = 库存账面合计（v_batch_stock 汇总）。
        表尾合计为逐列求和，可直接拿去与库存台账对账。
      </p>
    </div>
  </div>
</template>

<style scoped>
.cards {
  margin-bottom: 14px;
}
.stat {
  padding: 12px 14px;
  border: 1px solid #f0f2f5;
  border-radius: 8px;
  margin-bottom: 8px;
}
.stat__label {
  color: var(--med-muted);
  font-size: 13px;
}
.stat__value {
  font-size: 24px;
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
