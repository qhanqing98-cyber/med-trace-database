<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { batchTrace } from '../../api/report'
import { fmtDate, fmtDateTime, fmtQty } from '../../utils/format'
import StatusTag from '../../components/StatusTag.vue'

/**
 * 批次全链路追溯。
 *
 * 口径来源：后端 /reports/trace/batch/{id}，四段数据各自直查业务表，不做任何推导：
 * - batch：来自 v_batch_stock（账面量 / 可售量 / 冻结量都是 inventory 的实时汇总）；
 * - stock：inventory 按库位展开，只留 qty_on_hand > 0 的库位；
 * - events：入库单 / 出库单 / 退货单 / 召回单四类单据，按"日期 + 环节"排序。
 *   为什么不纯按时间？入库时间来自应用进程，退货/召回时间来自数据库默认值，
 *   两端时钟有亚秒差时会把"先卖后退"排反；一天内的环节先后在业务上是确定的，
 *   所以先比日期，再按 入库 → 销售 → 退货 → 召回 兜底，最后才比具体时间；
 * - ledger：stock_ledger 全量流水，是上面所有单据在库存上的最终结果。
 */
const loading = ref(false)
const batchId = ref(1)
const detail = ref(null)

/** 批次状态字典：与 batch.status 的取值集合一一对应 */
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

/** 时间轴节点配色：入库绿、销售蓝、退货橙、召回红 */
const STAGE_STYLE = {
  入库: { type: 'success', tag: 'success' },
  销售: { type: 'primary', tag: 'info' },
  退货: { type: 'warning', tag: 'warning' },
  召回: { type: 'danger', tag: 'danger' },
}

function stageType(stage) {
  return STAGE_STYLE[stage]?.type || 'info'
}
function stageTag(stage) {
  return STAGE_STYLE[stage]?.tag || 'info'
}

/** 每个环节的单据状态码落在不同字典里，按环节取对应字典，避免状态被翻译错 */
const STAGE_DICT = { 入库: 'inbound', 销售: 'delivery', 退货: 'return', 召回: 'recall' }

function stageDict(stage) {
  return STAGE_DICT[stage] || 'inbound'
}

/** 流水方向：1 增加 / -1 减少 / 0 冻结（冻结不改净额，只改可售量） */
function directionText(direction) {
  const value = Number(direction)
  if (value > 0) return '增加'
  if (value < 0) return '减少'
  return '冻结'
}

function directionTag(direction) {
  const value = Number(direction)
  if (value > 0) return 'success'
  if (value < 0) return 'warning'
  return 'info'
}

