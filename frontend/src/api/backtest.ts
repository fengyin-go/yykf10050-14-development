/** 候选分类器批量回测接口封装：整组回测、单项续做、对账差异清单、模型验收与评估回查。 */
import { request } from './client'

export type Grade = '低' | '中' | '高'

export type BtSample = {
  id: number
  样本编号: string
  合同编号: string
  合同id: number
  评估编号: string
  评估id: number
  条款原文: string
  复核标签: Grade | string
  原始等级: Grade | string
  采用来源: string
  复核人?: string
  附注?: string
}

export type BtModel = {
  id: number
  模型代码: string
  模型名称: string
  模型版本: string
  引擎类型: string
  准确率值: string
  说明: string
  status: string
}

export type BtContract = {
  id: number
  合同编号: string
  合同名称: string
  签约主体: string
  status: string
  材料状态: string
  材料版本: number
  材料失效原因?: string | null
  材料更正说明?: string
  材料记录?: { time: string; action: string; note: string; version?: number }[]
}

export type BtEvaluation = {
  id: number
  评估编号: string
  合同编号: string
  风险等级: string
  采用状态: string
  来源模型: string
  发布版本: string
}

export type BtItem = {
  id: number
  item_key: string
  run_id: number
  sample_id: number
  sample_code: string
  contract_id: number
  contract_code: string
  evaluation_id: number
  evaluation_no: string
  model_id: number
  model_code: string
  model_name: string
  model_version: string
  source_text: string
  label_grade: string
  original_grade: string
  evaluation_grade?: string
  original_source: string
  material_status: string
  candidate_grade: string | null
  candidate_label?: string | null
  confidence?: number | null
  basis_text?: string
  label_match?: boolean | null
  diff_type: '一致' | '升级' | '降级' | null
  status: '成功' | '失败' | '已排除' | string
  excluded: boolean
  exclude_reason: string | null
  fail_reason: { code: string; message: string } | null
  exit_reason: string | null
  retry_count: number
  retries: { time: string; action: string; status: string; exit_reason?: string | null }[]
}

export type BtStats = {
  total: number
  success: number
  failed: number
  excluded: number
  consistent: number
  upgraded: number
  downgraded: number
  countable: number
}

export type BtRunSummary = {
  overall: BtStats
  by_model: (BtStats & { model_id: number; model_code: string; model_name: string })[]
}

export type BtRun = {
  id: number
  回测编号: string
  名称: string
  status: string
  进度: string
  created_at: string
  creator: string
  sample_ids: number[]
  sample_codes: string[]
  model_ids: number[]
  model_codes: string[]
  models: { id: number; 模型代码: string; 模型名称: string; 模型版本: string }[]
  items: BtItem[]
  summary: BtRunSummary
  口径说明: string
  updated_at?: string
}

export type BtReconciliation = {
  ok: boolean
  run_id: number
  run_no: string
  model: { id: number; 模型代码: string; 模型名称: string; 模型版本: string }
  generated_at: string
  items: BtItem[]
  difference_items: BtItem[]
  stats: BtStats
  material_invalid_contracts: { 合同编号: string; 样本编号: string; 材料状态: string }[]
  regenerate_required: boolean
  notice: string
}

export type BtDiffList = {
  id: number
  清单编号: string
  status: string
  run_id: number
  run_no: string
  model_id: number
  model_code: string
  model_name: string
  created_at: string
  stats: BtStats
  regenerate_required: boolean
  notice: string
  items: BtItem[]
  acceptance_id: number | null
}

export type BtAcceptance = {
  id: number
  验收编号: string
  accepted_at: string
  model_code: string
  model_name: string
  diff_list_id: number
  diff_list_no: string
  run_id: number
  stats: BtStats
  regenerate_required: boolean
  notice: string
  conclusion: string
  online_grade_unchanged: boolean
  grade_trace: {
    sample_code: string
    contract_code: string
    evaluation_no: string
    adopted_grade: string
    current_online_grade: string
    grade_unchanged: boolean
    source: string
    diff_type: string | null
    status: string
  }[]
}

export type BtSampleList = {
  id: number
  清单编号: string
  generated_at: string
  total: number
  usable_count: number
  excluded_count: number
  samples: (BtSample & { 材料状态: string; 可核对: boolean })[]
  excluded: { 样本编号: string; 合同编号: string; 复核标签: string; 原始等级: string; 材料状态: string; 排除原因: string }[]
  notice: string
}

export type BtCatalog = {
  ok: boolean
  samples: BtSample[]
  models: BtModel[]
  contracts: BtContract[]
  evaluations: BtEvaluation[]
  candidate_risk_models: { id: number; 模型代码: string; 模型版本: string; 验收状态: string }[]
  level_scale: string
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return (await response.json()) as T
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

export function fetchCatalog(): Promise<BtCatalog> {
  return getJson<BtCatalog>('/api/backtest/catalog')
}

export function createBacktestRun(payload: {
  sample_ids: (number | string)[]
  model_ids: (number | string)[]
  group_name?: string
}): Promise<{ ok: boolean; message: string; run: BtRun; summary: BtRunSummary }> {
  return postJson('/api/backtest/runs', payload)
}

export function retryBacktestItems(
  runId: number,
  payload: { item_ids?: number[]; sample_ids?: (number | string)[]; model_ids?: (number | string)[] },
): Promise<{ ok: boolean; message: string; run: BtRun; summary: BtRunSummary }> {
  return postJson(`/api/backtest/runs/${runId}/retry`, payload)
}

export function reconcileRun(runId: number, modelCode: string): Promise<BtReconciliation> {
  return getJson<BtReconciliation>(
    `/api/backtest/runs/${runId}/reconciliation?model_id=${encodeURIComponent(modelCode)}`,
  )
}

export function createDiffList(
  runId: number,
  modelCode: string,
): Promise<{ ok: boolean; message: string; diff_list: BtDiffList }> {
  return postJson(`/api/backtest/runs/${runId}/diff-lists`, { model_id: modelCode })
}

export function listDiffLists(): Promise<{ ok: boolean; items: BtDiffList[] }> {
  return getJson('/api/backtest/diff-lists')
}

export function regenerateSampleList(): Promise<{ ok: boolean; sample_list: BtSampleList }> {
  return getJson('/api/backtest/available-samples')
}

export function acceptDiffList(payload: {
  model_id: string
  diff_list_id: number
}): Promise<{ ok: boolean; message: string; acceptance: BtAcceptance }> {
  return postJson('/api/backtest/acceptance', payload)
}

export function traceRun(runId: number): Promise<{ ok: boolean; run_no: string; all_unchanged: boolean; traces: unknown[] }> {
  return getJson(`/api/backtest/runs/${runId}/trace`)
}
