<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { customersApi } from '../../api/masterdata'
import { fmtDateTime, optionsOf } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 客户档案：结构与药品、供应商档案一致（查询条 → 表格 → 分页 → 弹窗表单 → 启停确认）。
 *
 * 业务意义：销售订单的收货方，结算方式决定这笔销售是否立刻产生应收：
 * 现结不挂账，账期会在财务模块生成应收单。
 *
 * 编码 code 只在新增时可填：编码被历史销售单引用，改了等于让旧单据指向不明的客户。
 */
const SETTLE_OPTIONS = optionsOf('settle')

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
  contact: '',
  phone: '',
  address: '',
  settle_type: 'CREDIT',
})

// 只有编码和名称必填；结算方式有默认值（账期），保存时总会带上
const rules = {
  code: [{ required: true, message: '请输入客户编码', trigger: 'blur' }],
  name: [{ required: true, message: '请输入客户名称', trigger: 'blur' }],
  settle_type: [{ required: true, message: '请选择结算方式', trigger: 'change' }],
}

async function load() {
  loading.value = true
  try {
    const data = await customersApi.list({ ...query, status: query.status ?? undefined })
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
    name: '',
    contact: '',
    phone: '',
    address: '',
    settle_type: 'CREDIT',
  })
  dialogVisible.value = true
}

async function openEdit(row) {
  // 统一走详情接口回填，避免列表出参与详情出参将来分化时被动踩坑
  const detail = await customersApi.detail(row.id)
  editingId.value = detail.id
  Object.assign(form, {
    code: detail.code,
    name: detail.name,
    contact: detail.contact || '',
    phone: detail.phone || '',
    address: detail.address || '',
    settle_type: detail.settle_type || 'CREDIT',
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
      await customersApi.update(editingId.value, rest)
      ElMessage.success('已保存')
    } else {
      await customersApi.create({ ...form })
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
    `确定要${next === 1 ? '启用' : '停用'}客户「${row.name}」吗？停用后不能被新单据引用，历史单据不受影响。`,
    '提示',
    { type: 'warning' },
  )
  await customersApi.setStatus(row.id, next)
  ElMessage.success('状态已更新')
  load()
}

onMounted(load)
</script>

<template>
  <div class="page">
    <h2 class="page__title">客户档案</h2>
    <p class="page__desc">
      客户是销售业务的收货方：结算方式决定这笔销售是否挂应收（现结不挂账、账期生成应收单），编码唯一且不可修改。
    </p>

    <div class="card">
      <div class="toolbar">
        <el-input
          v-model="query.keyword"
          placeholder="编码 / 名称 / 联系人"
          clearable
          style="width: 220px"
          @keyup.enter="query.page = 1; load()"
          @clear="resetQuery"
        />
        <el-select v-model="query.status" placeholder="状态" clearable style="width: 120px" @change="query.page = 1; load()">
          <el-option label="合作中" :value="1" />
          <el-option label="停用" :value="0" />
        </el-select>
        <el-button type="primary" @click="query.page = 1; load()">
          <el-icon><Search /></el-icon>查询
        </el-button>
        <el-button @click="resetQuery">重置</el-button>
        <div class="toolbar__grow" />
        <el-button type="primary" @click="openCreate">
          <el-icon><Plus /></el-icon>新增客户
        </el-button>
      </div>

      <el-table v-loading="loading" :data="rows" border stripe size="default">
        <el-table-column prop="code" label="编码" width="120" fixed />
        <el-table-column prop="name" label="客户名称" min-width="180" />
        <el-table-column prop="contact" label="联系人" width="110" />
        <el-table-column prop="phone" label="联系电话" width="140" />
        <el-table-column prop="address" label="地址" min-width="200" />
        <el-table-column label="结算方式" width="100" align="center">
          <template #default="{ row }">
            <StatusTag type="settle" :value="row.settle_type" />
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <StatusTag type="enable" :value="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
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

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑客户' : '新增客户'" width="620px" destroy-on-close>
      <el-form ref="formRef" :model="form" :rules="rules" label-width="92px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="编码" prop="code">
              <el-input v-model="form.code" :disabled="!!editingId" placeholder="如 C001" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="名称" prop="name">
              <el-input v-model="form.name" placeholder="如 市第一人民医院" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="联系人">
              <el-input v-model="form.contact" placeholder="选填" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="联系电话">
              <el-input v-model="form.phone" placeholder="选填" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="结算方式" prop="settle_type">
              <el-select v-model="form.settle_type" style="width: 100%">
                <el-option v-for="item in SETTLE_OPTIONS" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="地址">
              <el-input v-model="form.address" placeholder="选填" />
            </el-form-item>
          </el-col>
        </el-row>
        <div class="muted" style="font-size: 12px; padding-left: 92px">
          编码创建后不可修改：历史销售单按编码追溯买方；结算方式影响是否生成应收单。
        </div>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
