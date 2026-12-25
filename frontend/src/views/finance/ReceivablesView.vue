<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { createReceipt, listReceipts, listReceivables } from '../../api/finance'
import { loadOptions } from '../../api/masterdata'
import { fmtDate, fmtDateTime, fmtMoney, optionsOf } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 应收与收款。
 *
 * 应收不是手填的：它在出库确认时由服务端按发货金额自动生成（退货会冲减）。
 * 所以本页只有"登记收款"这一个写操作，而收款也永远不是"直接改已收金额"：
 * 每收一笔就追加一张收款单，同时推进应收头——已收金额必须等于收款单之和，
 * 否则钱从哪来说不清（对账第一关）。
 *
 * 一个硬边界：本次收款不得超过未收余额；数据库的 CHECK 会在 UPDATE 时拦，
 * 前端先给出更清楚的提示，避免用户白填一遍。
 */
const loading = ref(false)
const rows = ref([])
const total = ref(0)
const query = reactive({ page: 1, page_size: 20, keyword: '', status: null })

const options = reactive({ customers: [] })
const customerName = (id) => options.customers.find((c) => c.id === id)?.name || `#${id}`
const RECEIVABLE_STATUS = optionsOf('receivable')
const METHODS = optionsOf('method')

/** 未收余额：金额是退货冲减后的净额减去已收；这里只用于展示与上限校验，记账一律在服务端 */
function unpaidOf(row) {
  return Number(row.amount) - Number(row.received_amount)
}

async function loadOptionsData() {
  const data = await loadOptions()
  options.customers = data.customers
}

