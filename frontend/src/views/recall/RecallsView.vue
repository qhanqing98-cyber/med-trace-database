<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  cancelRecall,
  closeRecall,
  createRecall,
  disposeNotice,
  getRecall,
  listRecalls,
  notifyRecall,
  registerReturn,
} from '../../api/recall'
import { loadOptions } from '../../api/masterdata'
import { fmtDateTime, fmtQty, optionsOf } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 召回：发起 → 通知客户 → 客户退回 → 处置 → 关闭（未通知前可取消）。
 *
 * 两条硬规则：
 * 1. **发起即冻结该批次全部可售量**：可售 → 冻结，货还在库里但不能再卖；
 *    取消召回时按冻结流水原样解冻，批次恢复 NORMAL。
 * 2. **退回的货绝不回可售**：默认进隔离区，只能销毁 / 退供应商 / 解除冻结，
 *    解除冻结也只是解除"召回冻结"，不等于可以销售。
 *
 * 通知单的"通知量"是发起召回那一刻该客户该批次的已购量快照，
 * 之后客户再买再退都不改变这个分母，对账才有稳定口径。
 */
const loading = ref(false)
const rows = ref([])
const total = ref(0)
const query = reactive({ page: 1, page_size: 20, keyword: '', status: null })

const options = reactive({ customers: [] })
const customerName = (id) => options.customers.find((c) => c.id === id)?.name || `#${id}`
const RECALL_STATUS = optionsOf('recall')
const LEVELS = optionsOf('level')
const DISPOSE_METHODS = optionsOf('dispose')

// 通知单的确认状态不在全局字典里（只有召回域用到），在页面内单独映射
const CONFIRM_STATUS = {
  PENDING: { label: '待确认', tag: 'warning' },
  CONFIRMED: { label: '已确认', tag: 'success' },
  UNREACHABLE: { label: '无法联系', tag: 'danger' },
}
const confirmInfo = (value) => CONFIRM_STATUS[value] || { label: value || '-', tag: 'info' }

async function loadOptionsData() {
  const data = await loadOptions()
  options.customers = data.customers
}

