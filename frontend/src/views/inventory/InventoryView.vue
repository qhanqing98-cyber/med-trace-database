<script setup>
import { onMounted, reactive, ref } from 'vue'
import { listLedger, listStock } from '../../api/inventory'
import { loadOptions } from '../../api/masterdata'
import { fmtDate, fmtDateTime, fmtQty, optionsOf } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 库存台账 + 库存流水：一个页面的两个视角。
 *
 * - 批次库存：一行 = 一个批次 × 一个库位，回答"现在有什么、在哪、能不能卖"；
 *   剩余天数由服务端算（前端改系统时间就能把临期变不临期，合规判断不能交给浏览器）。
 * - 库存流水：只追加的凭证，回答"这些货是怎么来的、怎么走的"；
 *   对账时按时间顺序累加变动量，应能与余额行相互印证。
 *
 * 页面没有任何写操作：库存只能由入库/出库/退货/召回这些业务动作在自己的事务里改，
 * 开一个"改数量"的口子等于允许账与流水脱节。
 */
const bizTypeOptions = optionsOf('bizType')
// 当前页签：两个页签各自维护查询条件与分页，互不影响
const activeTab = ref('stock')

// 批次状态不是"启用/停用"，直接用 el-tag 映射，避免套用不适用的字典
const BATCH_STATUS = {
  NORMAL: { label: '正常', tag: 'success' },
  EXPIRED: { label: '过期', tag: 'danger' },
  RECALLED: { label: '召回', tag: 'danger' },
  QUARANTINED: { label: '隔离', tag: 'warning' },
}

function batchStatusInfo(value) {
  return BATCH_STATUS[value] || { label: value || '-', tag: 'info' }
}

/** 流水方向：1 增加 / -1 减少 / 0 冻结（账面不变，可售转冻结） */
function directionText(value) {
  if (Number(value) === 1) return '增加'
  if (Number(value) === -1) return '减少'
  return '冻结'
}

const options = reactive({ drugs: [], warehouses: [], locations: [] })

function locationLabel(id) {
  const hit = options.locations.find((l) => l.id === id)
  return hit ? `${hit.code} ${hit.name}` : `#${id}`
}

function drugLabel(drug) {
  return `${drug.code} ${drug.generic_name}`
}

async function loadOptionsDict() {
  const data = await loadOptions()
  options.drugs = data.drugs
  options.warehouses = data.warehouses
  options.locations = data.locations
}

// ---------------------------------------------------------------------------
// 页签一：批次库存
// ---------------------------------------------------------------------------
const stockLoading = ref(false)
const stockRows = ref([])
const stockTotal = ref(0)
const stockQuery = reactive({
  page: 1,
  page_size: 20,
  drug_id: null,
  warehouse_id: null,
  batch_id: null,
  exclude_empty: true,
})

async function loadStock() {
  stockLoading.value = true
  try {
    const data = await listStock({
      page: stockQuery.page,
      page_size: stockQuery.page_size,
      drug_id: stockQuery.drug_id ?? undefined,
      warehouse_id: stockQuery.warehouse_id ?? undefined,
      batch_id: stockQuery.batch_id ?? undefined,
      exclude_empty: stockQuery.exclude_empty,
    })
    stockRows.value = data.items
    stockTotal.value = data.total
  } finally {
    stockLoading.value = false
  }
}

function resetStockQuery() {
  Object.assign(stockQuery, { drug_id: null, warehouse_id: null, batch_id: null, exclude_empty: true, page: 1 })
  loadStock()
}

/** 剩余天数：负数已过期（当天 = 0 仍按业务口径可售），≤90 天为临期预警 */
function daysClass(value) {
  if (value === null || value === undefined) return ''
  if (Number(value) < 0) return 'days days--danger'
  if (Number(value) <= 90) return 'days days--warn'
  return 'days'
}

function daysText(value) {
  if (value === null || value === undefined) return '-'
  return `${value} 天`
}

// ---------------------------------------------------------------------------
// 页签二：库存流水
// ---------------------------------------------------------------------------
const ledgerLoading = ref(false)
const ledgerRows = ref([])
const ledgerTotal = ref(0)
const ledgerQuery = reactive({ page: 1, page_size: 20, batch_id: null, biz_type: null, biz_no: '' })

async function loadLedger() {
  ledgerLoading.value = true
  try {
    const data = await listLedger({
      page: ledgerQuery.page,
      page_size: ledgerQuery.page_size,
      batch_id: ledgerQuery.batch_id ?? undefined,
      biz_type: ledgerQuery.biz_type ?? undefined,
      biz_no: ledgerQuery.biz_no || undefined,
    })
    ledgerRows.value = data.items
    ledgerTotal.value = data.total
  } finally {
    ledgerLoading.value = false
  }
}

function resetLedgerQuery() {
  Object.assign(ledgerQuery, { batch_id: null, biz_type: null, biz_no: '', page: 1 })
  loadLedger()
}

onMounted(() => {
  loadOptionsDict()
  loadStock()
  loadLedger()
})
</script>

