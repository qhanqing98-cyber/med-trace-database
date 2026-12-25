<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { confirmInbound, createInbound, getInbound, listInbounds } from '../../api/inbound'
import { getOrder, listArrivals } from '../../api/purchase'
import { loadOptions } from '../../api/masterdata'
import { fmtDateTime, fmtMoney, fmtQty, optionsOf } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 验收入库：到货单（PENDING）→ 入库草稿（DRAFT）→ 确认（CONFIRMED）。
 *
 * 页面必须把两件事说清楚，否则用户会以为"保存了库存就变了"：
 * 1. 建单只是草稿：只校验"这单说不说得通"，不动任何库存，允许改批次/库位；
 * 2. 确认入库才是记账：加库存余额、写库存流水、推进采购单累计到货量，全在一个事务里。
 *
 * 数量口径：入库明细的 qty 是基本单位（下单时已按包装折算过），
 * 所以这里直接回显采购明细的"采购量 − 已到货量"，不再乘换算系数。
 */
const statusOptions = optionsOf('inbound')

const loading = ref(false)
const rows = ref([])
const total = ref(0)
const query = reactive({ page: 1, page_size: 20, keyword: '', status: null })

// 仓库/库位字典：库位下拉必须按单头仓库过滤，否则后端会以"库位不属于仓库"拒绝
const options = reactive({ warehouses: [], locations: [] })
// 到货单 id → { arrival_no, po_id }：列表只给 arrival_id，靠这张映射回显单号
const arrivalMap = ref({})
// 待验收的到货单（下拉用）
const pendingArrivals = ref([])

function warehouseName(id) {
  const hit = options.warehouses.find((w) => w.id === id)
  return hit ? hit.name : `#${id}`
}

function locationLabel(id) {
  const hit = options.locations.find((l) => l.id === id)
  return hit ? `${hit.code} ${hit.name}` : `#${id}`
}

function arrivalNo(id) {
  return arrivalMap.value[id]?.arrival_no || `#${id}`
}

async function loadOptionsDict() {
  const data = await loadOptions()
  options.warehouses = data.warehouses.filter((w) => w.status === 1)
  options.locations = data.locations
}

/** 待验收到货单：只关心 PENDING，取前 50 条足够课程设计的数据量 */
async function loadPendingArrivals() {
  const data = await listArrivals({ page: 1, page_size: 50, status: 'PENDING' })
  pendingArrivals.value = data.items
}

/** 到货单号映射：取最近 200 条用于列表回显，避免界面出现裸 id */
async function loadArrivalNames() {
  const data = await listArrivals({ page: 1, page_size: 200 })
  arrivalMap.value = Object.fromEntries(data.items.map((a) => [a.id, { arrival_no: a.arrival_no, po_id: a.po_id }]))
}

