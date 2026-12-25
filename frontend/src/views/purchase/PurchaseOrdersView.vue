<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  cancelOrder,
  createArrival,
  createOrder,
  getOrder,
  listOrders,
  submitOrder,
} from '../../api/purchase'
import { loadOptions } from '../../api/masterdata'
import { fmtDateTime, fmtMoney, fmtQty, optionsOf } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 采购订单：采购员下单 → 提交 → 仓管登记到货 → 验收入库。
 *
 * 三处口径必须写在页面上，否则用户一定把单位弄反：
 * 1. 数量与单价都按"录入包装单位"填（2 箱、1200 元/箱），
 *    服务端按药品包装换算成基本单位入库，所以输入框用 el-input 收字符串，
 *    不让 el-input-number 的浮点运算污染原始录入值；
 * 2. 单号、金额、药品名快照全部由服务端生成/抄写，前端只展示；
 * 3. 状态只能沿状态机走：草稿可提交/取消，提交后只能取消（且已到货就不能取消），
 *    所以行操作按钮按当前状态显隐，避免用户点了才报错。
 */
const statusOptions = optionsOf('purchase')

const loading = ref(false)
const rows = ref([])
const total = ref(0)
const query = reactive({ page: 1, page_size: 20, keyword: '', status: null })
const tableRef = ref()
// 选中行用于"登记到货"：到货是单头级动作，不放在行内按钮里
const selectedRow = ref(null)

// 字典：供应商给下拉与列表回显用，药品给明细行下拉用（都是启用中的档案）
const options = reactive({ suppliers: [], drugs: [] })

function supplierName(id) {
  const hit = options.suppliers.find((s) => s.id === id)
  return hit ? hit.name : `#${id}`
}

function drugLabel(drug) {
  return `${drug.code} ${drug.generic_name} ${drug.spec}`
}

async function loadOptionsDict() {
  const data = await loadOptions()
  options.suppliers = data.suppliers
  options.drugs = data.drugs
}

