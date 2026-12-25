<script setup>
import { computed, onMounted, ref } from 'vue'
import { quality } from '../../api/report'
import { fmtDateTime, fmtQty } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 质量看板。
 *
 * 口径来源：后端 /reports/quality，五张清单全部走 11_views.sql 定义的视图，
 * 与库存页、退货页、召回页看到的是同一份数据：
 * - 临期 = v_expiring_batch（NORMAL、90 天内到期、仍有库存），按剩余天数升序；
 * - 过期 = v_batch_stock 中 batch_status = EXPIRED 且库存 > 0；
 * - 冻结 = v_batch_stock 中 qty_frozen > 0（召回冻结 / 待检隔离 / 过期冻结）；
 * - 召回中 = recall 表里状态未关闭的单据；
 * - 待检退货 = sales_return 中 status = PENDING_QC 的单据。
 * summary.ledger_mismatch_cnt 是对账结果：inventory 账面量与 stock_ledger 净额
 * 逐行比对后不平的 (批次, 库位) 行数，健康时必须是 0，否则报表全部不可信。
 */
const loading = ref(false)
const data = ref(null)
const activeTab = ref('expiring')

/** 批次状态字典：后端 batch.status 的取值集合，页面只做中文与颜色映射 */
const BATCH_STATUS = {
  NORMAL: ['正常', 'success'],
  QUARANTINE: ['待检隔离', 'warning'],
  EXPIRED: ['已过期', 'danger'],
  RECALLED: ['已召回', 'danger'],
  DISPOSED: ['已处置', 'info'],
}

function batchStatusOf(value) {
  const hit = BATCH_STATUS[value]
  return hit ? { label: hit[0], tag: hit[1] } : { label: value || '-', tag: 'info' }
}

const summary = computed(() => data.value?.summary || {})
const expiring = computed(() => data.value?.expiring || [])
const expired = computed(() => data.value?.expired || [])
const frozen = computed(() => data.value?.frozen || [])
const recalls = computed(() => data.value?.recalls || [])
const pendingReturns = computed(() => data.value?.pending_returns || [])

const mismatch = computed(() => Number(summary.value.ledger_mismatch_cnt ?? 0))

const cards = computed(() => {
  const s = summary.value
  return [
    { label: '临期批次', value: s.expiring_cnt ?? '-', hint: '90 天内到期且有库存', color: '#d97706' },
    { label: '过期批次', value: s.expired_cnt ?? '-', hint: '已过有效期仍占库存', color: '#dc2626' },
    { label: '冻结库存', value: s.frozen_cnt ?? '-', hint: '召回/隔离/过期，不可售', color: '#7c3aed' },
    { label: '召回进行中', value: s.active_recall_cnt ?? '-', hint: '状态未关闭的召回单', color: '#b91c1c' },
    { label: '待检退货', value: s.pending_return_cnt ?? '-', hint: '质检结论未出的退货', color: '#0e7490' },
  ]
})

