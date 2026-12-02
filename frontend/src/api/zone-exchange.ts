/** 布置分区资料交换：复尺导入、更正、交付单领料、返工重配、批次材料单。 */
import { request } from './client'

export type ZoneSnapshot = {
  module: string
  zones: string[]
  files: UploadRecord[]
  measurements: MeasurementRecord[]
  delivery_slips: DeliverySlip[]
  inventory: InventoryItem[]
  issue_records: IssueRecord[]
  rework_orders: ReworkOrder[]
  stats: Record<string, number>
}

export type UploadRecord = {
  id: number
  type: 'file_upload'
  filename: string
  file_hash: string
  uploaded_by: string
  uploaded_on: string
  row_count: number
  duplicate_of: number | null
}

export type MeasurementRecord = {
  id: number
  batch_no: string
  zone: string
  item: string
  value: number
  unit: string
  value_cm: number
  measured_on: string
  source_file_id: number
  source_filename: string
  remark: string
  supersedes_id: number | null
  slip_id: number | null
}

export type DeliverySlip = {
  id: number
  slip_no: string
  batch_no: string
  zone: string
  item: string
  required_value: number
  required_unit: string
  required_cm: number
  measured_on: string
  source_filename: string
  status: string
  plan_qty: number
  supersedes_slip_id: number | null
  closed_reason: string
}

export type InventoryItem = {
  id: number
  part_no: string
  item: string
  zone: string
  grade: string
  spec_value: number
  spec_unit: string
  spec_cm: number
  available_qty: number
  status: string
}

export type IssueRecord = {
  id: number
  issue_no: string
  slip_id: number
  slip_no: string
  batch_no: string
  zone: string
  item: string
  inventory_id: number
  part_no: string
  grade: string
  issued_spec_value: number
  issued_spec_unit: string
  issued_spec_cm: number
  required_cm: number
  quantity: number
  mode: string
  cut_plan: string
  operator: string
  issued_on: string
}

export type ReworkOrder = {
  id: number
  rework_no: string
  issue_id: number
  issue_no: string
  slip_id: number
  slip_no: string
  effective_slip_no?: string
  zone: string
  item: string
  original_part_no: string
  original_spec: string
  action: string
  reason: string
  operator: string
  created_on: string
  status: string
  replacement_part_no: string
  replacement_spec: string
  quantity: number
}

export type ZoneResult = {
  ok: boolean
  message: string
  data?: Record<string, unknown> | null
}

async function post(path: string, payload: unknown): Promise<ZoneResult> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return (await response.json()) as ZoneResult
}

export async function loadZoneSnapshot(): Promise<ZoneSnapshot> {
  const response = await request('/api/zone_exchange/snapshot')
  if (!response.ok) throw new Error('布置分区资料交换数据读取失败')
  return (await response.json()) as ZoneSnapshot
}

export function importMeasurements(filename: string, content: string, uploadedBy: string) {
  return post('/api/zone_exchange/measurements/import', {
    filename,
    content,
    uploaded_by: uploadedBy,
  })
}

export function recordCorrection(payload: {
  zone: string
  item: string
  value: number
  unit: string
  measured_on: string
  reason: string
  operator: string
}) {
  return post('/api/zone_exchange/measurements/correction', payload)
}

export function issueMaterial(payload: {
  slip_id: number
  inventory_id: number
  quantity: number
  mode: '相符直领' | '现场锯短'
  operator: string
  cut_plan: string
}) {
  return post('/api/zone_exchange/issues', payload)
}

export function createRework(payload: {
  issue_id: number
  action: '返工锯改' | '调领重配'
  target_inventory_id: number | null
  reason: string
  operator: string
}) {
  return post('/api/zone_exchange/reworks', payload)
}

export function batchExportUrl(batchNo: string): string {
  return `/api/zone_exchange/batches/${encodeURIComponent(batchNo)}/export`
}

export async function downloadBatchMaterial(batchNo: string): Promise<void> {
  const response = await request(batchExportUrl(batchNo))
  if (!response.ok) throw new Error('批次材料单下载失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `zone_exchange_${batchNo}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}