async function load() {
  loading.value = true
  try {
    const data = await listOrders({
      page: query.page,
      page_size: query.page_size,
      keyword: query.keyword || undefined,
      status: query.status ?? undefined,
    })
    rows.value = data.items
    total.value = data.total
    // 列表刷新后旧选中行可能已不在本页，直接清掉高亮，避免误对单
    selectedRow.value = null
    tableRef.value?.setCurrentRow()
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

function onCurrentChange(row) {
  selectedRow.value = row || null
}

// ---------------------------------------------------------------------------
// 新建采购单
// ---------------------------------------------------------------------------
const dialogVisible = ref(false)
const submitting = ref(false)
const formRef = ref()

function blankItem() {
  return { drug_id: null, pack_unit: '', qty: '', unit_price: '' }
}

const form = reactive({ supplier_id: null, remark: '', items: [blankItem()] })

const rules = {
  supplier_id: [{ required: true, message: '请选择供应商', trigger: 'change' }],
}

const isPositiveStr = (v) => String(v).trim() !== '' && !Number.isNaN(Number(v)) && Number(v) > 0
const isNonNegativeStr = (v) => String(v).trim() !== '' && !Number.isNaN(Number(v)) && Number(v) >= 0

function openCreate() {
  Object.assign(form, { supplier_id: null, remark: '', items: [blankItem()] })
  dialogVisible.value = true
}

function addItem() {
  form.items.push(blankItem())
}
function removeItem(index) {
  form.items.splice(index, 1)
}

/** 明细逐行校验：错误信息带行号，用户能直接定位到哪一行填错 */
function itemError() {
  if (!form.items.length) return '至少添加一行采购明细'
  for (const [i, line] of form.items.entries()) {
    const no = i + 1
    if (!line.drug_id) return `第 ${no} 行未选择药品`
    if (!isPositiveStr(line.qty)) return `第 ${no} 行数量必须是大于 0 的数字`
    if (!isNonNegativeStr(line.unit_price)) return `第 ${no} 行单价必须是不小于 0 的数字`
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
  const payload = {
    supplier_id: form.supplier_id,
    remark: form.remark || undefined,
    // 数量/单价按字符串提交：服务端用 Decimal 接收，避免 JS 浮点先丢精度
    items: form.items.map((line) => ({
      drug_id: line.drug_id,
      pack_unit: line.pack_unit.trim() || undefined,
      qty: String(line.qty).trim(),
      unit_price: String(line.unit_price).trim(),
    })),
  }
  submitting.value = true
  try {
    await createOrder(payload)
    ElMessage.success('采购单已创建（草稿），提交后才能登记到货')
    dialogVisible.value = false
    query.page = 1
    load()
  } finally {
    submitting.value = false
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
    // 列表出参不含明细（避免 N+1），详情必须再取一次
    detail.value = await getOrder(row.id)
  } finally {
    detailLoading.value = false
  }
}

// ---------------------------------------------------------------------------
// 提交 / 取消 / 到货
// ---------------------------------------------------------------------------
async function doSubmit(row) {
  await ElMessageBox.confirm(
    `提交采购单「${row.order_no}」后内容不可修改（改动只能取消重下），确定提交吗？`,
    '提交确认',
    { type: 'warning' },
  )
  await submitOrder(row.id)
  ElMessage.success('采购单已提交')
  load()
}

async function doCancel(row) {
  await ElMessageBox.confirm(
    `确定取消采购单「${row.order_no}」吗？已登记到货的单不能取消，如不再采购请改用关闭。`,
    '取消确认',
    { type: 'warning' },
  )
  await cancelOrder(row.id)
  ElMessage.success('采购单已取消')
  load()
}

const canArrive = computed(
  () => !!selectedRow.value && ['SUBMITTED', 'PARTIAL'].includes(selectedRow.value.status),
)

async function registerArrival() {
  const row = selectedRow.value
  if (!row) return
  let remark = ''
  try {
    const result = await ElMessageBox.prompt(
      `为采购单「${row.order_no}」登记一次到货，可填写备注：`,
      '登记到货',
      {
        inputPlaceholder: '选填，如 首批到货 / 冷链到货',
        confirmButtonText: '确认登记',
        cancelButtonText: '取消',
      },
    )
    remark = result.value || ''
  } catch {
    // 用户点了取消，什么都不做
    return
  }
  await createArrival({ po_id: row.id, remark: remark || undefined })
  ElMessage.success('到货单已登记，请在验收入库页建入库单')
  load()
}

onMounted(() => {
  loadOptionsDict()
  load()
})
</script>

<template>
  <div class="page">
    <h2 class="page__title">采购订单</h2>
    <p class="page__desc">
      采购单是库存与批次的源头：数量与单价按包装单位录入，服务端折算成基本单位入账；单号、金额、药品名快照由服务端生成。
      提交后才能登记到货，货到之后必须到"验收入库"页面建入库单并确认，库存才会真正增加。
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
        <el-button :disabled="!canArrive" @click="registerArrival">
          <el-icon><Van /></el-icon>登记到货
        </el-button>
        <el-button type="primary" @click="openCreate">
          <el-icon><Plus /></el-icon>新建采购单
        </el-button>
      </div>

      <el-table
        ref="tableRef"
        v-loading="loading"
        :data="rows"
        border
        stripe
        size="default"
        highlight-current-row
        @current-change="onCurrentChange"
      >
        <el-table-column prop="order_no" label="单号" width="190" fixed />
        <el-table-column label="供应商" min-width="170">
          <template #default="{ row }">{{ supplierName(row.supplier_id) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100" align="center">
          <template #default="{ row }">
            <StatusTag type="purchase" :value="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="金额" width="130" align="right">
          <template #default="{ row }">
            <span class="num">{{ fmtMoney(row.total_amount) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="制单人" width="90" align="center">
          <template #default="{ row }">#{{ row.created_by }}</template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <el-button v-if="row.status === 'DRAFT'" text type="success" size="small" @click="doSubmit(row)">
              提交
            </el-button>
            <el-button
              v-if="['DRAFT', 'SUBMITTED'].includes(row.status)"
              text
              type="danger"
              size="small"
              @click="doCancel(row)"
            >
              取消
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
        选中一行后可点"登记到货"：到货只登记，不动库存；入库数量在"验收入库"页逐行落到批次与库位。
      </div>
    </div>

    <!-- 新建：单头（供应商 + 备注）+ 可增删的明细行 -->
    <el-dialog v-model="dialogVisible" title="新建采购单" width="900px" destroy-on-close>
      <el-form ref="formRef" :model="form" :rules="rules" label-width="92px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="供应商" prop="supplier_id">
              <el-select v-model="form.supplier_id" filterable placeholder="选择启用的供应商" style="width: 100%">
                <el-option
                  v-for="s in options.suppliers"
                  :key="s.id"
                  :label="`${s.code} ${s.name}`"
                  :value="s.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="备注">
              <el-input v-model="form.remark" placeholder="选填" maxlength="255" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="采购明细">
          <div style="width: 100%">
            <el-table :data="form.items" size="small" border>
              <el-table-column label="药品" min-width="240">
                <template #default="{ row }">
                  <el-select v-model="row.drug_id" filterable placeholder="选择药品" size="small" style="width: 100%">
                    <el-option v-for="d in options.drugs" :key="d.id" :label="drugLabel(d)" :value="d.id" />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column label="包装单位" width="130">
                <template #default="{ row }">
                  <el-input v-model="row.pack_unit" size="small" placeholder="留空=基本单位" />
                </template>
              </el-table-column>
              <el-table-column label="数量" width="120">
                <template #default="{ row }">
                  <el-input v-model="row.qty" size="small" placeholder="如 2" />
                </template>
              </el-table-column>
              <el-table-column label="单价" width="130">
                <template #default="{ row }">
                  <el-input v-model="row.unit_price" size="small" placeholder="如 1200.00" />
                </template>
              </el-table-column>
              <el-table-column label="" width="70">
                <template #default="{ $index }">
                  <el-button text type="danger" size="small" @click="removeItem($index)">移除</el-button>
                </template>
              </el-table-column>
            </el-table>
            <el-button text type="primary" size="small" style="margin-top: 6px" @click="addItem">
              <el-icon><Plus /></el-icon>添加明细
            </el-button>
            <div class="muted" style="font-size: 12px">
              数量按包装单位录入，服务端折算基本单位；包装单位必须与药品档案里维护的一致，留空表示按基本单位。
              金额按明细汇总，由服务端计算。
            </div>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">保存为草稿</el-button>
      </template>
    </el-dialog>

    <!-- 详情：单头 + 明细（qty / unit_cost 都是基本单位口径） -->
    <el-drawer v-model="detailVisible" title="采购单详情" size="760px" destroy-on-close>
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="单号">{{ detail.order_no }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <StatusTag type="purchase" :value="detail.status" />
            </el-descriptions-item>
            <el-descriptions-item label="供应商">{{ supplierName(detail.supplier_id) }}</el-descriptions-item>
            <el-descriptions-item label="金额">{{ fmtMoney(detail.total_amount) }}</el-descriptions-item>
            <el-descriptions-item label="制单人">#{{ detail.created_by }}</el-descriptions-item>
            <el-descriptions-item label="创建时间">{{ fmtDateTime(detail.created_at) }}</el-descriptions-item>
            <el-descriptions-item label="备注" :span="2">{{ detail.remark || '-' }}</el-descriptions-item>
          </el-descriptions>

          <el-table :data="detail.items" border size="small" style="margin-top: 12px">
            <el-table-column prop="drug_name" label="药品" min-width="150" />
            <el-table-column prop="drug_spec" label="规格" min-width="130" />
            <el-table-column label="录入单位" width="120" align="center">
              <template #default="{ row }">{{ row.pack_unit || row.base_unit }} × {{ row.factor }}</template>
            </el-table-column>
            <el-table-column label="数量(基本单位)" width="130" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtQty(row.qty) }} {{ row.base_unit }}</span>
              </template>
            </el-table-column>
            <el-table-column label="包装单价" width="110" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtMoney(row.unit_price) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="基本单位成本" width="130" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtMoney(row.unit_cost) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="金额" width="110" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtMoney(row.amount) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="已到货" width="110" align="right">
              <template #default="{ row }">
                <span class="num">{{ fmtQty(row.arrived_qty) }}</span>
              </template>
            </el-table-column>
          </el-table>
          <div class="muted" style="font-size: 12px; margin-top: 8px">
            明细数量与已到货量都是基本单位口径；包装单价是下单时的快照，之后不再跟随主数据变化。
          </div>
        </template>
      </div>
    </el-drawer>
  </div>
</template>