async function load() {
  loading.value = true
  try {
    data.value = await quality()
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <h2 class="page__title">质量看板</h2>
    <p class="page__desc">
      把"今天必须处理的质量风险"放在一屏：临期、过期、冻结、召回、待检退货。
      所有清单与库存页、退货页、召回页同源（视图直读），不存在两套算法。
    </p>

    <div class="card" v-loading="loading">
      <div class="cards">
        <div v-for="card in cards" :key="card.label" class="stat">
          <div class="stat__label">{{ card.label }}</div>
          <div class="stat__value num" :style="{ color: card.color }">{{ card.value }}</div>
          <div class="stat__hint">{{ card.hint }}</div>
        </div>
      </div>

      <el-alert
        v-if="data"
        :type="mismatch === 0 ? 'success' : 'danger'"
        :closable="false"
        show-icon
        :title="mismatch === 0 ? '库存与流水逐行对平' : `对账差异 ${mismatch} 行：账面量与库存流水净额不一致`"
        :description="`账面总库存 ${fmtQty(summary.total_on_hand)}；对账口径为 inventory.qty_on_hand 与 stock_ledger 的 direction × change_qty 逐 (批次, 库位) 比对。`"
      />

      <el-tabs v-model="activeTab" class="tabs">
        <el-tab-pane :label="`临期批次 (${expiring.length})`" name="expiring">
          <el-empty v-if="!expiring.length" description="暂无临期批次" :image-size="70" />
          <el-table v-else :data="expiring" border stripe size="small">
            <el-table-column prop="batch_no" label="批号" min-width="130" />
            <el-table-column prop="generic_name" label="药品" min-width="150" />
            <el-table-column prop="spec" label="规格" min-width="140" />
            <el-table-column prop="days_left" label="剩余天数" width="110" align="right" class-name="num">
              <template #default="{ row }">
                <span style="color: #d97706">{{ row.days_left }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="qty_on_hand" label="账面量" width="120" align="right" class-name="num">
              <template #default="{ row }">{{ fmtQty(row.qty_on_hand) }}</template>
            </el-table-column>
            <el-table-column prop="qty_available" label="可售量" width="120" align="right" class-name="num">
              <template #default="{ row }">{{ fmtQty(row.qty_available) }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane :label="`过期批次 (${expired.length})`" name="expired">
          <el-empty v-if="!expired.length" description="暂无过期库存" :image-size="70" />
          <el-table v-else :data="expired" border stripe size="small">
            <el-table-column prop="batch_no" label="批号" min-width="130" />
            <el-table-column prop="generic_name" label="药品" min-width="150" />
            <el-table-column prop="days_left" label="剩余天数" width="110" align="right" class-name="num">
              <template #default="{ row }">
                <span style="color: #dc2626">{{ row.days_left }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="qty_on_hand" label="账面量" width="120" align="right" class-name="num">
              <template #default="{ row }">{{ fmtQty(row.qty_on_hand) }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane :label="`冻结清单 (${frozen.length})`" name="frozen">
          <el-empty v-if="!frozen.length" description="暂无冻结库存" :image-size="70" />
          <el-table v-else :data="frozen" border stripe size="small">
            <el-table-column prop="batch_no" label="批号" min-width="130" />
            <el-table-column prop="generic_name" label="药品" min-width="150" />
            <el-table-column label="批次状态" width="120">
              <template #default="{ row }">
                <el-tag :type="batchStatusOf(row.batch_status).tag" size="small" disable-transitions>
                  {{ batchStatusOf(row.batch_status).label }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="qty_frozen" label="冻结量" width="120" align="right" class-name="num">
              <template #default="{ row }">{{ fmtQty(row.qty_frozen) }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane :label="`进行中召回 (${recalls.length})`" name="recalls">
          <el-empty v-if="!recalls.length" description="暂无进行中的召回" :image-size="70" />
          <el-table v-else :data="recalls" border stripe size="small">
            <el-table-column prop="recall_no" label="召回单号" min-width="140" />
            <el-table-column prop="batch_no" label="批号" min-width="130" />
            <el-table-column prop="generic_name" label="药品" min-width="150" />
            <el-table-column label="级别" width="130">
              <template #default="{ row }">
                <StatusTag type="level" :value="row.level" />
              </template>
            </el-table-column>
            <el-table-column label="状态" width="110">
              <template #default="{ row }">
                <StatusTag type="recall" :value="row.status" />
              </template>
            </el-table-column>
            <el-table-column label="发起时间" width="170">
              <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane :label="`待检退货 (${pendingReturns.length})`" name="pending">
          <el-empty v-if="!pendingReturns.length" description="暂无待质检退货" :image-size="70" />
          <el-table v-else :data="pendingReturns" border stripe size="small">
            <el-table-column prop="return_no" label="退货单号" min-width="140" />
            <el-table-column prop="batch_no" label="批号" min-width="130" />
            <el-table-column prop="generic_name" label="药品" min-width="150" />
            <el-table-column prop="qty" label="退货数量" width="110" align="right" class-name="num">
              <template #default="{ row }">{{ fmtQty(row.qty) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="110">
              <template #default>
                <!-- 该清单的取数口径固定为 PENDING_QC，所以状态列直接展示字典里的"待质检" -->
                <StatusTag type="return" value="PENDING_QC" />
              </template>
            </el-table-column>
            <el-table-column label="申请时间" width="170">
              <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<style scoped>
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}
.stat {
  padding: 12px 14px;
  border: 1px solid #f0f2f5;
  border-radius: 8px;
}
.stat__label {
  color: var(--med-muted);
  font-size: 13px;
}
.stat__value {
  font-size: 26px;
  font-weight: 700;
  margin: 6px 0 2px;
}
.stat__hint {
  color: var(--med-muted);
  font-size: 12px;
}
.tabs {
  margin-top: 14px;
}
</style>
