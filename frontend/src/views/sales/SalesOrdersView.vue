<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  candidates,
  cancelOrder,
  createOrder,
  deliver,
  getOrder,
  listOrders,
  submitOrder,
} from '../../api/sales'
import { loadOptions } from '../../api/masterdata'
import { fmtDate, fmtDateTime, fmtMoney, fmtQty } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 销售订单：下单 → 提交（占量）→ 出库（扣库存）。
 *
 * 三件事必须讲清，否则最容易在页面里做错：
 * 1. **批次在下单当刻就定死**（销售明细 batch_id 非空）：卖出去的货要能追到批号，
 *    所以"选批次"发生在订单还不存在的时候，候选接口只能按药品查。
 * 2. **提交只是占量，不等于扣库存**：提交时按 FEFO 校验每个批次的可分配量并占用，
 *    真正的扣减发生在出库确认那一刻。所以 NEW（字典叫"草稿"）能改能删，
 *    ALLOCATED 之后改数量必须重新走占量校验。
 * 3. **出库只能少发，不能换批次**：批次由销售明细带出，仓管只填库位与本次数量；
 *    换批次等于把追溯链换成另一批货，账实就再也对不上了。
 */
const loading = ref(false)
const rows = ref([])
const total = ref(0)
const query = reactive({ page: 1, page_size: 20, keyword: '', status: null })

// 下拉字典：客户、药品、库位。一次取回，页面内不再零散请求
const options = reactive({ customers: [], drugs: [], locations: [] })
const customerName = (id) => options.customers.find((c) => c.id === id)?.name || `#${id}`

async function loadOptionsData() {
  const data = await loadOptions()
  options.customers = data.customers
  options.drugs = data.drugs
  options.locations = data.locations
}

async function load() {
  loading.value = true
  try {
    const data = await listOrders({ ...query, status: query.status ?? undefined })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function resetQuery() {
  query.keyword = ''
  query.status = null
  query.page = 1
  load()
}

// ---------------------------------------------------------------------------
// 新建订单
// ---------------------------------------------------------------------------
const createVisible = ref(false)
const creating = ref(false)
const createForm = reactive({ customer_id: null, remark: '', items: [] })

function blankItem() {
  // candidates 是这个明细行自己的候选批次（不同药品互不影响）
  return { drug_id: null, batch_id: null, qty: 1, unit_price: 0, candidates: [], loading: false }
}

function openCreate() {
  createForm.customer_id = null
  createForm.remark = ''
  createForm.items = [blankItem()]
  createVisible.value = true
}

function addItem() {
  createForm.items.push(blankItem())
}

function removeItem(index) {
  if (createForm.items.length === 1) {
    ElMessage.warning('至少保留一行明细')
    return
  }
  createForm.items.splice(index, 1)
}

async function onDrugChange(item) {
  // 换药品＝换批次集合，之前选中的批次必须清掉，否则会带着别的药品的批次提交
  item.batch_id = null
  item.candidates = []
  if (!item.drug_id) return
  item.loading = true
  try {
    const data = await candidates(item.drug_id)
    item.candidates = data.items
  } finally {
    item.loading = false
  }
}

async function submitCreate() {
  if (!createForm.customer_id) {
    ElMessage.warning('请选择客户')
    return
  }
  if (!createForm.items.length) {
    ElMessage.warning('至少一行明细')
    return
  }
  for (const [index, item] of createForm.items.entries()) {
    if (!item.drug_id) {
      ElMessage.warning(`第 ${index + 1} 行请选择药品`)
      return
    }
    if (!item.batch_id) {
      ElMessage.warning(`第 ${index + 1} 行请选择批次（销售必须落到具体批次）`)
      return
    }
    if (!(Number(item.qty) > 0)) {
      ElMessage.warning(`第 ${index + 1} 行数量必须大于 0`)
      return
    }
    if (!(Number(item.unit_price) >= 0)) {
      ElMessage.warning(`第 ${index + 1} 行单价不能为负`)
      return
    }
  }
  creating.value = true
  try {
    await createOrder({
      customer_id: createForm.customer_id,
      remark: createForm.remark.trim() || null,
      // 金额由服务端按 qty × unit_price 计算，这里只报数量与单价
      items: createForm.items.map((item) => ({
        drug_id: item.drug_id,
        batch_id: item.batch_id,
        qty: Number(item.qty),
        unit_price: Number(item.unit_price),
      })),
    })
    ElMessage.success('销售单已创建（草稿）')
    createVisible.value = false
    load()
  } finally {
    creating.value = false
  }
}

// ---------------------------------------------------------------------------
// 详情
// ---------------------------------------------------------------------------
const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref(null)

async function openDetail(row) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await getOrder(row.id)
  } finally {
    detailLoading.value = false
  }
}

