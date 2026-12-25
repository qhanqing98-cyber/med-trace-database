<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { warehousesApi, locationsApi } from '../../api/masterdata'
import { optionsOf } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 仓库与库位：一个页面两个 Tab，因为库位必须挂在仓库下，分开做页面反而要多跳一次。
 *
 * 业务意义：仓库类型决定库存的可用性——主仓可正常购销，退货仓放待质检品，
 * 隔离仓放不合格/召回冻结品；库位是仓库内的细分货位，库存台账按"仓库 + 库位"记账。
 *
 * 两条不可变的规则：
 * 1. 仓库编码、库位所属仓库建档后不可修改（历史单据与库存都按它归属）；
 * 2. 没有删除接口，只能停用——被引用过的档案不能消失。
 */
const WTYPE_OPTIONS = optionsOf('wtype')

const activeTab = ref('warehouse')

// ===========================================================================
// Tab 1：仓库列表
// ===========================================================================
const loading = ref(false)
const rows = ref([])
const total = ref(0)
const query = reactive({ page: 1, page_size: 20, keyword: '', status: null })

const dialogVisible = ref(false)
const submitting = ref(false)
const formRef = ref()
const editingId = ref(null)
const form = reactive({
  code: '',
  name: '',
  wtype: 'MAIN',
})

const rules = {
  code: [{ required: true, message: '请输入仓库编码', trigger: 'blur' }],
  name: [{ required: true, message: '请输入仓库名称', trigger: 'blur' }],
  wtype: [{ required: true, message: '请选择仓库类型', trigger: 'change' }],
}