async function load() {
  loading.value = true
  try {
    const data = await listReceivables({ ...query, status: query.status ?? undefined })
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
// 收款记录
// ---------------------------------------------------------------------------
const receiptsVisible = ref(false)
const receiptsLoading = ref(false)
const receipts = ref([])
const receiptTarget = ref(null)

async function openReceipts(row) {
  receiptTarget.value = row
  receiptsVisible.value = true
  receiptsLoading.value = true
  receipts.value = []
  try {
    receipts.value = await listReceipts(row.id)
  } finally {
    receiptsLoading.value = false
  }
}

// ---------------------------------------------------------------------------
// 登记收款
// ---------------------------------------------------------------------------
const receiptVisible = ref(false)
const submitting = ref(false)
const receiptForm = reactive({
  id: null,
  receivable_no: '',
  receivable_amount: 0,
  received_amount: 0,
  unpaid: 0,
  amount: 0,
  method: 'TRANSFER',
  remark: '',
})

function openReceipt(row) {
  if (row.status === 'SETTLED' || row.status === 'CANCELLED') {
    ElMessage.warning('该应收已结清或已作废，不能再登记收款')
    return
  }
  const unpaid = unpaidOf(row)
  Object.assign(receiptForm, {
    id: row.id,
    receivable_no: row.receivable_no,
    receivable_amount: Number(row.amount),
    received_amount: Number(row.received_amount),
    unpaid,
    // 默认按"把余额一次性收完"，用户可以改小（分期收款）
    amount: unpaid,
    method: 'TRANSFER',
    remark: '',
  })
  receiptVisible.value = true
}

async function submitReceipt() {
  const amount = Number(receiptForm.amount)
  if (!(amount > 0)) {
    ElMessage.warning('收款金额必须大于 0')
    return
  }
  if (amount - receiptForm.unpaid > 1e-9) {
    ElMessage.warning(`收款金额不能超过未收余额 ${fmtMoney(receiptForm.unpaid)}`)
    return
  }
  submitting.value = true
  try {
    await createReceipt(receiptForm.id, {
      amount,
      method: receiptForm.method,
      remark: receiptForm.remark.trim() || null,
    })
    ElMessage.success('收款已登记')
    receiptVisible.value = false
    load()
    // 收款记录抽屉正开着同一条应收时同步刷新
    if (receiptsVisible.value && receiptTarget.value?.id === receiptForm.id) {
      receipts.value = await listReceipts(receiptForm.id)
    }
  } finally {
    submitting.value = false
  }
}

onMounted(async () => {
  await loadOptionsData()
  load()
})
</script>

<template>
  <div class="page">
    <h2 class="page__title">应收与收款</h2>
    <p class="page__desc">
      应收在出库确认时自动生成、退货自动冲减；收款只能追加收款单，已收金额必须等于收款单之和。
    </p>

    <div class="card">
      <div class="toolbar">
        <el-input
          v-model="query.keyword"
          placeholder="应收单号 / 客户"
          clearable
          style="width: 220px"
          @keyup.enter="query.page = 1; load()"
          @clear="resetQuery"
        />
        <el-select v-model="query.status" placeholder="状态" clearable style="width: 140px" @change="query.page = 1; load()">
          <el-option v-for="opt in RECEIVABLE_STATUS" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
        <el-button type="primary" @click="query.page = 1; load()">
          <el-icon><Search /></el-icon>查询
        </el-button>
        <el-button @click="resetQuery">重置</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column prop="receivable_no" label="应收单号" width="180" fixed />
        <el-table-column label="客户" min-width="150">
          <template #default="{ row }">{{ customerName(row.customer_id) }}</template>
        </el-table-column>
        <el-table-column label="金额" width="130" align="right">
          <template #default="{ row }"><span class="num">{{ fmtMoney(row.amount) }}</span></template>
        </el-table-column>
        <el-table-column label="已收" width="130" align="right">
          <template #default="{ row }"><span class="num">{{ fmtMoney(row.received_amount) }}</span></template>
        </el-table-column>
        <el-table-column label="未收" width="130" align="right">
          <template #default="{ row }"><span class="num">{{ fmtMoney(unpaidOf(row)) }}</span></template>
        </el-table-column>
        <el-table-column label="状态" width="110" align="center">
          <template #default="{ row }">
            <StatusTag type="receivable" :value="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="到期日" width="120">
          <template #default="{ row }">{{ fmtDate(row.due_date) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" size="small" @click="openReceipts(row)">收款记录</el-button>
            <el-button
              v-if="['UNPAID', 'PARTIAL'].includes(row.status)"
              text
              type="success"
              size="small"
              @click="openReceipt(row)"
            >
              登记收款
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

    <!-- 收款记录 -->
    <el-drawer v-model="receiptsVisible" title="收款记录" size="720px" destroy-on-close>
      <template v-if="receiptTarget">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="应收单号">{{ receiptTarget.receivable_no }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <StatusTag type="receivable" :value="receiptTarget.status" />
          </el-descriptions-item>
          <el-descriptions-item label="客户">{{ customerName(receiptTarget.customer_id) }}</el-descriptions-item>
          <el-descriptions-item label="到期日">{{ fmtDate(receiptTarget.due_date) }}</el-descriptions-item>
          <el-descriptions-item label="应收金额">{{ fmtMoney(receiptTarget.amount) }}</el-descriptions-item>
          <el-descriptions-item label="未收余额">{{ fmtMoney(unpaidOf(receiptTarget)) }}</el-descriptions-item>
        </el-descriptions>
      </template>

      <el-table v-loading="receiptsLoading" :data="receipts" border size="small" style="margin-top: 12px">
        <el-table-column prop="receipt_no" label="收款单号" width="170" />
        <el-table-column label="金额" width="120" align="right">
          <template #default="{ row }"><span class="num">{{ fmtMoney(row.amount) }}</span></template>
        </el-table-column>
        <el-table-column label="方式" width="100" align="center">
          <template #default="{ row }">
            <StatusTag type="method" :value="row.method" />
          </template>
        </el-table-column>
        <el-table-column label="到账时间" width="170">
          <template #default="{ row }">{{ fmtDateTime(row.received_at) }}</template>
        </el-table-column>
        <el-table-column label="操作人" width="90" align="center">
          <template #default="{ row }">#{{ row.operator_id }}</template>
        </el-table-column>
        <el-table-column label="备注" min-width="120" show-overflow-tooltip>
          <template #default="{ row }">{{ row.remark || '-' }}</template>
        </el-table-column>
      </el-table>
    </el-drawer>

    <!-- 登记收款 -->
    <el-dialog v-model="receiptVisible" title="登记收款" width="520px" destroy-on-close>
      <el-descriptions :column="2" border size="small" style="margin-bottom: 12px">
        <el-descriptions-item label="应收单号">{{ receiptForm.receivable_no }}</el-descriptions-item>
        <el-descriptions-item label="未收余额">{{ fmtMoney(receiptForm.unpaid) }}</el-descriptions-item>
        <el-descriptions-item label="应收金额">{{ fmtMoney(receiptForm.receivable_amount) }}</el-descriptions-item>
        <el-descriptions-item label="已收">{{ fmtMoney(receiptForm.received_amount) }}</el-descriptions-item>
      </el-descriptions>

      <el-form label-width="86px">
        <el-form-item label="收款金额" required>
          <el-input-number
            v-model="receiptForm.amount"
            :min="0.01"
            :max="receiptForm.unpaid"
            :precision="2"
            :step="100"
            controls-position="right"
            style="width: 200px"
          />
          <span class="muted" style="font-size: 12px; margin-left: 8px">不得超过未收余额</span>
        </el-form-item>
        <el-form-item label="收款方式" required>
          <el-select v-model="receiptForm.method" style="width: 200px">
            <el-option v-for="opt in METHODS" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="receiptForm.remark" type="textarea" :rows="2" maxlength="255" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="receiptVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitReceipt">提交</el-button>
      </template>
    </el-dialog>
  </div>
</template>
