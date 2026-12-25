<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { createReturn, getReturn, inspectReturn, listReturns } from '../../api/returns'
import { loadOptions } from '../../api/masterdata'
import { fmtDateTime, fmtMoney, fmtQty, optionsOf } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 退货与质检。
 *
 * 退货**必须先进待检**：登记后货只进冻结区（qty_frozen），可售量一点不增加；
 * 只有质检裁决 PASS 且剩余效期达标，才会把货从冻结放回可售；
 * FAIL 则永久进隔离区，不再参与销售。
 *
 * 登记与裁决刻意是两个人（销售登记、质检裁决）：登记的人希望货能再卖（业绩），
 * 裁决的人要对质量负责，同一人既登记又判合格就是自己给自己开绿灯。
 */
const loading = ref(false)
const rows = ref([])
const total = ref(0)
const query = reactive({ page: 1, page_size: 20, status: null, so_id: '' })

const options = reactive({ customers: [], locations: [] })
const customerName = (id) => options.customers.find((c) => c.id === id)?.name || `#${id}`
const RETURN_STATUS = optionsOf('return')

async function loadOptionsData() {
  const data = await loadOptions()
  options.customers = data.customers
  options.locations = data.locations
}

async function load() {
  loading.value = true
  try {
    const data = await listReturns({
      page: query.page,
      page_size: query.page_size,
      status: query.status ?? undefined,
      // so_id 是手填的 id，空串不能直接当数字发出去
      so_id: query.so_id === '' ? undefined : Number(query.so_id),
    })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function resetQuery() {
  query.status = null
  query.so_id = ''
  query.page = 1
  load()
}

// ---------------------------------------------------------------------------
// 登记退货
// ---------------------------------------------------------------------------
const createVisible = ref(false)
const creating = ref(false)
const createForm = reactive({ so_item_id: null, qty: 1, reason: '', location_id: null })

function openCreate() {
  createForm.so_item_id = null
  createForm.qty = 1
  createForm.reason = ''
  createForm.location_id = null
  createVisible.value = true
}

async function submitCreate() {
  if (!createForm.so_item_id) {
    ElMessage.warning('请填写销售明细 id（可在销售单详情里查看明细 id）')
    return
  }
  if (!(Number(createForm.qty) > 0)) {
    ElMessage.warning('退货数量必须大于 0')
    return
  }
  if (!createForm.reason.trim()) {
    ElMessage.warning('请填写退货原因（要写进质量档案）')
    return
  }
  creating.value = true
  try {
    await createReturn({
      so_item_id: createForm.so_item_id,
      qty: Number(createForm.qty),
      reason: createForm.reason.trim(),
      // 库位不选就交给服务端：原销售明细库位 → 最近一次出库库位
      location_id: createForm.location_id || undefined,
    })
    ElMessage.success('退货已登记，货已进待检冻结区')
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
    detail.value = await getReturn(row.id)
  } finally {
    detailLoading.value = false
  }
}

// ---------------------------------------------------------------------------
// 质检裁决
// ---------------------------------------------------------------------------
const inspectVisible = ref(false)
const inspecting = ref(false)
const inspectForm = reactive({ id: null, return_no: '', qc_result: 'PASS', qc_conclusion: '' })

function openInspect(row) {
  inspectForm.id = row.id
  inspectForm.return_no = row.return_no
  inspectForm.qc_result = 'PASS'
  inspectForm.qc_conclusion = ''
  inspectVisible.value = true
}

async function submitInspect() {
  if (inspectForm.qc_result === 'FAIL' && !inspectForm.qc_conclusion.trim()) {
    ElMessage.warning('判不合格必须写明质检说明')
    return
  }
  inspecting.value = true
  try {
    await inspectReturn(inspectForm.id, {
      qc_result: inspectForm.qc_result,
      qc_conclusion: inspectForm.qc_conclusion.trim() || null,
    })
    ElMessage.success(inspectForm.qc_result === 'PASS' ? '已判合格，冻结量放回可售' : '已判不合格，货转隔离区冻结')
    inspectVisible.value = false
    load()
    if (detailVisible.value && detail.value?.id === inspectForm.id) {
      detail.value = await getReturn(inspectForm.id)
    }
  } finally {
    inspecting.value = false
  }
}

onMounted(async () => {
  await loadOptionsData()
  load()
})
</script>

<template>
  <div class="page">
    <h2 class="page__title">退货与质检</h2>
    <p class="page__desc">
      退货必须先进待检：登记后数量进冻结区、不动可售；质检 PASS 且剩余效期达标才回可售，FAIL 进隔离区冻结。
    </p>

    <div class="card">
      <div class="toolbar">
        <el-select v-model="query.status" placeholder="状态" clearable style="width: 140px" @change="query.page = 1; load()">
          <el-option v-for="opt in RETURN_STATUS" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
        <el-input
          v-model="query.so_id"
          placeholder="原销售单 id"
          clearable
          style="width: 160px"
          @keyup.enter="query.page = 1; load()"
          @clear="resetQuery"
        />
        <el-button type="primary" @click="query.page = 1; load()">
          <el-icon><Search /></el-icon>查询
        </el-button>
        <el-button @click="resetQuery">重置</el-button>
        <div class="toolbar__grow" />
        <el-button type="primary" @click="openCreate">
          <el-icon><Plus /></el-icon>登记退货
        </el-button>
      </div>

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column prop="return_no" label="退货单号" width="170" fixed />
        <el-table-column label="客户" min-width="140">
          <template #default="{ row }">{{ customerName(row.customer_id) }}</template>
        </el-table-column>
        <el-table-column label="批次" width="90" align="center">
          <template #default="{ row }">#{{ row.batch_id }}</template>
        </el-table-column>
        <el-table-column label="数量" width="100" align="right">
          <template #default="{ row }"><span class="num">{{ fmtQty(row.qty) }}</span></template>
        </el-table-column>
        <el-table-column label="金额" width="120" align="right">
          <template #default="{ row }"><span class="num">{{ fmtMoney(row.amount) }}</span></template>
        </el-table-column>
        <el-table-column label="状态" width="110" align="center">
          <template #default="{ row }">
            <StatusTag type="return" :value="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="质检结果" width="100" align="center">
          <template #default="{ row }">
            <StatusTag v-if="row.qc_result" type="qc" :value="row.qc_result" />
            <span v-else class="muted">未裁决</span>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <el-button
              v-if="row.status === 'PENDING_QC'"
              text
              type="warning"
              size="small"
              @click="openInspect(row)"
            >
              质检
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

    <!-- 登记退货 -->
    <el-dialog v-model="createVisible" title="登记退货" width="560px" destroy-on-close>
      <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px">
        <template #title>
          退货只能退"已出库"的货：填原销售明细 id（先在销售单详情里查该行明细 id），
          批次、客户、单价由原明细带出。登记后货进冻结区，质量不因"客户退回来"而自动恢复。
        </template>
      </el-alert>
      <el-form label-width="110px">
        <el-form-item label="销售明细 id" required>
          <el-input-number
            v-model="createForm.so_item_id"
            :min="1"
            :precision="0"
            controls-position="right"
            style="width: 200px"
          />
        </el-form-item>
        <el-form-item label="退货数量" required>
          <el-input-number
            v-model="createForm.qty"
            :min="0.001"
            :precision="3"
            :step="1"
            controls-position="right"
            style="width: 200px"
          />
        </el-form-item>
        <el-form-item label="入库库位">
          <el-select v-model="createForm.location_id" filterable clearable placeholder="不选则按原单库位" style="width: 260px">
            <el-option
              v-for="l in options.locations"
              :key="l.id"
              :label="`${l.code} ${l.name}`"
              :value="l.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="退货原因" required>
          <el-input v-model="createForm.reason" type="textarea" :rows="3" maxlength="255" show-word-limit />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">提交</el-button>
      </template>
    </el-dialog>

    <!-- 质检裁决 -->
    <el-dialog v-model="inspectVisible" :title="`质检裁决 · ${inspectForm.return_no}`" width="560px" destroy-on-close>
      <el-alert type="warning" :closable="false" show-icon style="margin-bottom: 12px">
        <template #title>
          PASS 需剩余效期达标才回可售，否则服务端拒绝（货继续留在冻结区）；
          FAIL 进隔离区冻结，并必须写明质检说明。
        </template>
      </el-alert>
      <el-form label-width="90px">
        <el-form-item label="质检结论" required>
          <el-radio-group v-model="inspectForm.qc_result">
            <el-radio value="PASS">合格（回可售）</el-radio>
            <el-radio value="FAIL">不合格（转隔离）</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="质检说明" :required="inspectForm.qc_result === 'FAIL'">
          <el-input v-model="inspectForm.qc_conclusion" type="textarea" :rows="3" maxlength="255" show-word-limit />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="inspectVisible = false">取消</el-button>
        <el-button type="primary" :loading="inspecting" @click="submitInspect">提交裁决</el-button>
      </template>
    </el-dialog>

    <!-- 详情 -->
    <el-drawer v-model="detailVisible" title="退货单详情" size="700px" destroy-on-close>
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="退货单号">{{ detail.return_no }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <StatusTag type="return" :value="detail.status" />
            </el-descriptions-item>
            <el-descriptions-item label="原销售单">#{{ detail.so_id }}</el-descriptions-item>
            <el-descriptions-item label="原销售明细">#{{ detail.so_item_id }}</el-descriptions-item>
            <el-descriptions-item label="客户">{{ customerName(detail.customer_id) }}</el-descriptions-item>
            <el-descriptions-item label="批次">#{{ detail.batch_id }}</el-descriptions-item>
            <el-descriptions-item label="入库库位">#{{ detail.location_id }}</el-descriptions-item>
            <el-descriptions-item label="数量">{{ fmtQty(detail.qty) }}</el-descriptions-item>
            <el-descriptions-item label="单价">{{ fmtMoney(detail.unit_price) }}</el-descriptions-item>
            <el-descriptions-item label="金额">{{ fmtMoney(detail.amount) }}</el-descriptions-item>
            <el-descriptions-item label="创建时间">{{ fmtDateTime(detail.created_at) }}</el-descriptions-item>
            <el-descriptions-item label="质检结果">
              <StatusTag v-if="detail.qc_result" type="qc" :value="detail.qc_result" />
              <span v-else class="muted">未裁决</span>
            </el-descriptions-item>
            <el-descriptions-item label="质检时间">{{ fmtDateTime(detail.qc_at) }}</el-descriptions-item>
            <el-descriptions-item label="质检人">
              {{ detail.qc_operator_id ? `#${detail.qc_operator_id}` : '-' }}
            </el-descriptions-item>
            <el-descriptions-item label="退货原因" :span="2">{{ detail.reason }}</el-descriptions-item>
            <el-descriptions-item label="质检说明" :span="2">{{ detail.qc_conclusion || '-' }}</el-descriptions-item>
          </el-descriptions>
        </template>
      </div>
    </el-drawer>
  </div>
</template>
