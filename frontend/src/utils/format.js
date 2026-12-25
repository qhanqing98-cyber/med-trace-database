/**
 * 展示层格式化与字典。
 *
 * 后端只给事实（状态码、原始金额），"叫什么、什么颜色"是前端的事：
 * 字典集中在这里，避免每个页面各写一套，出现"这个页面叫已提交、那个页面叫已审核"。
 */

/** 金额：保留 2 位并加千分位；用 Number 只为展示，计算一律在服务端 */
export function fmtMoney(value) {
  if (value === null || value === undefined || value === '') return '-'
  const num = Number(value)
  if (Number.isNaN(num)) return String(value)
  return num.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/** 数量：库存按 3 位小数展示，去掉无意义的尾零 */
export function fmtQty(value) {
  if (value === null || value === undefined || value === '') return '-'
  const num = Number(value)
  if (Number.isNaN(num)) return String(value)
  return num.toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: 3 })
}

export function fmtDate(value) {
  if (!value) return '-'
  return String(value).slice(0, 10)
}

export function fmtDateTime(value) {
  if (!value) return '-'
  return String(value).replace('T', ' ').slice(0, 19)
}

const DICTS = {
  purchase: {
    DRAFT: ['草稿', 'info'],
    SUBMITTED: ['已提交', 'warning'],
    PARTIAL: ['部分到货', 'warning'],
    RECEIVED: ['已到货', 'success'],
    CLOSED: ['已关闭', 'info'],
    CANCELLED: ['已取消', 'danger'],
  },
  sales: {
    NEW: ['草稿', 'info'],
    ALLOCATED: ['已分配', 'warning'],
    PARTIAL: ['部分发货', 'warning'],
    SHIPPED: ['已发货', 'success'],
    CLOSED: ['已关闭', 'info'],
    CANCELLED: ['已取消', 'danger'],
  },
  inbound: {
    DRAFT: ['草稿', 'info'],
    CONFIRMED: ['已入库', 'success'],
    CANCELLED: ['已取消', 'danger'],
  },
  delivery: {
    DRAFT: ['草稿', 'info'],
    CONFIRMED: ['已出库', 'success'],
    CANCELLED: ['已取消', 'danger'],
  },
  arrival: {
    PENDING: ['待验收', 'warning'],
    INSPECTED: ['已验收', 'success'],
    CANCELLED: ['已取消', 'danger'],
  },
  return: {
    PENDING_QC: ['待质检', 'warning'],
    PASSED: ['质检通过', 'success'],
    REJECTED: ['质检否决', 'danger'],
    CLOSED: ['已结案', 'info'],
  },
  recall: {
    INITIATED: ['已发起', 'warning'],
    NOTIFYING: ['通知中', 'warning'],
    RETURNING: ['退回中', 'warning'],
    CLOSED: ['已关闭', 'success'],
    CANCELLED: ['已取消', 'danger'],
  },
  receivable: {
    UNPAID: ['未收款', 'danger'],
    PARTIAL: ['部分收款', 'warning'],
    SETTLED: ['已结清', 'success'],
    CANCELLED: ['已作废', 'info'],
  },
  qc: {
    PASS: ['合格', 'success'],
    FAIL: ['不合格', 'danger'],
  },
  level: {
    LEVEL1: ['一级（严重）', 'danger'],
    LEVEL2: ['二级（较重）', 'warning'],
    LEVEL3: ['三级（一般）', 'info'],
  },
  settle: {
    CASH: ['现结', 'info'],
    CREDIT: ['账期', 'warning'],
  },
  wtype: {
    MAIN: ['主仓', 'success'],
    RETURN: ['退货仓', 'warning'],
    QUARANTINE: ['隔离仓', 'danger'],
  },
  method: {
    CASH: ['现金', 'info'],
    TRANSFER: ['转账', 'success'],
    CHECK: ['支票', 'warning'],
    OTHER: ['其他', 'info'],
  },
  dispose: {
    DESTROY: ['销毁', 'danger'],
    RETURN_SUPPLIER: ['退供应商', 'warning'],
    RELEASE: ['解除冻结', 'info'],
  },
  bizType: {
    PURCHASE_IN: ['采购入库', 'success'],
    SALE_OUT: ['销售出库', 'warning'],
    SALE_RETURN_IN: ['销售退回入库', 'info'],
    RECALL_RETURN_IN: ['召回退回入库', 'info'],
    RECALL_FREEZE: ['召回冻结', 'danger'],
    RECALL_DISPOSE: ['召回处置', 'danger'],
    RETURN_RELEASE: ['退货放行', 'success'],
    RETURN_ISOLATE: ['退货隔离', 'warning'],
    EXPIRE: ['过期冻结', 'danger'],
    ADJUST: ['库存调整', 'info'],
  },
  enable: {
    1: ['启用', 'success'],
    0: ['停用', 'info'],
  },
  prescription: {
    1: ['处方药', 'warning'],
    0: ['非处方药', 'info'],
  },
}

/** 取字典项：找不到就原样显示代码，避免页面出现空白 */
export function dictOf(type, value) {
  const hit = DICTS[type]?.[value]
  return hit ? { label: hit[0], tag: hit[1] } : { label: value ?? '-', tag: 'info' }
}

export function optionsOf(type) {
  return Object.entries(DICTS[type] || {}).map(([value, [label]]) => ({ value, label }))
}
