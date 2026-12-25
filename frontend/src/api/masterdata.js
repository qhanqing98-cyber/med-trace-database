import http from './http'

/**
 * 主数据接口：五个资源的结构完全一致（列表/详情/新建/修改/启停），
 * 所以用同一个工厂生成，避免五份重复代码各自长歪。
 *
 * 注意：没有删除接口。主数据被历史单据引用后不允许物理删除，只能停用。
 */
function resource(base) {
  return {
    list: (params) => http.get(base, { params }),
    detail: (id) => http.get(`${base}/${id}`),
    create: (data) => http.post(base, data),
    update: (id, data) => http.put(`${base}/${id}`, data),
    setStatus: (id, status) => http.patch(`${base}/${id}/status`, { status }),
  }
}

export const drugsApi = resource('/drugs')
export const suppliersApi = resource('/suppliers')
export const customersApi = resource('/customers')
export const warehousesApi = resource('/warehouses')
export const locationsApi = resource('/locations')

/** 下拉框用的全量字典：分页上限 200 足够课程设计的数据量 */
export async function loadOptions() {
  const query = { page: 1, page_size: 200, status: 1 }
  const [drugs, suppliers, customers, warehouses, locations] = await Promise.all([
    drugsApi.list(query),
    suppliersApi.list(query),
    customersApi.list(query),
    warehousesApi.list({ page: 1, page_size: 200 }),
    locationsApi.list({ page: 1, page_size: 200, status: 1 }),
  ])
  return {
    drugs: drugs.items,
    suppliers: suppliers.items,
    customers: customers.items,
    warehouses: warehouses.items,
    locations: locations.items,
  }
}