async function refreshDetail() {
  if (!detail.value) return
  detail.value = await getOrder(detail.value.id)
}

// ---------------------------------------------------------------------------
// 提交 / 取消
// ---------------------------------------------------------------------------
const canSubmit = (row) => ['NEW', 'DRAFT'].includes(row.status)

async function handleSubmit(row) {
  await ElMessageBox.confirm(
    `提交「${row.order_no}」会按 FEFO 逐批次校验并占用库存（占量不等于扣库存），`
      + '任一批次不够就整单失败。确定提交吗？',
    '提交销售单',
    { type: 'warning' },
  )
  await submitOrder(row.id)
  ElMessage.success('已提交并占量')
  load()
  await refreshDetail()
}

async function handleCancel(row) {
  await ElMessageBox.confirm(
    `取消「${row.order_no}」会立即释放它占用的批次量；已发货的销售单不能取消（只能走退货）。确定取消吗？`,
    '取消销售单',
    { type: 'warning' },
  )
  await cancelOrder(row.id)
  ElMessage.success('销售单已取消')
  load()
  await refreshDetail()
}

// ---------------------------------------------------------------------------
// 出库（只能少发，不能换批次）
// ---------------------------------------------------------------------------
const deliverVisible = ref(false)
const deliverLoading = ref(false)
const delivering = ref(false)
const deliverForm = reactive({ so_id: null, order_no: '', items: [] })

async function openDeliver(row) {
  deliverVisible.value = true
  deliverLoading.value = true
  deliverForm.so_id = row.id
  deliverForm.order_no = row.order_no
  deliverForm.items = []
  try {
    const order = await getOrder(row.id)
    deliverForm.items = order.items
      .map((item) => ({
        so_item_id: item.id,
        drug_name: item.drug_name,
        drug_spec: item.drug_spec,
        batch_id: item.batch_id,
        // 可发量 = 订单数量 − 累计已发（退货不影响可发量：货已经出去了）
        remaining: Number(item.qty) - Number(item.shipped_qty),
        // 下单时若预指定了库位就带出来，仓管仍可改
        location_id: item.location_id || null,
        qty: Math.max(0, Number(item.qty) - Number(item.shipped_qty)),
      }))
      .filter((item) => item.remaining > 0)
  } finally {
    deliverLoading.value = false
  }
}

async function submitDeliver() {
  const picked = deliverForm.items.filter((item) => Number(item.qty) > 0)
  if (!picked.length) {
    ElMessage.warning('请至少填写一行本次出库数量')
    return
  }
  for (const item of picked) {
    if (!item.location_id) {
      ElMessage.warning(`「${item.drug_name}」请选择拣货库位`)
      return
    }
    if (Number(item.qty) > item.remaining) {
      ElMessage.warning(`「${item.drug_name}」本次数量不能超过可发量 ${fmtQty(item.remaining)}`)
      return
    }
  }
  delivering.value = true
  try {
    await deliver(deliverForm.so_id, {
      items: picked.map((item) => ({
        so_item_id: item.so_item_id,
        location_id: item.location_id,
        qty: Number(item.qty),
      })),
    })
    ElMessage.success('出库已确认：库存已扣、流水已写、应收已生成')
    deliverVisible.value = false
    load()
    await refreshDetail()
  } finally {
    delivering.value = false
  }
}

const deliverTotal = computed(() =>
  deliverForm.items.reduce((sum, item) => sum + (Number(item.qty) || 0), 0),
)

onMounted(async () => {
  await loadOptionsData()
  load()
})
</script>

