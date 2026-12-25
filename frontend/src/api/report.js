import http from './http'

/** 收发存：期初 + 入 − 出 + 调 = 期末，期末合计必须等于库存账面合计 */
export const stockFlow = (params) => http.get('/reports/stock-flow', { params })
/** 购销与毛利：销售、退货、采购三块按药品合并 */
export const turnover = (params) => http.get('/reports/turnover', { params })
/** 质量看板：临期/过期/冻结/召回/待检退货 + 对账差异 */
export const quality = () => http.get('/reports/quality')
/** 批次全链路追溯：入库 → 销售 → 退货 → 召回 + 全量流水 */
export const batchTrace = (batchId) => http.get(`/reports/trace/batch/${batchId}`)
export const receivables = () => http.get('/reports/receivables')
