<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { drugsApi } from '../../api/masterdata'
import { fmtDateTime, dictOf } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 药品档案：主数据的标准页面模板。
 *
 * 这个页面的结构（查询条 → 表格 → 分页 → 弹窗表单 → 启停确认）后面
 * 供应商、客户、仓库都是同一套，照着它写即可保持一致。
 *
 * 两个业务细节：
 * 1. 包装换算必须包含"基本单位 = 1"，否则整箱无法折算成库存单位；
 * 2. 没有删除接口，只能停用——被历史单据引用过的档案不能消失。
 */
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
  generic_name: '',
  trade_name: '',
  spec: '',
  dosage_form: '',
  manufacturer: '',
  base_unit: '盒',
  storage_condition: '常温',
  is_prescription: 0,
  packs: [{ pack_unit: '盒', factor: 1, is_purchase_default: 1 }],
})

const rules = {
  code: [{ required: true, message: '请输入编码', trigger: 'blur' }],
  generic_name: [{ required: true, message: '请输入通用名', trigger: 'blur' }],
  spec: [{ required: true, message: '请输入规格', trigger: 'blur' }],
  dosage_form: [{ required: true, message: '请输入剂型', trigger: 'blur' }],
  manufacturer: [{ required: true, message: '请输入生产企业', trigger: 'blur' }],
  base_unit: [{ required: true, message: '请输入基本单位', trigger: 'blur' }],
}

