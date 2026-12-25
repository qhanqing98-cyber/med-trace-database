<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { confirmDelivery, getDelivery, listDeliveries } from '../../api/sales'
import { fmtDateTime, fmtMoney, fmtQty, optionsOf } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 出库单：一张销售单可以开多次出库（分批发）。
 *
 * 出库单有且只有一个"真正记账"的时刻——确认出库：
 * 确认前是 DRAFT，只是写下了"拣哪条销售明细、从哪个库位、拣多少"，
 * 库存一点没动；确认后才扣库存、写流水、生成应收。
 * 所以页面上必须把"确认"做成二次确认，并明确告知不可撤销。
 */
const loading = ref(false)
const rows = ref([])
const total = ref(0)
const query = reactive({ page: 1, page_size: 20, keyword: '', status: null })

const DELIVERY_STATUS = optionsOf('delivery')

async function load() {
  loading.value = true
  try {
    const data = await listDeliveries({ ...query, status: query.status ?? undefined })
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

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref(null)

async function openDetail(row) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await getDelivery(row.id)
  } finally {
    detailLoading.value = false
  }
}

async function handleConfirm(row) {
  await ElMessageBox.confirm(
    `确认出库「${row.delivery_no}」后将扣库存、写流水并生成应收，且不能撤销。确定继续吗？`,
    '确认出库',
    { type: 'warning' },
  )
  await confirmDelivery(row.id)
  ElMessage.success('出库已确认')
  load()
  // 详情抽屉正开着同一张单时同步刷新，避免看到确认前的旧状态
  if (detailVisible.value && detail.value?.id === row.id) {
    detail.value = await getDelivery(row.id)
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <h2 class="page__title">出库单</h2>
    <p class="page__desc">
      出库单记录"哪条销售明细、从哪个库位、发了多少"；确认出库才真正扣库存并生成应收。
    </p>

    <div class="card">
      <div class="toolbar">
        <el-input
          v-model="query.keyword"
          placeholder="出库单号"
          clearable
          style="width: 220px"
          @keyup.enter="query.page = 1; load()"
          @clear="resetQuery"
        />
        <el-select v-model="query.status" placeholder="状态" clearable style="width: 140px" @change="query.page = 1; load()">
          <el-option v-for="opt in DELIVERY_STATUS" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
        <el-button type="primary" @click="query.page = 1; load()">
          <el-icon><Search /></el-icon>查询
        </el-button>
        <el-button @click="resetQuery">重置</el-button>
      </div>

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column prop="delivery_no" label="出库单号" width="180" fixed />
        <el-table-column label="销售单" width="120">
          <template #default="{ row }">#{{ row.so_id }}</template>
        </el-table-column>
        <el-table-column label="状态" width="110" align="center">
          <template #default="{ row }">
            <StatusTag type="delivery" :value="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="发货时间" width="180">
          <template #default="{ row }">{{ fmtDateTime(row.shipped_at) }}</template>
        </el-table-column>
        <el-table-column prop="remark" label="备注" min-width="160" show-overflow-tooltip />
        <el-table-column label="操作" width="170" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <el-button
              v-if="row.status === 'DRAFT'"
              text
              type="warning"
              size="small"
              @click="handleConfirm(row)"
            >
              确认出库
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

    <el-drawer v-model="detailVisible" title="出库单详情" size="720px" destroy-on-close>
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="出库单号">{{ detail.delivery_no }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <StatusTag type="delivery" :value="detail.status" />
            </el-descriptions-item>
            <el-descriptions-item label="销售单">#{{ detail.so_id }}</el-descriptions-item>
            <el-descriptions-item label="操作人">#{{ detail.operator_id }}</el-descriptions-item>
            <el-descriptions-item label="发货时间">{{ fmtDateTime(detail.shipped_at) }}</el-descriptions-item>
            <el-descriptions-item label="备注">{{ detail.remark || '-' }}</el-descriptions-item>
          </el-descriptions>

          <el-table :data="detail.items" border size="small" style="margin-top: 12px">
            <el-table-column label="销售明细" width="100" align="center">
              <template #default="{ row }">#{{ row.so_item_id }}</template>
            </el-table-column>
            <el-table-column label="批次" width="90" align="center">
              <template #default="{ row }">#{{ row.batch_id }}</template>
            </el-table-column>
            <el-table-column label="库位" width="100" align="center">
              <template #default="{ row }">#{{ row.location_id }}</template>
            </el-table-column>
            <el-table-column label="数量" width="110" align="right">
              <template #default="{ row }"><span class="num">{{ fmtQty(row.qty) }}</span></template>
            </el-table-column>
            <el-table-column label="成本单价" min-width="120" align="right">
              <template #default="{ row }"><span class="num">{{ fmtMoney(row.unit_cost) }}</span></template>
            </el-table-column>
          </el-table>

          <div class="muted" style="font-size: 12px; margin-top: 8px">
            成本单价是出库当刻从批次快照抄下来的，之后批次成本再变也不影响这张单。
          </div>
        </template>
      </div>
    </el-drawer>
  </div>
</template>