async function load() {
  loading.value = true
  try {
    const data = await listRecalls({ ...query, status: query.status ?? undefined })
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
// 新建召回
// ---------------------------------------------------------------------------
const createVisible = ref(false)
const creating = ref(false)
const createForm = reactive({ batch_id: null, reason: '', level: 'LEVEL3' })

function openCreate() {
  createForm.batch_id = null
  createForm.reason = ''
  createForm.level = 'LEVEL3'
  createVisible.value = true
}

async function submitCreate() {
  if (!createForm.batch_id) {
    ElMessage.warning('请填写要召回的批次 id')
    return
  }
  if (!createForm.reason.trim()) {
    ElMessage.warning('请填写召回原因')
    return
  }
  creating.value = true
  try {
    const created = await createRecall({
      batch_id: createForm.batch_id,
      reason: createForm.reason.trim(),
      level: createForm.level,
    })
    ElMessage.success('召回已发起，该批次可售量已全部冻结')
    createVisible.value = false
    load()
    // 直接打开详情：发起后的下一步就是"通知客户"
    detailId.value = created.id
    detail.value = created
    detailVisible.value = true
  } finally {
    creating.value = false
  }
}

// ---------------------------------------------------------------------------
// 详情 + 各动作
// ---------------------------------------------------------------------------
const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref(null)
const detailId = ref(null)

async function openDetail(row) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  detailId.value = row.id
  try {
    detail.value = await getRecall(row.id)
  } finally {
    detailLoading.value = false
  }
}

async function refreshDetail() {
  if (!detailId.value) return
  detail.value = await getRecall(detailId.value)
  load()
}

async function handleNotify() {
  await ElMessageBox.confirm(
    '系统会按该批次已确认出库记录反查客户并生成通知单；通知后就不能再取消召回。确定通知吗？',
    '通知客户',
    { type: 'warning' },
  )
  await notifyRecall(detailId.value)
  ElMessage.success('已生成客户通知单')
  await refreshDetail()
}

async function handleClose() {
  await ElMessageBox.confirm(
    '关闭召回要求所有客户的退回量都已处置完毕；只要还有"已退回未处置"的数量，服务端会拒绝。确定关闭吗？',
    '关闭召回',
    { type: 'warning' },
  )
  await closeRecall(detailId.value)
  ElMessage.success('召回已关闭')
  await refreshDetail()
}

async function handleCancel() {
  await ElMessageBox.confirm(
    '取消召回会按冻结流水原样解冻，批次恢复为正常状态。只有还没通知客户时才允许取消。确定取消吗？',
    '取消召回',
    { type: 'warning' },
  )
  await cancelRecall(detailId.value)
  ElMessage.success('召回已取消，冻结量已释放')
  await refreshDetail()
}

// 登记退回 / 处置 共用一个弹窗，靠 actionMode 区分
const actionVisible = ref(false)
const actionMode = ref('return')
const actionSubmitting = ref(false)
const actionForm = reactive({ customer_id: null, qty: null, method: 'DESTROY', remark: '' })

const actionTitle = computed(() =>
  actionMode.value === 'return' ? '登记客户退回' : '处置退回药品',
)

const selectedNotice = computed(
  () => detail.value?.notices.find((n) => n.customer_id === actionForm.customer_id) || null,
)

const actionHint = computed(() => {
  const notice = selectedNotice.value
  if (!notice) return ''
  if (actionMode.value === 'return') {
    const remaining = Number(notice.notified_qty) - Number(notice.returned_qty)
    return `该客户通知 ${fmtQty(notice.notified_qty)}，已退 ${fmtQty(notice.returned_qty)}，还可退 ${fmtQty(remaining)}`
  }
  const remaining = Number(notice.returned_qty) - Number(notice.disposed_qty)
  return `该客户已退回 ${fmtQty(notice.returned_qty)}，已处置 ${fmtQty(notice.disposed_qty)}，待处置 ${fmtQty(remaining)}`
})

function openAction(mode) {
  actionMode.value = mode
  actionForm.customer_id = null
  actionForm.qty = null
  actionForm.method = 'DESTROY'
  actionForm.remark = ''
  actionVisible.value = true
}

async function submitAction() {
  if (!actionForm.customer_id) {
    ElMessage.warning('请选择客户（只能选本次召回通知名单里的客户）')
    return
  }
  if (actionMode.value === 'return' && !(Number(actionForm.qty) > 0)) {
    ElMessage.warning('退回数量必须大于 0')
    return
  }
  actionSubmitting.value = true
  try {
    if (actionMode.value === 'return') {
      await registerReturn(detailId.value, {
        customer_id: actionForm.customer_id,
        qty: Number(actionForm.qty),
        remark: actionForm.remark.trim() || null,
      })
      ElMessage.success('退回已登记，货进隔离区冻结')
    } else {
      await disposeNotice(detailId.value, {
        customer_id: actionForm.customer_id,
        method: actionForm.method,
        // 不填数量＝处置该客户全部待处置量
        qty: actionForm.qty ? Number(actionForm.qty) : null,
        remark: actionForm.remark.trim() || null,
      })
      ElMessage.success('处置已登记')
    }
    actionVisible.value = false
    await refreshDetail()
  } finally {
    actionSubmitting.value = false
  }
}

onMounted(async () => {
  await loadOptionsData()
  load()
})
</script>

<template>
  <div class="page">
    <h2 class="page__title">召回管理</h2>
    <p class="page__desc">
      召回按批次发起：发起即冻结该批次全部可售量，沿已出库记录通知客户，退回的货只进隔离区，处置完毕才能关闭。
    </p>

    <div class="card">
      <div class="toolbar">
        <el-input
          v-model="query.keyword"
          placeholder="召回单号"
          clearable
          style="width: 220px"
          @keyup.enter="query.page = 1; load()"
          @clear="resetQuery"
        />
        <el-select v-model="query.status" placeholder="状态" clearable style="width: 140px" @change="query.page = 1; load()">
          <el-option v-for="opt in RECALL_STATUS" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
        <el-button type="primary" @click="query.page = 1; load()">
          <el-icon><Search /></el-icon>查询
        </el-button>
        <el-button @click="resetQuery">重置</el-button>
        <div class="toolbar__grow" />
        <el-button type="danger" @click="openCreate">
          <el-icon><Plus /></el-icon>发起召回
        </el-button>
      </div>

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column prop="recall_no" label="召回单号" width="170" fixed />
        <el-table-column label="批次" width="90" align="center">
          <template #default="{ row }">#{{ row.batch_id }}</template>
        </el-table-column>
        <el-table-column prop="reason" label="原因" min-width="200" show-overflow-tooltip />
        <el-table-column label="级别" width="130" align="center">
          <template #default="{ row }">
            <StatusTag type="level" :value="row.level" />
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110" align="center">
          <template #default="{ row }">
            <StatusTag type="recall" :value="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" size="small" @click="openDetail(row)">详情</el-button>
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

    <!-- 发起召回 -->
    <el-dialog v-model="createVisible" title="发起召回" width="540px" destroy-on-close>
      <el-alert type="error" :closable="false" show-icon style="margin-bottom: 12px">
        <template #title>
          发起即冻结该批次全部可售量（可售 → 冻结，货还在库里但不能再卖），并把批次置为召回状态。
        </template>
      </el-alert>
      <el-form label-width="86px">
        <el-form-item label="批次 id" required>
          <el-input-number
            v-model="createForm.batch_id"
            :min="1"
            :precision="0"
            controls-position="right"
            style="width: 200px"
          />
        </el-form-item>
        <el-form-item label="召回级别" required>
          <el-select v-model="createForm.level" style="width: 200px">
            <el-option v-for="opt in LEVELS" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="召回原因" required>
          <el-input v-model="createForm.reason" type="textarea" :rows="3" maxlength="255" show-word-limit />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="danger" :loading="creating" @click="submitCreate">发起并冻结</el-button>
      </template>
    </el-dialog>

    <!-- 详情 -->
    <el-drawer v-model="detailVisible" title="召回详情" size="900px" destroy-on-close>
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="3" border size="small">
            <el-descriptions-item label="召回单号">{{ detail.recall_no }}</el-descriptions-item>
            <el-descriptions-item label="批次">#{{ detail.batch_id }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <StatusTag type="recall" :value="detail.status" />
            </el-descriptions-item>
            <el-descriptions-item label="级别">
              <StatusTag type="level" :value="detail.level" />
            </el-descriptions-item>
            <el-descriptions-item label="创建时间">{{ fmtDateTime(detail.created_at) }}</el-descriptions-item>
            <el-descriptions-item label="关闭时间">{{ fmtDateTime(detail.closed_at) }}</el-descriptions-item>
            <el-descriptions-item label="召回原因" :span="3">{{ detail.reason }}</el-descriptions-item>
          </el-descriptions>

          <div class="detail__title">客户通知单</div>
          <el-table :data="detail.notices" border size="small">
            <el-table-column label="客户" min-width="140">
              <template #default="{ row }">{{ customerName(row.customer_id) }}</template>
            </el-table-column>
            <el-table-column label="通知量" width="100" align="right">
              <template #default="{ row }"><span class="num">{{ fmtQty(row.notified_qty) }}</span></template>
            </el-table-column>
            <el-table-column label="确认状态" width="110" align="center">
              <template #default="{ row }">
                <el-tag :type="confirmInfo(row.confirm_status).tag" size="small" disable-transitions>
                  {{ confirmInfo(row.confirm_status).label }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="退回量" width="100" align="right">
              <template #default="{ row }"><span class="num">{{ fmtQty(row.returned_qty) }}</span></template>
            </el-table-column>
            <el-table-column label="处置方式" width="120" align="center">
              <template #default="{ row }">
                <StatusTag v-if="row.dispose_method" type="dispose" :value="row.dispose_method" />
                <span v-else class="muted">-</span>
              </template>
            </el-table-column>
            <el-table-column label="处置量" width="100" align="right">
              <template #default="{ row }"><span class="num">{{ fmtQty(row.disposed_qty) }}</span></template>
            </el-table-column>
          </el-table>
          <div v-if="!detail.notices.length" class="muted" style="font-size: 12px; margin-top: 8px">
            还没有通知单：点下方"通知客户"，服务端会沿已确认出库记录反查客户生成。
          </div>
        </template>
      </div>

      <template #footer>
        <div class="drawer__footer">
          <el-button
            v-if="detail && detail.status === 'INITIATED'"
            type="danger"
            plain
            @click="handleCancel"
          >
            取消召回
          </el-button>
          <el-button
            v-if="detail && detail.status === 'INITIATED'"
            type="primary"
            @click="handleNotify"
          >
            通知客户
          </el-button>
          <el-button
            v-if="detail && ['NOTIFYING', 'RETURNING'].includes(detail.status)"
            @click="openAction('return')"
          >
            登记退回
          </el-button>
          <el-button
            v-if="detail && detail.status === 'RETURNING'"
            @click="openAction('dispose')"
          >
            处置
          </el-button>
          <el-button
            v-if="detail && detail.status === 'RETURNING'"
            type="primary"
            @click="handleClose"
          >
            关闭召回
          </el-button>
        </div>
      </template>
    </el-drawer>

    <!-- 登记退回 / 处置 -->
    <el-dialog v-model="actionVisible" :title="actionTitle" width="540px" destroy-on-close>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 12px"
      >
        <template #title>
          <span v-if="actionMode === 'return'">
            退回量不得超过该客户的通知量；退回的货默认进隔离区冻结，绝不回可售。
          </span>
          <span v-else>
            销毁 / 退供应商会冲减账面库存；解除冻结只是解除召回冻结，货仍不可售。
          </span>
        </template>
      </el-alert>
      <el-form label-width="86px">
        <el-form-item label="客户" required>
          <el-select v-model="actionForm.customer_id" filterable placeholder="选择通知名单中的客户" style="width: 100%">
            <el-option
              v-for="notice in detail ? detail.notices : []"
              :key="notice.id"
              :label="customerName(notice.customer_id)"
              :value="notice.customer_id"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-if="actionMode === 'dispose'" label="处置方式" required>
          <el-select v-model="actionForm.method" style="width: 200px">
            <el-option
              v-for="opt in DISPOSE_METHODS"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item :label="actionMode === 'return' ? '退回数量' : '处置数量'">
          <el-input-number
            v-model="actionForm.qty"
            :min="0.001"
            :precision="3"
            :step="1"
            controls-position="right"
            style="width: 200px"
          />
          <span v-if="actionMode === 'dispose'" class="muted" style="font-size: 12px; margin-left: 8px">
            不填＝处置全部待处置量
          </span>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="actionForm.remark" type="textarea" :rows="2" maxlength="255" />
        </el-form-item>
        <el-form-item v-if="actionHint" label=" ">
          <span class="muted" style="font-size: 12px">{{ actionHint }}</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="actionVisible = false">取消</el-button>
        <el-button type="primary" :loading="actionSubmitting" @click="submitAction">提交</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.detail__title {
  margin: 16px 0 8px;
  font-size: 14px;
  font-weight: 600;
}
.drawer__footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