async function load() {
  loading.value = true
  try {
    const data = await drugsApi.list({ ...query, status: query.status ?? undefined })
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
  Object.assign(form, {
    code: '',
    generic_name: '',
    trade_name: '',
    spec: '',
    dosage_form: '',
    manufacturer: '',
    base_unit: '盒',
    storage_condition: '常温',
    is_prescription: 0,
    packs: [{ pack_unit: '盒', factor: 1, is_purchase_default: 1 }],
  })
  dialogVisible.value = true
}

async function openEdit(row) {
  // 列表出参不含 packs（避免 N+1），编辑时必须再取一次详情
  const detail = await drugsApi.detail(row.id)
  editingId.value = detail.id
  Object.assign(form, {
    code: detail.code,
    generic_name: detail.generic_name,
    trade_name: detail.trade_name || '',
    spec: detail.spec,
    dosage_form: detail.dosage_form,
    manufacturer: detail.manufacturer,
    base_unit: detail.base_unit,
    storage_condition: detail.storage_condition,
    is_prescription: detail.is_prescription,
    packs: detail.packs.map((p) => ({
      pack_unit: p.pack_unit,
      factor: Number(p.factor),
      is_purchase_default: p.is_purchase_default,
    })),
  })
  dialogVisible.value = true
}

function addPack() {
  form.packs.push({ pack_unit: '', factor: 1, is_purchase_default: 0 })
}
function removePack(index) {
  form.packs.splice(index, 1)
}

async function submit() {
  await formRef.value.validate()
  const hasBase = form.packs.some((p) => p.pack_unit === form.base_unit && Number(p.factor) === 1)
  if (!hasBase) {
    ElMessage.warning(`包装列表必须包含基本单位「${form.base_unit}」且换算系数为 1`)
    return
  }
  submitting.value = true
  try {
    if (editingId.value) {
      // 修改时不传 code（编码被历史单据引用）；packs 传了就是整体替换
      const { code, ...rest } = form
      await drugsApi.update(editingId.value, rest)
      ElMessage.success('已保存')
    } else {
      await drugsApi.create({ ...form, packs: form.packs })
      ElMessage.success('已创建')
    }
    dialogVisible.value = false
    load()
  } finally {
    submitting.value = false
  }
}

async function toggleStatus(row) {
  const next = row.status === 1 ? 0 : 1
  await ElMessageBox.confirm(
    `确定要${next === 1 ? '启用' : '停用'}「${row.generic_name}」吗？停用后不能再下单，但历史单据不受影响。`,
    '提示',
    { type: 'warning' },
  )
  await drugsApi.setStatus(row.id, next)
  ElMessage.success('状态已更新')
  load()
}

onMounted(load)
</script>

<template>
  <div class="page">
    <h2 class="page__title">药品档案</h2>
    <p class="page__desc">
      药品是追溯的起点：编码唯一、基本单位决定库存计量口径、包装换算决定采购整箱如何折算成基本单位。
    </p>

    <div class="card">
      <div class="toolbar">
        <el-input
          v-model="query.keyword"
          placeholder="编码 / 通用名 / 商品名"
          clearable
          style="width: 220px"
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
          <el-icon><Plus /></el-icon>新增药品
        </el-button>
      </div>

      <el-table v-loading="loading" :data="rows" border stripe size="default">
        <el-table-column prop="code" label="编码" width="110" fixed />
        <el-table-column prop="generic_name" label="通用名" min-width="150" />
        <el-table-column prop="trade_name" label="商品名" min-width="130" />
        <el-table-column prop="spec" label="规格" min-width="140" />
        <el-table-column prop="dosage_form" label="剂型" width="100" />
        <el-table-column prop="manufacturer" label="生产企业" min-width="140" />
        <el-table-column prop="base_unit" label="基本单位" width="90" align="center" />
        <el-table-column label="处方药" width="100" align="center">
          <template #default="{ row }">
            <StatusTag type="prescription" :value="row.is_prescription" />
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <StatusTag type="enable" :value="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="170">
          <template #default="{ row }">{{ fmtDateTime(row.updated_at) }}</template>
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
    </div>

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑药品' : '新增药品'" width="760px" destroy-on-close>
      <el-form ref="formRef" :model="form" :rules="rules" label-width="92px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="编码" prop="code">
              <el-input v-model="form.code" :disabled="!!editingId" placeholder="如 D005" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="通用名" prop="generic_name">
              <el-input v-model="form.generic_name" placeholder="如 阿莫西林胶囊" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="商品名">
              <el-input v-model="form.trade_name" placeholder="选填" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="规格" prop="spec">
              <el-input v-model="form.spec" placeholder="如 0.25g*24粒/盒" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="剂型" prop="dosage_form">
              <el-input v-model="form.dosage_form" placeholder="如 胶囊剂" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="生产企业" prop="manufacturer">
              <el-input v-model="form.manufacturer" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="基本单位" prop="base_unit">
              <el-input v-model="form.base_unit" :disabled="!!editingId" placeholder="库存计量单位，如 盒" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="储存条件">
              <el-input v-model="form.storage_condition" placeholder="如 常温 / 阴凉" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="处方药">
              <el-switch v-model="form.is_prescription" :active-value="1" :inactive-value="0" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="包装换算">
          <div style="width: 100%">
            <el-table :data="form.packs" size="small" border>
              <el-table-column label="包装单位" min-width="140">
                <template #default="{ row }">
                  <el-input v-model="row.pack_unit" size="small" placeholder="盒 / 箱" />
                </template>
              </el-table-column>
              <el-table-column label="1 包装 = ? 基本单位" min-width="180">
                <template #default="{ row }">
                  <el-input-number v-model="row.factor" :min="0.001" :precision="3" size="small" controls-position="right" />
                </template>
              </el-table-column>
              <el-table-column label="采购默认" width="100" align="center">
                <template #default="{ row }">
                  <el-radio v-model="row.is_purchase_default" :value="1" size="small" @change="form.packs.forEach((p) => p !== row && (p.is_purchase_default = 0))">
                    <span />
                  </el-radio>
                </template>
              </el-table-column>
              <el-table-column label="" width="70">
                <template #default="{ $index }">
                  <el-button text type="danger" size="small" @click="removePack($index)">移除</el-button>
                </template>
              </el-table-column>
            </el-table>
            <el-button text type="primary" size="small" style="margin-top: 6px" @click="addPack">
              <el-icon><Plus /></el-icon>添加包装
            </el-button>
            <div class="muted" style="font-size: 12px">
              必须包含基本单位「{{ form.base_unit }}」且系数为 1；编辑时提交的包装列表会整体替换。
            </div>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
