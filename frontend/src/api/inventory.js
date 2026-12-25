import http from './http'

/** 库存台账：一行 = 一个批次 × 一个库位 */
export const listStock = (params) => http.get('/inventory/batches', { params })
/** 库存流水：只增不改，追溯与对账的依据 */
export const listLedger = (params) => http.get('/inventory/ledger', { params })