async function load() {
  const id = Number(batchId.value)
  if (!Number.isInteger(id) || id <= 0) {
    ElMessage.warning('请输入正整数批次 ID')
    return
  }
  loading.value = true
  try {
    detail.value = await batchTrace(id)
  } catch {
    // 批次不存在时清空上一批的结果，避免把旧数据当成本批次的追溯链
    detail.value = null
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <h2 class="page__title">批次追溯</h2>
    <p class="page__desc">
      一屏回答"这批货从哪来、卖给了谁、退回来多少、有没有被召回、现在还剩多少"。
      时间轴按日期 + 环节（入库 → 销售 → 退货 → 召回）排序，下方流水是所有这些单据在库存上的最终结果。
    </p>

    <div class="card">
      <div class="toolbar">
        <span class="muted">批次 ID</span>
        <el-input-number v-model="batchId" :min="1" :precision="0" :controls="false" style="width: 120px" />
        <el-button type="primary" @click="load">
          <el-icon><Search /></el-icon>查询
        </el-button>
      </div>

      <div v-loading="loading">
        <el-empty v-if="!detail" description="请输入批次 ID 查询该批次的完整追溯链" :image-size="80" />

        <el-descriptions v-else :column="4" border size="small">
          <el-descriptions-item label="批号">{{ detail.batch.batch_no }}</el-descriptions-item>
          <el-descriptions-item label="药品编码">{{ detail.batch.drug_code }}</el-descriptions-item>
          <el-descriptions-item label="通用名">{{ detail.batch.generic_name }}</el-descriptions-item>
          <el-descriptions-item label="规格">{{ detail.batch.spec }}</el-descriptions-item>
          <el-descriptions-item label="有效期至">{{ fmtDate(detail.batch.expiry_date) }}</el-descriptions-item>
          <el-descriptions-item label="剩余天数">
            <span :style="{ color: detail.batch.days_left < 0 ? '#dc2626' : detail.batch.days_left <= 90 ? '#d97706' : 'inherit' }">
              {{ detail.batch.days_left }} 天
            </span>
          </el-descriptions-item>
          <el-descriptions-item label="批次状态">
            <el-tag :type="batchStatusOf(detail.batch.batch_status).tag" size="small" disable-transitions>
              {{ batchStatusOf(detail.batch.batch_status).label }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="供应商">{{ detail.batch.supplier_name || '-' }}</el-descriptions-item>
          <el-descriptions-item label="账面量">
            <span class="num">{{ fmtQty(detail.batch.qty_on_hand) }}</span> {{ detail.batch.base_unit }}
          </el-descriptions-item>
          <el-descriptions-item label="可售量">
            <span class="num">{{ fmtQty(detail.batch.qty_available) }}</span> {{ detail.batch.base_unit }}
          </el-descriptions-item>
          <el-descriptions-item label="冻结量">
            <span class="num">{{ fmtQty(detail.batch.qty_frozen) }}</span> {{ detail.batch.base_unit }}
          </el-descriptions-item>
        </el-descriptions>
      </div>
    </div>

    <div v-if="detail" class="card" style="margin-top: 14px">
      <div class="section-title">全链路时间轴</div>
      <el-empty v-if="!detail.events.length" description="该批次暂无单据记录" :image-size="70" />
      <el-timeline v-else>
        <el-timeline-item
          v-for="(event, index) in detail.events"
          :key="`${event.stage}-${event.doc_no}-${index}`"
          :type="stageType(event.stage)"
          :timestamp="fmtDateTime(event.occurred_at)"
          placement="top"
        >
          <div class="event">
            <div class="event__head">
              <el-tag :type="stageTag(event.stage)" size="small" disable-transitions>{{ event.stage }}</el-tag>
              <b>{{ event.doc_no }}</b>
              <StatusTag :type="stageDict(event.stage)" :value="event.status" />
            </div>
            <div class="event__meta muted">
              <span>{{ event.party || '-' }}</span>
              <span v-if="event.qty !== null && event.qty !== undefined">
                数量 {{ fmtQty(event.qty) }} {{ detail.batch.base_unit }}
              </span>
            </div>
          </div>
        </el-timeline-item>
      </el-timeline>
      <p class="muted note">
        排序口径：追溯按日期 + 环节（入库 → 销售 → 退货 → 召回）排序，同一天内先看环节先后，再看具体时间。
        这样即使两端时钟有亚秒差，也不会把"先卖后退"排成"先退后卖"。
      </p>
    </div>

    <div v-if="detail" class="card" style="margin-top: 14px">
      <div class="section-title">库位分布</div>
      <el-empty v-if="!detail.stock.length" description="该批次已无库存" :image-size="70" />
      <el-table v-else :data="detail.stock" border stripe size="small">
        <el-table-column prop="location_code" label="库位编码" width="130" />
        <el-table-column prop="warehouse_name" label="仓库" min-width="150" />
        <el-table-column prop="qty_on_hand" label="账面量" width="130" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.qty_on_hand) }}</template>
        </el-table-column>
        <el-table-column prop="qty_available" label="可售量" width="130" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.qty_available) }}</template>
        </el-table-column>
        <el-table-column prop="qty_frozen" label="冻结量" width="130" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.qty_frozen) }}</template>
        </el-table-column>
      </el-table>
    </div>

    <div v-if="detail" class="card" style="margin-top: 14px">
      <div class="section-title">库存流水</div>
      <el-empty v-if="!detail.ledger.length" description="该批次暂无库存流水" :image-size="70" />
      <el-table v-else :data="detail.ledger" border stripe size="small">
        <el-table-column prop="ledger_no" label="流水号" min-width="150" />
        <el-table-column prop="biz_type" label="业务类型" width="130">
          <template #default="{ row }">
            <StatusTag type="bizType" :value="row.biz_type" />
          </template>
        </el-table-column>
        <el-table-column prop="biz_no" label="业务单号" min-width="150" />
        <el-table-column label="方向" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="directionTag(row.direction)" size="small" disable-transitions>
              {{ directionText(row.direction) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="change_qty" label="变动数量" width="120" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.change_qty) }}</template>
        </el-table-column>
        <el-table-column prop="balance_after" label="变动后余额" width="130" align="right" class-name="num">
          <template #default="{ row }">{{ fmtQty(row.balance_after) }}</template>
        </el-table-column>
        <el-table-column prop="location_code" label="库位" width="120" />
        <el-table-column label="发生时间" width="170">
          <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
        </el-table-column>
      </el-table>
      <p class="muted note">
        流水是库存的唯一账本：账面量 = 流水净额（direction × change_qty）逐笔累加，
        冻结方向（0）只改可售量，不改净额。
      </p>
    </div>
  </div>
</template>

<style scoped>
.section-title {
  font-weight: 600;
  margin-bottom: 12px;
}
.event__head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}
.event__meta {
  display: flex;
  gap: 16px;
  margin-top: 4px;
  font-size: 12px;
}
.note {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.7;
}
</style>