async function load() {
  loading.value = true
  try {
    const data = await listInbounds({
      page: query.page,
      page_size: query.page_size,
      keyword: query.keyword || undefined,
      status: query.status ?? undefined,
    })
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
// 新建入库单
// ---------------------------------------------------------------------------
const dialogVisible = ref(false)
const submitting = ref(false)
const loadingItems = ref(false)
const formRef = ref()
const form = reactive({ arrival_id: null, warehouse_id: null, remark: '', items: [] })
// 当前到货单对应的采购单（用来回显采购单号）
const sourceOrder = ref(null)

const rules = {
  arrival_id: [{ required: true, message: '请选择到货单', trigger: 'change' }],
  warehouse_id: [{ required: true, message: '请选择入库仓库', trigger: 'change' }],
}

/** 库位下拉：只列单头仓库的库位，从源头避免"库位不属于仓库" */
const locationOptions = computed(() =>
  options.locations.filter((l) => l.warehouse_id === form.warehouse_id),
)

const isPositiveStr = (v) => String(v).trim() !== '' && !Number.isNaN(Number(v)) && Number(v) > 0

function openCreate() {
  Object.assign(form, { arrival_id: null, warehouse_id: null, remark: '', items: [] })
  sourceOrder.value = null
  dialogVisible.value = true
}

/** 换仓库时库位字典整体换了一批，旧选择必须清掉，否则会提交"库位不属于仓库" */
function onWarehouseChange() {
  form.items.forEach((line) => (line.location_id = null))
}

/** 选到货单 → 拉它的采购单明细回显：每行预设为"剩余未到货量" */
async function onArrivalChange(arrivalId) {
  form.items = []
  sourceOrder.value = null
  if (!arrivalId) return
  const arrival = pendingArrivals.value.find((a) => a.id === arrivalId)
  if (!arrival) return
  loadingItems.value = true
  try {
    const order = await getOrder(arrival.po_id)
    sourceOrder.value = order
    form.items = order.items
      .map((item) => {
        const remaining = Math.round((Number(item.qty) - Number(item.arrived_qty)) * 1000) / 1000
        return {
          po_item_id: item.id,
          drug_name: item.drug_name,
          drug_spec: item.drug_spec,
          base_unit: item.base_unit,
          remaining,
          location_id: null,
          qty: remaining > 0 ? String(remaining) : '',
          qc_result: 'PASS',
          // 默认新批次：首次到货占绝大多数，复检才需要挂到已有批次
          batch_mode: 'new',
          batch_id: null,
          batch_no: '',
          production_date: '',
          expiry_date: '',
        }
      })
      // 已到齐的明细没有可入库量，直接不展示，免得用户对着 0 发呆
      .filter((line) => line.remaining > 0)
  } finally {
    loadingItems.value = false
  }
}

/** 明细逐行校验：批次二选一，新批次三个字段必填且有效期晚于生产日期 */
function itemError() {
  if (!form.items.length) return '该到货单没有可入库的采购明细（可能已全部到货）'
  for (const [i, line] of form.items.entries()) {
    const no = i + 1
    if (!line.location_id) return `第 ${no} 行（${line.drug_name}）请选择库位`
    if (!isPositiveStr(line.qty)) return `第 ${no} 行（${line.drug_name}）数量必须是大于 0 的数字`
    if (Number(line.qty) > line.remaining) {
      return `第 ${no} 行（${line.drug_name}）数量超过未到货量 ${fmtQty(line.remaining)}`
    }
    if (line.batch_mode === 'new') {
      if (!line.batch_no.trim()) return `第 ${no} 行（${line.drug_name}）请填写生产批号`
      if (!line.production_date || !line.expiry_date) return `第 ${no} 行（${line.drug_name}）请填写生产日期与有效期`
      if (String(line.expiry_date) <= String(line.production_date)) {
        return `第 ${no} 行（${line.drug_name}）有效期必须晚于生产日期`
      }
    } else if (!line.batch_id) {
      return `第 ${no} 行（${line.drug_name}）请填写已有批次 id`
    }
  }
  return ''
}

async function submit() {
  await formRef.value.validate()
  const error = itemError()
  if (error) {
    ElMessage.warning(error)
    return
  }
  const items = form.items.map((line) => {
    const base = {
      po_item_id: line.po_item_id,
      location_id: line.location_id,
      // 数量按字符串提交：服务端用 Decimal 接收，避免 JS 浮点先丢精度
      qty: String(line.qty).trim(),
      qc_result: line.qc_result,
    }
    // 批次二选一：后端拒绝混用 batch_id 与批号/日期，这里只传其中一组
    return line.batch_mode === 'new'
      ? {
          ...base,
          batch_no: line.batch_no.trim(),
          production_date: line.production_date,
          expiry_date: line.expiry_date,
        }
      : { ...base, batch_id: line.batch_id }
  })
  submitting.value = true
  try {
    await createInbound({
      arrival_id: form.arrival_id,
      warehouse_id: form.warehouse_id,
      remark: form.remark || undefined,
      items,
    })
    ElMessage.success('入库单已创建（草稿），确认入库后才计入库存与流水')
    dialogVisible.value = false
    query.page = 1
    load()
    loadPendingArrivals()
  } finally {
    submitting.value = false
  }
}

// ---------------------------------------------------------------------------
// 详情 / 确认
// ---------------------------------------------------------------------------
const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref(null)
const itemNames = ref({})

function itemName(poItemId) {
  return itemNames.value[poItemId] || `采购明细 #${poItemId}`
}

async function openDetail(row) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  itemNames.value = {}
  try {
    detail.value = await getInbound(row.id)
    // 入库明细只存采购明细 id，药品名要去采购单里取（快照在下单时已定）
    const arrival = arrivalMap.value[detail.value.arrival_id]
    if (arrival) {
      const order = await getOrder(arrival.po_id)
      itemNames.value = Object.fromEntries(
        order.items.map((item) => [item.id, `${item.drug_name} ${item.drug_spec}`]),
      )
    }
  } finally {
    detailLoading.value = false
  }
}

async function doConfirm(row) {
  await ElMessageBox.confirm(
    `确认入库单「${row.inbound_no}」吗？确认后库存余额与库存流水才真正变动，且不能再修改明细。`,
    '确认入库',
    { type: 'warning', confirmButtonText: '确认入库' },
  )
  await confirmInbound(row.id)
  ElMessage.success('入库已确认，库存与流水已更新')
  load()
  loadPendingArrivals()
}

onMounted(() => {
  loadOptionsDict()
  loadPendingArrivals()
  loadArrivalNames()
  load()
})
</script>

<template>
  <div class="page">
    <h2 class="page__title">验收入库</h2>
    <p class="page__desc">
      链路是三级：采购单 → 到货登记 → 验收入库。入库单先存草稿（不动库存），确认入库时才在同一事务里写库存余额、
      库存流水并推进采购单累计到货量；每行必须落到"哪条采购明细 + 哪个批次 + 哪个库位 + 多少"。
    </p>

    <div class="card">
      <div class="toolbar">
        <el-input
          v-model="query.keyword"
          placeholder="单号 / 备注"
          clearable
          style="width: 200px"
          @keyup.enter="query.page = 1; load()"
          @clear="resetQuery"
        />
        <el-select
          v-model="query.status"
          placeholder="单据状态"
          clearable
          style="width: 140px"
          @change="query.page = 1; load()"
        >
          <el-option v-for="opt in statusOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
        <el-button type="primary" @click="query.page = 1; load()">
          <el-icon><Search /></el-icon>查询
        </el-button>
        <el-button @click="resetQuery">重置</el-button>
        <div class="toolbar__grow" />
        <el-button type="primary" @click="openCreate">
          <el-icon><Plus /></el-icon>新建入库单
        </el-button>
      </div>

      <el-table v-loading="loading" :data="rows" border stripe size="default">
        <el-table-column prop="inbound_no" label="单号" width="190" fixed />
        <el-table-column label="到货单" width="190">
          <template #default="{ row }">{{ arrivalNo(row.arrival_id) }}</template>
        </el-table-column>
        <el-table-column label="仓库" min-width="140">
          <template #default="{ row }">{{ warehouseName(row.warehouse_id) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100" align="center">
          <template #default="{ row }">
            <StatusTag type="inbound" :value="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="确认人" width="90" align="center">
          <template #default="{ row }">{{ row.confirmed_by ? `#${row.confirmed_by}` : '-' }}</template>
        </el-table-column>
        <el-table-column label="确认时间" width="170">
          <template #default="{ row }">{{ fmtDateTime(row.confirmed_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="170" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <el-button v-if="row.status === 'DRAFT'" text type="success" size="small" @click="doConfirm(row)">
              确认入库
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
      <div class="muted" style="font-size: 12px">
        只有"待验收"的到货单能建入库单；草稿单可以反复修改，点"确认入库"之后库存与流水才变动。
      </div>
    </div>

    <!-- 新建：选到货单 → 回显采购明细 → 逐行指定库位/数量/批次/质检 -->
    <el-dialog v-model="dialogVisible" title="新建验收入库单" width="1080px" destroy-on-close>
      <el-form ref="formRef" :model="form" :rules="rules" label-width="92px">
        <el-row :gutter="12">
          <el-col :span="10">
            <el-form-item label="到货单" prop="arrival_id">
              <el-select
                v-model="form.arrival_id"
                filterable
                placeholder="选择待验收的到货单"
                style="width: 100%"
                @change="onArrivalChange"
              >
                <el-option
                  v-for="a in pendingArrivals"
                  :key="a.id"
                  :label="`${a.arrival_no}（到货 ${fmtDateTime(a.arrived_at)}）`"
                  :value="a.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="入库仓库" prop="warehouse_id">
              <el-select
                v-model="form.warehouse_id"
                filterable
                placeholder="选择仓库"
                style="width: 100%"
                @change="onWarehouseChange"
              >
                <el-option v-for="w in options.warehouses" :key="w.id" :label="w.name" :value="w.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item label="备注">
              <el-input v-model="form.remark" placeholder="选填" maxlength="255" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="入库明细">
          <div style="width: 100%">
            <div v-if="sourceOrder" class="muted" style="font-size: 12px; margin-bottom: 6px">
              来源采购单：{{ sourceOrder.order_no }}（明细数量为基本单位，可入库量已扣除历史到货）
            </div>
            <el-table v-loading="loadingItems" :data="form.items" size="small" border>
              <el-table-column label="采购明细（药品）" min-width="200">
                <template #default="{ row }">
                  <div>{{ row.drug_name }}</div>
                  <div class="muted" style="font-size: 12px">{{ row.drug_spec }} · 采购明细 #{{ row.po_item_id }}</div>
                </template>
              </el-table-column>
              <el-table-column label="可入库" width="110" align="right">
                <template #default="{ row }">
                  <span class="num">{{ fmtQty(row.remaining) }} {{ row.base_unit }}</span>
                </template>
              </el-table-column>
              <el-table-column label="库位" width="150">
                <template #default="{ row }">
                  <el-select v-model="row.location_id" filterable placeholder="选择库位" size="small" style="width: 100%">
                    <el-option v-for="l in locationOptions" :key="l.id" :label="`${l.code} ${l.name}`" :value="l.id" />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column label="数量" width="110">
                <template #default="{ row }">
                  <el-input v-model="row.qty" size="small" placeholder="基本单位" />
                </template>
              </el-table-column>
              <el-table-column label="质检" width="100">
                <template #default="{ row }">
                  <el-select v-model="row.qc_result" size="small">
                    <el-option label="合格" value="PASS" />
                    <el-option label="不合格" value="FAIL" />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column label="批次来源" width="110" align="center">
                <template #default="{ row }">
                  <el-radio-group v-model="row.batch_mode" size="small">
                    <el-radio value="new" style="margin-right: 0">新批次</el-radio>
                    <el-radio value="exist" style="margin-right: 0">已有批次</el-radio>
                  </el-radio-group>
                </template>
              </el-table-column>
              <el-table-column label="批次信息" min-width="300">
                <template #default="{ row }">
                  <div v-if="row.batch_mode === 'new'" style="display: flex; gap: 6px; flex-wrap: wrap">
                    <el-input v-model="row.batch_no" size="small" placeholder="生产批号" style="width: 130px" />
                    <el-date-picker
                      v-model="row.production_date"
                      type="date"
                      size="small"
                      placeholder="生产日期"
                      value-format="YYYY-MM-DD"
                      style="width: 130px"
                    />
                    <el-date-picker
                      v-model="row.expiry_date"
                      type="date"
                      size="small"
                      placeholder="有效期至"
                      value-format="YYYY-MM-DD"
                      style="width: 130px"
                    />
                  </div>
                  <div v-else style="display: flex; gap: 6px; align-items: center">
                    <el-input-number
                      v-model="row.batch_id"
                      :min="1"
                      :controls="false"
                      size="small"
                      placeholder="已有批次 id"
                      style="width: 130px"
                    />
                    <span class="muted" style="font-size: 12px">同批号复检/二次入库时填写</span>
                  </div>
                </template>
              </el-table-column>
            </el-table>
            <div class="muted" style="font-size: 12px; margin-top: 6px">
              新批次必须同时填批号、生产日期、有效期（有效期须晚于生产日期）；质检不合格的货直接进冻结池，不进可售。
              建单只是草稿，确认入库才写库存与流水。
            </div>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">保存为草稿</el-button>
      </template>
    </el-dialog>

    <!-- 详情：单头 + 明细（批次/库位/数量/质检） -->
    <el-drawer v-model="detailVisible" title="入库单详情" size="720px" destroy-on-close>
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="单号">{{ detail.inbound_no }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <StatusTag type="inbound" :value="detail.status" />
            </el-descriptions-item>
            <el-descriptions-item label="到货单">{{ arrivalNo(detail.arrival_id) }}</el-descriptions-item>
            <el-descriptions-item label="仓库">{{ warehouseName(detail.warehouse_id) }}</el-descriptions-item>
            <el-descriptions-item label="确认人">
              {{ detail.confirmed_by ? `#${detail.confirmed_by}` : '-' }}
            </el-descriptions-item>
            <el-descriptions-item label="确认时间">{{ fmtDateTime(detail.confirmed_at) }}</el-descriptions-item>
            <el-descriptions-item label="备注" :span="2">{{ detail.remark || '-' }}</el-descriptions-item>
          </el-descriptions>

          <el-table :data="detail.items" border size="small" style="margin-top: 12px">
            <el-table-column label="采购明细（药品）" min-width="180">
              <template #default="{ row }">{{ itemName(row.po_item_id) }}</template>
            </el-table-column>
            <el-table-column label="批次" width="90" align="center">
              <template #default="{ row }">#{{ row.batch_id }}</template>
            </el-table-column>
            <el-table-column label="库位" width="140">
              <template #default="{ row }">{{ locationLabel(row.location_id) }}</template>
            </el-table-column>
            <el-table-column label="数量" width="110" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtQty(row.qty) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="单位成本" width="110" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtMoney(row.unit_cost) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="质检" width="100" align="center">
              <template #default="{ row }">
                <StatusTag type="qc" :value="row.qc_result" />
              </template>
            </el-table-column>
          </el-table>
          <div class="muted" style="font-size: 12px; margin-top: 8px">
            单位成本取自采购明细快照；草稿状态下明细还会变化，确认后才成为记账凭证。
          </div>
        </template>
      </div>
    </el-drawer>
  </div>
</template>