<template>
  <div class="page">
    <h2 class="page__title">库存台账</h2>
    <p class="page__desc">
      批次库存回答"现在有什么、在哪、能不能卖"；库存流水回答"这些货怎么来的、怎么走的"。
      两者是同一笔业务的两种视角：余额行的每次变动都必须有一条流水对应，对账才能对平。
    </p>

    <div class="card">
      <el-tabs v-model="activeTab" type="border-card">
        <el-tab-pane label="批次库存" name="stock">
          <div class="toolbar">
            <el-select
              v-model="stockQuery.drug_id"
              filterable
              clearable
              placeholder="药品"
              style="width: 220px"
              @change="stockQuery.page = 1; loadStock()"
            >
              <el-option v-for="d in options.drugs" :key="d.id" :label="drugLabel(d)" :value="d.id" />
            </el-select>
            <el-select
              v-model="stockQuery.warehouse_id"
              clearable
              placeholder="仓库"
              style="width: 160px"
              @change="stockQuery.page = 1; loadStock()"
            >
              <el-option v-for="w in options.warehouses" :key="w.id" :label="w.name" :value="w.id" />
            </el-select>
            <el-input-number
              v-model="stockQuery.batch_id"
              :min="1"
              :controls="false"
              placeholder="批次 id"
              style="width: 120px"
            />
            <el-switch v-model="stockQuery.exclude_empty" active-text="隐藏零库存" @change="stockQuery.page = 1; loadStock()" />
            <el-button type="primary" @click="stockQuery.page = 1; loadStock()">
              <el-icon><Search /></el-icon>查询
            </el-button>
            <el-button @click="resetStockQuery">重置</el-button>
          </div>

          <el-table v-loading="stockLoading" :data="stockRows" border stripe size="default">
            <el-table-column prop="drug_code" label="药品编码" width="110" fixed />
            <el-table-column prop="drug_name" label="药品名称" min-width="150" />
            <el-table-column prop="spec" label="规格" min-width="130" />
            <el-table-column prop="batch_no" label="批号" width="140" />
            <el-table-column label="有效期" width="120">
              <template #default="{ row }">{{ fmtDate(row.expiry_date) }}</template>
            </el-table-column>
            <el-table-column label="批状态" width="100" align="center">
              <template #default="{ row }">
                <el-tag :type="batchStatusInfo(row.batch_status).tag" size="small" disable-transitions>
                  {{ batchStatusInfo(row.batch_status).label }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="库位" width="150">
              <template #default="{ row }">{{ row.warehouse_name }} / {{ row.location_code }}</template>
            </el-table-column>
            <el-table-column label="账面" width="110" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtQty(row.qty_on_hand) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="可售" width="110" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtQty(row.qty_available) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="冻结" width="110" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtQty(row.qty_frozen) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="剩余天数" width="110" align="right">
              <template #default="{ row }">
                <span :class="daysClass(row.days_to_expiry)">{{ daysText(row.days_to_expiry) }}</span>
              </template>
            </el-table-column>
          </el-table>

          <div class="pager">
            <el-pagination
              v-model:current-page="stockQuery.page"
              v-model:page-size="stockQuery.page_size"
              :total="stockTotal"
              :page-sizes="[10, 20, 50, 100]"
              layout="total, sizes, prev, pager, next"
              @current-change="loadStock"
              @size-change="stockQuery.page = 1; loadStock()"
            />
          </div>
          <div class="muted" style="font-size: 12px">
            账面 = 可售 + 冻结；剩余天数 ≤90 天橙色预警，负数（已过期）标红。批次状态为隔离/召回/过期时，
            可售量也不允许再出库。
          </div>
        </el-tab-pane>

        <el-tab-pane label="库存流水" name="ledger">
          <div class="toolbar">
            <el-input-number
              v-model="ledgerQuery.batch_id"
              :min="1"
              :controls="false"
              placeholder="批次 id"
              style="width: 120px"
            />
            <el-select
              v-model="ledgerQuery.biz_type"
              clearable
              placeholder="业务类型"
              style="width: 170px"
              @change="ledgerQuery.page = 1; loadLedger()"
            >
              <el-option v-for="opt in bizTypeOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
            </el-select>
            <el-input
              v-model="ledgerQuery.biz_no"
              placeholder="来源单据号"
              clearable
              style="width: 200px"
              @keyup.enter="ledgerQuery.page = 1; loadLedger()"
              @clear="resetLedgerQuery"
            />
            <el-button type="primary" @click="ledgerQuery.page = 1; loadLedger()">
              <el-icon><Search /></el-icon>查询
            </el-button>
            <el-button @click="resetLedgerQuery">重置</el-button>
          </div>

          <el-table v-loading="ledgerLoading" :data="ledgerRows" border stripe size="default">
            <el-table-column label="时间" width="170" fixed>
              <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="业务类型" width="130" align="center">
              <template #default="{ row }">
                <StatusTag type="bizType" :value="row.biz_type" />
              </template>
            </el-table-column>
            <el-table-column prop="biz_no" label="单据号" width="180" />
            <el-table-column label="方向" width="90" align="center">
              <template #default="{ row }">{{ directionText(row.direction) }}</template>
            </el-table-column>
            <el-table-column label="变动量" width="110" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtQty(row.change_qty) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="变动后余额" width="130" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtQty(row.balance_after) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="库位" min-width="150">
              <template #default="{ row }">{{ locationLabel(row.location_id) }}</template>
            </el-table-column>
          </el-table>

          <div class="pager">
            <el-pagination
              v-model:current-page="ledgerQuery.page"
              v-model:page-size="ledgerQuery.page_size"
              :total="ledgerTotal"
              :page-sizes="[10, 20, 50, 100]"
              layout="total, sizes, prev, pager, next"
              @current-change="loadLedger"
              @size-change="ledgerQuery.page = 1; loadLedger()"
            />
          </div>
          <div class="muted" style="font-size: 12px">
            流水只追加、不可修改：变动后余额是当时账面量，按时间顺序累加即可与批次库存核对。
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<style scoped>
/* 临期橙、过期红：颜色语义与页面其它预警保持一致 */
.days--warn {
  color: #e6a23c;
}
.days--danger {
  color: #f56c6c;
  font-weight: 600;
}
</style>