<template>
  <div class="page">
    <h2 class="page__title">销售订单</h2>
    <p class="page__desc">
      下单即定批次：明细必须落到具体批号；提交只占量（可撤可改），出库才扣库存并生成应收。
    </p>

    <div class="card">
      <div class="toolbar">
        <el-input
          v-model="query.keyword"
          placeholder="单号 / 客户"
          clearable
          style="width: 220px"
          @keyup.enter="query.page = 1; load()"
          @clear="resetQuery"
        />
        <el-select v-model="query.status" placeholder="状态" clearable style="width: 140px" @change="query.page = 1; load()">
          <el-option label="草稿" value="NEW" />
          <el-option label="已分配" value="ALLOCATED" />
          <el-option label="部分发货" value="PARTIAL" />
          <el-option label="已发货" value="SHIPPED" />
          <el-option label="已关闭" value="CLOSED" />
          <el-option label="已取消" value="CANCELLED" />
        </el-select>
        <el-button type="primary" @click="query.page = 1; load()">
          <el-icon><Search /></el-icon>查询
        </el-button>
        <el-button @click="resetQuery">重置</el-button>
        <div class="toolbar__grow" />
        <el-button type="primary" @click="openCreate">
          <el-icon><Plus /></el-icon>新建销售单
        </el-button>
      </div>

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column prop="order_no" label="单号" width="170" fixed />
        <el-table-column label="客户" min-width="150">
          <template #default="{ row }">{{ customerName(row.customer_id) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="110" align="center">
          <template #default="{ row }">
            <StatusTag type="sales" :value="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="金额" width="130" align="right">
          <template #default="{ row }"><span class="num">{{ fmtMoney(row.total_amount) }}</span></template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <el-button v-if="canSubmit(row)" text type="primary" size="small" @click="handleSubmit(row)">提交</el-button>
            <el-button
              v-if="['NEW', 'ALLOCATED'].includes(row.status)"
              text
              type="danger"
              size="small"
              @click="handleCancel(row)"
            >
              取消
            </el-button>
            <el-button
              v-if="row.status === 'ALLOCATED'"
              text
              type="warning"
              size="small"
              @click="openDeliver(row)"
            >
              出库
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.page_size"
          :total="total"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @current-change="load"
          @size-change="query.page = 1; load()"
        />
      </div>
    </div>

    <!-- 新建销售单 -->
    <el-dialog v-model="createVisible" title="新建销售单" width="920px" destroy-on-close>
      <el-form label-width="72px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="客户" required>
              <el-select v-model="createForm.customer_id" filterable placeholder="选择客户" style="width: 100%">
                <el-option
                  v-for="c in options.customers"
                  :key="c.id"
                  :label="`${c.code} ${c.name}`"
                  :value="c.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="备注">
              <el-input v-model="createForm.remark" maxlength="255" placeholder="选填" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>

      <el-alert type="info" :closable="false" show-icon style="margin-bottom: 10px">
        <template #title>
          先选药品，再从 FEFO 候选批次里挑一个：候选的"可卖量"已扣掉其它未发完订单的占用量。
          批次一旦选中就写进明细，出库时只能少发、不能换批次。
        </template>
      </el-alert>

      <div v-for="(item, index) in createForm.items" :key="index" class="so-item">
        <div class="so-item__head">
          <span>明细 {{ index + 1 }}</span>
          <el-button text type="danger" size="small" @click="removeItem(index)">移除</el-button>
        </div>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-select
              v-model="item.drug_id"
              filterable
              placeholder="选择药品"
              style="width: 100%"
              @change="onDrugChange(item)"
            >
              <el-option
                v-for="d in options.drugs"
                :key="d.id"
                :label="`${d.code} ${d.generic_name}`"
                :value="d.id"
              />
            </el-select>
          </el-col>
          <el-col :span="5">
            <el-input-number
              v-model="item.qty"
              :min="0.001"
              :precision="3"
              :step="1"
              controls-position="right"
              style="width: 100%"
            />
          </el-col>
          <el-col :span="5">
            <el-input-number
              v-model="item.unit_price"
              :min="0"
              :precision="4"
              :step="1"
              controls-position="right"
              style="width: 100%"
            />
          </el-col>
          <el-col :span="6" class="so-item__hint">
            数量 / 单价（基本单位）<br />
            已选批次：{{ item.batch_id ? `#${item.batch_id}` : '未选择' }}
          </el-col>
        </el-row>

        <el-table
          v-if="item.candidates.length || item.loading"
          v-loading="item.loading"
          :data="item.candidates"
          border
          size="small"
          style="margin-top: 8px"
        >
          <el-table-column width="52" align="center">
            <template #default="{ row: cand }">
              <el-radio v-model="item.batch_id" :value="cand.batch_id"><span /></el-radio>
            </template>
          </el-table-column>
          <el-table-column prop="batch_no" label="批号" min-width="130" />
          <el-table-column label="有效期" width="110">
            <template #default="{ row: cand }">{{ fmtDate(cand.expiry_date) }}</template>
          </el-table-column>
          <el-table-column label="剩余天数" width="100" align="center">
            <template #default="{ row: cand }">
              <span :style="cand.is_expiring ? 'color: #d14343' : ''">{{ cand.days_to_expiry }}</span>
              <el-tag v-if="cand.is_expiring" type="danger" size="small" style="margin-left: 4px">临期</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="可卖量" width="110" align="right">
            <template #default="{ row: cand }"><span class="num">{{ fmtQty(cand.qty_sellable) }}</span></template>
          </el-table-column>
          <el-table-column label="可售量" width="110" align="right">
            <template #default="{ row: cand }"><span class="num">{{ fmtQty(cand.qty_available) }}</span></template>
          </el-table-column>
        </el-table>
        <div v-else-if="item.drug_id" class="muted" style="font-size: 12px; margin-top: 6px">
          该药品暂无候选批次：没有可售库存，或已被其它未发完的订单占满。
        </div>
      </div>

      <el-button text type="primary" size="small" @click="addItem">
        <el-icon><Plus /></el-icon>添加明细
      </el-button>

      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">保存草稿</el-button>
      </template>
    </el-dialog>

    <!-- 详情 -->
    <el-drawer v-model="detailVisible" title="销售单详情" size="820px" destroy-on-close>
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="单号">{{ detail.order_no }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <StatusTag type="sales" :value="detail.status" />
            </el-descriptions-item>
            <el-descriptions-item label="客户">{{ customerName(detail.customer_id) }}</el-descriptions-item>
            <el-descriptions-item label="总金额">{{ fmtMoney(detail.total_amount) }}</el-descriptions-item>
            <el-descriptions-item label="创建时间">{{ fmtDateTime(detail.created_at) }}</el-descriptions-item>
            <el-descriptions-item label="更新时间">{{ fmtDateTime(detail.updated_at) }}</el-descriptions-item>
            <el-descriptions-item label="备注" :span="2">{{ detail.remark || '-' }}</el-descriptions-item>
          </el-descriptions>

          <el-table :data="detail.items" border size="small" style="margin-top: 12px">
            <el-table-column label="药品" min-width="170">
              <template #default="{ row }">
                {{ row.drug_name }}<span class="muted"> / {{ row.drug_spec }}</span>
              </template>
            </el-table-column>
            <el-table-column label="批次" width="80" align="center">
              <template #default="{ row }">#{{ row.batch_id }}</template>
            </el-table-column>
            <el-table-column label="数量" width="100" align="right">
              <template #default="{ row }"><span class="num">{{ fmtQty(row.qty) }}</span></template>
            </el-table-column>
            <el-table-column label="单价" width="100" align="right">
              <template #default="{ row }"><span class="num">{{ fmtMoney(row.unit_price) }}</span></template>
            </el-table-column>
            <el-table-column label="金额" width="110" align="right">
              <template #default="{ row }"><span class="num">{{ fmtMoney(row.amount) }}</span></template>
            </el-table-column>
            <el-table-column label="已发货" width="100" align="right">
              <template #default="{ row }"><span class="num">{{ fmtQty(row.shipped_qty) }}</span></template>
            </el-table-column>
            <el-table-column label="已退货" width="100" align="right">
              <template #default="{ row }"><span class="num">{{ fmtQty(row.returned_qty) }}</span></template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>

    <!-- 出库 -->
    <el-dialog v-model="deliverVisible" :title="`出库 · ${deliverForm.order_no}`" width="860px" destroy-on-close>
      <el-alert type="warning" :closable="false" show-icon style="margin-bottom: 12px">
        <template #title>
          只能少发，不能换批次：批次由销售明细决定，本次只填拣货库位与数量；
          确认后立即扣库存、写流水并生成应收。
        </template>
      </el-alert>

      <el-table v-loading="deliverLoading" :data="deliverForm.items" border size="small">
        <el-table-column label="药品" min-width="170">
          <template #default="{ row }">
            {{ row.drug_name }}<span class="muted"> / {{ row.drug_spec }}</span>
          </template>
        </el-table-column>
        <el-table-column label="批次" width="80" align="center">
          <template #default="{ row }">#{{ row.batch_id }}</template>
        </el-table-column>
        <el-table-column label="可发量" width="110" align="right">
          <template #default="{ row }"><span class="num">{{ fmtQty(row.remaining) }}</span></template>
        </el-table-column>
        <el-table-column label="拣货库位" width="220">
          <template #default="{ row }">
            <el-select v-model="row.location_id" filterable placeholder="选择库位" size="small" style="width: 100%">
              <el-option
                v-for="l in options.locations"
                :key="l.id"
                :label="`${l.code} ${l.name}`"
                :value="l.id"
              />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="本次数量" width="150">
          <template #default="{ row }">
            <el-input-number
              v-model="row.qty"
              :min="0"
              :max="row.remaining"
              :precision="3"
              :step="1"
              size="small"
              controls-position="right"
              style="width: 100%"
            />
          </template>
        </el-table-column>
      </el-table>

      <div class="muted" style="font-size: 12px; margin-top: 8px">
        本次合计出库 {{ fmtQty(deliverTotal) }}；数量为 0 的行不会提交。
      </div>

      <template #footer>
        <el-button @click="deliverVisible = false">取消</el-button>
        <el-button type="primary" :loading="delivering" @click="submitDeliver">确认出库</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.so-item {
  border: 1px dashed #e5e7eb;
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 10px;
}
.so-item__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 8px;
}
.so-item__hint {
  font-size: 12px;
  color: var(--med-muted);
  line-height: 1.6;
}
</style>