async function load() {
  loading.value = true
  try {
    const data = await warehousesApi.list({ ...query, status: query.status ?? undefined })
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

function openCreate() {
  editingId.value = null
  Object.assign(form, { code: '', name: '', wtype: 'MAIN' })
  dialogVisible.value = true
}

async function openEdit(row) {
  // 统一走详情接口回填，避免列表出参与详情出参将来分化时被动踩坑
  const detail = await warehousesApi.detail(row.id)
  editingId.value = detail.id
  Object.assign(form, {
    code: detail.code,
    name: detail.name,
    wtype: detail.wtype || 'MAIN',
  })
  dialogVisible.value = true
}

async function submit() {
  await formRef.value.validate()
  submitting.value = true
  try {
    if (editingId.value) {
      // 修改时不传 code（编码被历史单据引用）
      const { code, ...rest } = form
      await warehousesApi.update(editingId.value, rest)
      ElMessage.success('已保存')
    } else {
      await warehousesApi.create({ ...form })
      ElMessage.success('已创建')
    }
    dialogVisible.value = false
    load()
    // 仓库新增/改名后，Tab2 的仓库下拉与"所属仓库"列都要跟着更新
    loadWarehouseOptions()
  } finally {
    submitting.value = false
  }
}

async function toggleStatus(row) {
  const next = row.status === 1 ? 0 : 1
  await ElMessageBox.confirm(
    `确定要${next === 1 ? '启用' : '停用'}仓库「${row.name}」吗？停用后不能被新单据引用，历史单据不受影响。`,
    '提示',
    { type: 'warning' },
  )
  await warehousesApi.setStatus(row.id, next)
  ElMessage.success('状态已更新')
  load()
  loadWarehouseOptions()
}

// ===========================================================================
// Tab 2：库位列表（按仓库筛选）
// ===========================================================================
const warehouseOptions = ref([])
const warehouseId = ref(null) // 当前选中的仓库，null 表示全部
const locLoading = ref(false)
const locRows = ref([])
const locTotal = ref(0)
const locQuery = reactive({ page: 1, page_size: 20, keyword: '', status: null })

const locDialogVisible = ref(false)
const locSubmitting = ref(false)
const locFormRef = ref()
const locEditingId = ref(null)
const locForm = reactive({
  warehouse_id: null,
  code: '',
  name: '',
})

const locRules = {
  warehouse_id: [{ required: true, message: '请选择所属仓库', trigger: 'change' }],
  code: [{ required: true, message: '请输入库位码', trigger: 'blur' }],
  name: [{ required: true, message: '请输入库位名称', trigger: 'blur' }],
}

/** 仓库下拉：字典类数据一次取够（分页上限 200 足够课程设计量） */
let warehousePicked = false
async function loadWarehouseOptions() {
  const data = await warehousesApi.list({ page: 1, page_size: 200 })
  warehouseOptions.value = data.items
  // 首次进入默认选中第一个仓库，避免看到空表；之后用户手动选"全部"就不再覆盖
  if (!warehousePicked && data.items.length) {
    warehouseId.value = data.items[0].id
    warehousePicked = true
  }
}

async function loadLocations() {
  locLoading.value = true
  try {
    const data = await locationsApi.list({
      ...locQuery,
      warehouse_id: warehouseId.value || undefined,
      status: locQuery.status ?? undefined,
    })
    locRows.value = data.items
    locTotal.value = data.total
  } finally {
    locLoading.value = false
  }
}

function resetLocQuery() {
  locQuery.keyword = ''
  locQuery.status = null
  locQuery.page = 1
  loadLocations()
}

function warehouseName(id) {
  return warehouseOptions.value.find((w) => w.id === id)?.name || '-'
}

function openLocCreate() {
  locEditingId.value = null
  // 新增时默认落到当前筛选的仓库，少点一次下拉
  Object.assign(locForm, { warehouse_id: warehouseId.value || null, code: '', name: '' })
  locDialogVisible.value = true
}

async function openLocEdit(row) {
  const detail = await locationsApi.detail(row.id)
  locEditingId.value = detail.id
  Object.assign(locForm, {
    warehouse_id: detail.warehouse_id,
    code: detail.code,
    name: detail.name,
  })
  locDialogVisible.value = true
}

async function submitLocation() {
  await locFormRef.value.validate()
  locSubmitting.value = true
  try {
    if (locEditingId.value) {
      // 修改时不传 warehouse_id：库位换仓库等于搬库存，必须走调拨而不是改档案
      await locationsApi.update(locEditingId.value, { code: locForm.code, name: locForm.name })
      ElMessage.success('已保存')
    } else {
      await locationsApi.create({ ...locForm })
      ElMessage.success('已创建')
    }
    locDialogVisible.value = false
    loadLocations()
  } finally {
    locSubmitting.value = false
  }
}

async function toggleLocStatus(row) {
  const next = row.status === 1 ? 0 : 1
  await ElMessageBox.confirm(
    `确定要${next === 1 ? '启用' : '停用'}库位「${row.code} ${row.name}」吗？停用后不能被新单据引用，历史单据不受影响。`,
    '提示',
    { type: 'warning' },
  )
  await locationsApi.setStatus(row.id, next)
  ElMessage.success('状态已更新')
  loadLocations()
}

onMounted(async () => {
  load()
  await loadWarehouseOptions()
  loadLocations()
})
</script>

<template>
  <div class="page">
    <h2 class="page__title">仓库与库位</h2>
    <p class="page__desc">
      仓库类型决定库存是否可用于购销（主仓 / 退货仓 / 隔离仓），库位是仓库内的货位细分，库存台账按"仓库 + 库位"记账。
    </p>

    <div class="card">
      <el-tabs v-model="activeTab">
        <!-- ---------------- Tab 1：仓库 ---------------- -->
        <el-tab-pane label="仓库列表" name="warehouse">
          <div class="toolbar">
            <el-input
              v-model="query.keyword"
              placeholder="编码 / 名称"
              clearable
              style="width: 200px"
              @keyup.enter="query.page = 1; load()"
              @clear="resetQuery"
            />
            <el-select v-model="query.status" placeholder="状态" clearable style="width: 120px" @change="query.page = 1; load()">
              <el-option label="启用" :value="1" />
              <el-option label="停用" :value="0" />
            </el-select>
            <el-button type="primary" @click="query.page = 1; load()">
              <el-icon><Search /></el-icon>查询
            </el-button>
            <el-button @click="resetQuery">重置</el-button>
            <div class="toolbar__grow" />
            <el-button type="primary" @click="openCreate">
              <el-icon><Plus /></el-icon>新增仓库
            </el-button>
          </div>

          <el-table v-loading="loading" :data="rows" border stripe size="default">
            <el-table-column prop="code" label="编码" width="120" fixed />
            <el-table-column prop="name" label="仓库名称" min-width="200" />
            <el-table-column label="仓库类型" width="120" align="center">
              <template #default="{ row }">
                <StatusTag type="wtype" :value="row.wtype" />
              </template>
            </el-table-column>
            <el-table-column label="状态" width="90" align="center">
              <template #default="{ row }">
                <StatusTag type="enable" :value="row.status" />
              </template>
            </el-table-column>
            <el-table-column label="操作" width="150" fixed="right">
              <template #default="{ row }">
                <el-button text type="primary" size="small" @click="openEdit(row)">编辑</el-button>
                <el-button text :type="row.status === 1 ? 'danger' : 'success'" size="small" @click="toggleStatus(row)">
                  {{ row.status === 1 ? '停用' : '启用' }}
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
        </el-tab-pane>

        <!-- ---------------- Tab 2：库位 ---------------- -->
        <el-tab-pane label="库位列表" name="location">
          <div class="toolbar">
            <el-select
              v-model="warehouseId"
              placeholder="全部仓库"
              clearable
              style="width: 180px"
              @change="locQuery.page = 1; loadLocations()"
            >
              <el-option v-for="w in warehouseOptions" :key="w.id" :label="`${w.code} ${w.name}`" :value="w.id" />
            </el-select>
            <el-input
              v-model="locQuery.keyword"
              placeholder="库位码 / 名称"
              clearable
              style="width: 180px"
              @keyup.enter="locQuery.page = 1; loadLocations()"
              @clear="resetLocQuery"
            />
            <el-select
              v-model="locQuery.status"
              placeholder="状态"
              clearable
              style="width: 120px"
              @change="locQuery.page = 1; loadLocations()"
            >
              <el-option label="启用" :value="1" />
              <el-option label="停用" :value="0" />
            </el-select>
            <el-button type="primary" @click="locQuery.page = 1; loadLocations()">
              <el-icon><Search /></el-icon>查询
            </el-button>
            <el-button @click="resetLocQuery">重置</el-button>
            <div class="toolbar__grow" />
            <el-button type="primary" @click="openLocCreate">
              <el-icon><Plus /></el-icon>新增库位
            </el-button>
          </div>

          <el-table v-loading="locLoading" :data="locRows" border stripe size="default">
            <el-table-column prop="code" label="库位码" width="140" fixed />
            <el-table-column prop="name" label="库位名称" min-width="180" />
            <el-table-column label="所属仓库" min-width="180">
              <template #default="{ row }">{{ warehouseName(row.warehouse_id) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="90" align="center">
              <template #default="{ row }">
                <StatusTag type="enable" :value="row.status" />
              </template>
            </el-table-column>
            <el-table-column label="操作" width="150" fixed="right">
              <template #default="{ row }">
                <el-button text type="primary" size="small" @click="openLocEdit(row)">编辑</el-button>
                <el-button text :type="row.status === 1 ? 'danger' : 'success'" size="small" @click="toggleLocStatus(row)">
                  {{ row.status === 1 ? '停用' : '启用' }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>

          <div class="pager">
            <el-pagination
              v-model:current-page="locQuery.page"
              v-model:page-size="locQuery.page_size"
              :total="locTotal"
              :page-sizes="[10, 20, 50, 100]"
              layout="total, sizes, prev, pager, next"
              @current-change="loadLocations"
              @size-change="locQuery.page = 1; loadLocations()"
            />
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑仓库' : '新增仓库'" width="560px" destroy-on-close>
      <el-form ref="formRef" :model="form" :rules="rules" label-width="92px">
        <el-form-item label="编码" prop="code">
          <el-input v-model="form.code" :disabled="!!editingId" placeholder="如 WH01" />
        </el-form-item>
        <el-form-item label="名称" prop="name">
          <el-input v-model="form.name" placeholder="如 中心主仓" />
        </el-form-item>
        <el-form-item label="仓库类型" prop="wtype">
          <el-select v-model="form.wtype" style="width: 100%">
            <el-option v-for="item in WTYPE_OPTIONS" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <div class="muted" style="font-size: 12px; padding-left: 92px">
          主仓用于正常购销；退货仓放待质检品，隔离仓放不合格与召回冻结品。编码创建后不可修改。
        </div>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="locDialogVisible" :title="locEditingId ? '编辑库位' : '新增库位'" width="520px" destroy-on-close>
      <el-form ref="locFormRef" :model="locForm" :rules="locRules" label-width="92px">
        <el-form-item label="所属仓库" prop="warehouse_id">
          <el-select v-model="locForm.warehouse_id" :disabled="!!locEditingId" placeholder="请选择仓库" style="width: 100%">
            <el-option v-for="w in warehouseOptions" :key="w.id" :label="`${w.code} ${w.name}`" :value="w.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="库位码" prop="code">
          <el-input v-model="locForm.code" placeholder="如 A-01-01（同一仓库内唯一）" />
        </el-form-item>
        <el-form-item label="库位名称" prop="name">
          <el-input v-model="locForm.name" placeholder="如 A 区一排一号" />
        </el-form-item>
        <div v-if="locEditingId" class="muted" style="font-size: 12px; padding-left: 92px">
          所属仓库不可修改：换仓库等于搬运库存，应走调拨而不是改档案。
        </div>
      </el-form>
      <template #footer>
        <el-button @click="locDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="locSubmitting" @click="submitLocation">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
