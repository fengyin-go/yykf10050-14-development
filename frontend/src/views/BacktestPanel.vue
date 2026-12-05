<template>
  <section class="bt-panel" data-testid="backtest-panel" data-module="backtest">
    <header class="bt-head">
      <div>
        <h3 class="bt-title">候选分类器批量回测</h3>
        <p class="bt-desc">
          多选八条已复核原文作为整组输入，同时回测两个候选分类器，对照已办理合同的原始风险输出；
          失败项不计入一致，可单独续做；对账差异清单驱动模型验收，线上等级保持可追溯。
        </p>
      </div>
      <div class="bt-head-actions">
        <button class="btn" data-testid="bt-reload-catalog" type="button" :disabled="loading" @click="loadCatalog">
          {{ loading ? '加载中…' : '刷新样例目录' }}
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="bt-alert error" role="alert" data-testid="bt-error">{{ errorMessage }}</p>
    <p v-if="feedback" class="bt-alert" :class="feedback.kind" role="status" data-testid="bt-message">{{ feedback.text }}</p>

    <!-- 第一步：整组输入选择 -->
    <div class="bt-card" data-testid="bt-config">
      <div class="bt-card-head">
        <h4>① 选择已复核原文（整组输入）与候选模型</h4>
        <label class="bt-check-all">
          <input
            type="checkbox"
            data-testid="bt-select-all-samples"
            :checked="allSamplesSelected"
            :indeterminate.prop="someSamplesSelected && !allSamplesSelected"
            @change="toggleAllSamples"
          />
          全选 {{ catalog?.samples.length ?? 0 }} 条已复核原文
        </label>
      </div>

      <div class="table-scroll">
        <table class="data-table bt-sample-table">
          <thead>
            <tr>
              <th class="bt-col-check">选</th>
              <th>样本编号</th>
              <th>关联合同</th>
              <th>条款原文（可核对）</th>
              <th>复核标签</th>
              <th>线上原始等级</th>
              <th>合同材料状态</th>
              <th>材料动作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="sample in catalog?.samples ?? []" :key="sample.id" :data-testid="`bt-sample-row-${sample.样本编号}`">
              <td class="bt-col-check">
                <input
                  type="checkbox"
                  :data-testid="`bt-sample-check-${sample.样本编号}`"
                  :checked="selectedSampleIds.includes(sample.id)"
                  @change="toggleSample(sample.id)"
                />
              </td>
              <td class="bt-nowrap">{{ sample.样本编号 }}</td>
              <td class="bt-nowrap">
                {{ sample.合同编号 }}
                <span class="bt-source" :title="sample.采用来源">{{ sample.评估编号 }}</span>
              </td>
              <td class="bt-text-cell">
                <span v-if="sample.条款原文" :title="sample.条款原文">{{ sample.条款原文 }}</span>
                <span v-else class="bt-badge fail" data-testid="bt-empty-text">原文缺失（空原文）</span>
              </td>
              <td><span class="bt-grade" :class="gradeClass(sample.复核标签)">{{ sample.复核标签 }}</span></td>
              <td><span class="bt-grade" :class="gradeClass(sample.原始等级)">{{ sample.原始等级 }}</span></td>
              <td>
                <span class="bt-badge" :class="contractMaterial(sample.合同编号) === '材料失效' ? 'invalid' : 'ok'">
                  {{ contractMaterial(sample.合同编号) }}
                </span>
              </td>
              <td class="row-actions">
                <button
                  class="link"
                  type="button"
                  :data-testid="`bt-correct-${sample.合同编号}`"
                  @click="correctContract(sample.合同编号)"
                >材料更正</button>
                <button
                  class="link danger"
                  type="button"
                  :data-testid="`bt-invalidate-${sample.合同编号}`"
                  @click="invalidateContract(sample.合同编号)"
                >标记材料失效</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="bt-model-pick">
        <div v-for="model in catalog?.models ?? []" :key="model.id" class="bt-model-card" :class="{ active: selectedModelCodes.includes(model.模型代码) }">
          <label>
            <input
              type="checkbox"
              :data-testid="`bt-model-check-${model.模型代码}`"
              :checked="selectedModelCodes.includes(model.模型代码)"
              @change="toggleModel(model.模型代码)"
            />
            <span class="bt-model-name">{{ model.模型名称 }}（{{ model.模型代码 }}）</span>
          </label>
          <p class="bt-model-meta">{{ model.模型版本 }} · {{ model.引擎类型 }} · 准确率 {{ model.准确率值 }}</p>
          <p class="bt-model-desc">{{ model.说明 }}</p>
        </div>
      </div>

      <div class="bt-run-bar">
        <label class="bt-reason-field">
          <span>材料动作备注（可选）</span>
          <input v-model="materialReason" data-testid="bt-material-reason" placeholder="如：对账请求未返回前收到材料失效通知" />
        </label>
        <button
          class="btn primary bt-run-btn"
          data-testid="bt-run"
          type="button"
          :disabled="running || !selectedSampleIds.length || !selectedModelCodes.length"
          @click="runBatch"
        >
          {{ running ? '批量回测执行中…' : `整组批量回测（${selectedSampleIds.length} 条 × ${selectedModelCodes.length} 个模型）` }}
        </button>
      </div>
      <p class="bt-hint">口径：空原文判失败并保留退出原因；失败项不计入一致；候选等级高于线上原始等级记为「升级（变高）」。</p>
    </div>

    <!-- 第二步：回测结果与计数 -->
    <div v-if="run" class="bt-card" data-testid="bt-result-card">
      <div class="bt-card-head">
        <h4>② 回测结果与分别计数</h4>
        <span class="bt-run-no">{{ run.回测编号 }} · {{ run.created_at }} · {{ run.名称 }}</span>
      </div>

      <div class="bt-model-tabs" role="tablist">
        <button
          v-for="code in run.model_codes"
          :key="code"
          type="button"
          class="bt-tab"
          :class="{ active: activeModel === code }"
          :data-testid="`bt-model-tab-${code}`"
          @click="activeModel = code"
        >{{ modelName(code) }}</button>
      </div>

      <div class="bt-summary" data-testid="bt-summary">
        <article class="bt-stat">
          <span class="bt-stat-label">样例总数</span>
          <strong class="bt-stat-value" data-testid="bt-count-total">{{ activeStats.total }}</strong>
        </article>
        <article class="bt-stat">
          <span class="bt-stat-label">一致</span>
          <strong class="bt-stat-value ok" data-testid="bt-count-consistent">{{ activeStats.consistent }}</strong>
        </article>
        <article class="bt-stat">
          <span class="bt-stat-label">变高 / 升级</span>
          <strong class="bt-stat-value up" data-testid="bt-count-upgraded">{{ activeStats.upgraded }}</strong>
        </article>
        <article class="bt-stat">
          <span class="bt-stat-label">变低 / 降级</span>
          <strong class="bt-stat-value down" data-testid="bt-count-downgraded">{{ activeStats.downgraded }}</strong>
        </article>
        <article class="bt-stat">
          <span class="bt-stat-label">失败（不计一致）</span>
          <strong class="bt-stat-value fail" data-testid="bt-count-failed">{{ activeStats.failed }}</strong>
        </article>
        <article class="bt-stat">
          <span class="bt-stat-label">材料排除</span>
          <strong class="bt-stat-value excluded" data-testid="bt-count-excluded">{{ activeStats.excluded }}</strong>
        </article>
      </div>

      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>样本</th>
              <th>合同 / 评估</th>
              <th>复核标签</th>
              <th>线上原始等级（来源）</th>
              <th>候选等级 / 依据</th>
              <th>核对结果</th>
              <th>退出原因 / 续做</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="item in visibleItems"
              :key="item.item_key"
              :data-testid="`bt-item-row-${item.item_key}`"
              :data-status="item.status"
            >
              <td class="bt-nowrap">
                {{ item.sample_code }}
                <span v-if="item.retry_count" class="bt-retry-tag">已续做 {{ item.retry_count }} 次</span>
              </td>
              <td class="bt-nowrap">
                {{ item.contract_code }}<br />
                <span class="bt-source">{{ item.evaluation_no }}</span>
              </td>
              <td><span class="bt-grade" :class="gradeClass(item.label_grade)">{{ item.label_grade || '—' }}</span></td>
              <td>
                <span class="bt-grade" :class="gradeClass(item.original_grade)">{{ item.original_grade || '—' }}</span>
                <div class="bt-source-line" :title="item.original_source">{{ item.original_source }}</div>
              </td>
              <td>
                <template v-if="item.candidate_grade">
                  <span class="bt-grade" :class="gradeClass(item.candidate_grade)">{{ item.candidate_grade }}</span>
                  <div class="bt-basis" :title="item.basis_text">{{ item.basis_text }}</div>
                </template>
                <span v-else class="bt-muted">未产出</span>
              </td>
              <td>
                <span v-if="item.status === '失败'" class="bt-badge fail">失败</span>
                <span v-else-if="item.excluded" class="bt-badge invalid">已排除</span>
                <span v-else-if="item.diff_type === '升级'" class="bt-badge up">变高 · 升级</span>
                <span v-else-if="item.diff_type === '降级'" class="bt-badge down">变低 · 降级</span>
                <span v-else class="bt-badge ok">一致</span>
              </td>
              <td class="bt-reason-cell">
                <div v-if="item.exit_reason" class="bt-exit-reason" :data-testid="`bt-exit-reason-${item.id}`">
                  {{ item.exit_reason }}
                </div>
                <div v-if="item.exclude_reason && !item.exit_reason" class="bt-exit-reason">{{ item.exclude_reason }}</div>
                <button
                  v-if="item.status === '失败'"
                  class="link"
                  type="button"
                  :data-testid="`bt-retry-item-${item.id}`"
                  :disabled="retryingId === item.id"
                  @click="retryItem(item)"
                >{{ retryingId === item.id ? '续做中…' : '单独再次执行' }}</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 第三步：对账、材料失效与可用样本清单 -->
    <div v-if="run" class="bt-card" data-testid="bt-reconcile-card">
      <div class="bt-card-head">
        <h4>③ 回测对账与差异清单</h4>
        <div class="bt-head-actions">
          <button class="btn primary" data-testid="bt-reconcile" type="button" :disabled="reconLoading" @click="runReconcile()">
            {{ reconLoading ? '对账中…' : `执行对账（${activeModel}）` }}
          </button>
          <button class="btn" data-testid="bt-regenerate" type="button" :disabled="sampleListLoading" @click="regenerate">
            {{ sampleListLoading ? '生成中…' : '重新生成可用样本清单' }}
          </button>
        </div>
      </div>

      <div v-if="recon" class="bt-recon" data-testid="bt-recon-view">
        <div class="bt-recon-stats" data-testid="bt-recon-stats">
          <span>可计入：<strong>{{ recon.stats.countable }}</strong></span>
          <span class="ok-text">一致 {{ recon.stats.consistent }}</span>
          <span class="up-text">升级 {{ recon.stats.upgraded }}</span>
          <span class="down-text">降级 {{ recon.stats.downgraded }}</span>
          <span class="fail-text">失败 {{ recon.stats.failed }}</span>
          <span class="invalid-text">排除 {{ recon.stats.excluded }}</span>
        </div>
        <p class="bt-alert" :class="recon.regenerate_required ? 'warn' : 'ok'" data-testid="bt-recon-notice">
          {{ recon.notice }}
        </p>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>样本</th><th>合同材料</th><th>线上等级</th><th>候选等级</th><th>对账结论</th><th>说明</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in recon.items" :key="`recon-${item.item_key}`">
                <td class="bt-nowrap">{{ item.sample_code }}</td>
                <td>
                  <span class="bt-badge" :class="item.material_status === '材料失效' ? 'invalid' : 'ok'">{{ item.material_status }}</span>
                </td>
                <td>{{ item.original_grade || '—' }}</td>
                <td>{{ item.candidate_grade || '—' }}</td>
                <td>
                  <span v-if="item.status === '失败'" class="bt-badge fail">失败</span>
                  <span v-else-if="item.excluded" class="bt-badge invalid">排除</span>
                  <span v-else-if="item.diff_type === '升级'" class="bt-badge up">升级</span>
                  <span v-else-if="item.diff_type === '降级'" class="bt-badge down">降级</span>
                  <span v-else class="bt-badge ok">一致</span>
                </td>
                <td class="bt-text-cell">{{ item.exclude_reason || item.exit_reason || item.basis_text || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="bt-head-actions bt-make-diff-bar">
          <button class="btn primary" data-testid="bt-make-diff" type="button" @click="makeDiffList">
            生成并打开 {{ activeModel }} 差异清单
          </button>
        </div>
      </div>

      <div v-if="sampleList" class="bt-sample-list" data-testid="bt-sample-list">
        <p class="bt-sample-list-head">
          可用样本清单 {{ sampleList.清单编号 }}：可用 <strong data-testid="bt-sample-usable">{{ sampleList.usable_count }}</strong>
          条，排除 {{ sampleList.excluded_count }} 条。
        </p>
        <ul class="bt-excluded-list">
          <li v-for="ex in sampleList.excluded" :key="ex.样本编号">
            {{ ex.样本编号 }}（{{ ex.合同编号 }}）：{{ ex.排除原因 }}
          </li>
        </ul>
        <p class="bt-hint">{{ sampleList.notice }}</p>
      </div>

      <div v-if="diffLists.length" class="bt-diff-picker">
        <label>
          已生成差异清单：
          <select v-model.number="selectedDiffId" data-testid="bt-diff-select">
            <option v-for="dl in diffLists" :key="dl.id" :value="dl.id">
              {{ dl.清单编号 }}（{{ dl.model_code }} · 升级{{ dl.stats.upgraded }}/一致{{ dl.stats.consistent }}/失败{{ dl.stats.failed }}/排除{{ dl.stats.excluded }} · {{ dl.status }}）
            </option>
          </select>
        </label>
        <button class="btn" type="button" data-testid="bt-open-diff" @click="openSelectedDiff">打开差异页</button>
      </div>

      <div v-if="diffDetail" class="bt-diff-page" data-testid="bt-diff-detail">
        <div class="bt-card-head">
          <h4>差异页：{{ diffDetail.清单编号 }}</h4>
          <span class="bt-run-no">生成于 {{ diffDetail.created_at }} · 状态 {{ diffDetail.status }}</span>
        </div>
        <p class="bt-alert" :class="diffDetail.regenerate_required ? 'warn' : 'ok'">{{ diffDetail.notice }}</p>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>样本</th><th>模型</th><th>复核标签</th><th>原始风险输出</th><th>候选结果</th><th>差异</th><th>采用来源</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in diffDetail.items" :key="`diff-${diffDetail.id}-${item.item_key}`">
                <td class="bt-nowrap">{{ item.sample_code }}</td>
                <td class="bt-nowrap">{{ item.model_code }}</td>
                <td>{{ item.label_grade }}</td>
                <td><span class="bt-grade" :class="gradeClass(item.original_grade)">{{ item.original_grade }}</span></td>
                <td>
                  <span v-if="item.candidate_grade" class="bt-grade" :class="gradeClass(item.candidate_grade)">{{ item.candidate_grade }}</span>
                  <span v-else class="bt-badge fail">{{ item.status }}</span>
                </td>
                <td>
                  <span v-if="item.diff_type === '升级'" class="bt-badge up">变高</span>
                  <span v-else-if="item.diff_type === '降级'" class="bt-badge down">变低</span>
                  <span v-else-if="item.status === '失败'" class="bt-badge fail">失败</span>
                  <span v-else-if="item.excluded" class="bt-badge invalid">排除</span>
                  <span v-else class="bt-badge ok">一致</span>
                </td>
                <td class="bt-text-cell"><span :title="item.original_source">{{ item.original_source }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- 第四步：模型验收选用差异清单 + 在线等级回查 -->
    <div v-if="run" class="bt-card" data-testid="bt-accept-card">
      <div class="bt-card-head">
        <h4>④ 风险模型验收（选用差异清单计入升降级统计）</h4>
        <div class="bt-head-actions">
          <button class="btn" data-testid="bt-trace-run" type="button" :disabled="traceLoading" @click="loadTrace">
            {{ traceLoading ? '回查中…' : '回查关联已发布评估' }}
          </button>
          <button
            class="btn primary"
            data-testid="bt-accept"
            type="button"
            :disabled="accepting || selectedDiffId == null"
            @click="acceptSelected"
          >{{ accepting ? '验收提交中…' : '选用差异清单执行模型验收' }}</button>
        </div>
      </div>
      <p class="bt-hint">验收只按所选差异清单中可核对（成功且未被材料失效排除）的样例统计升降级；回测与验收不回写风险评估，线上已采用等级保持原值。</p>

      <div v-if="acceptance" class="bt-accept-result" data-testid="bt-acceptance">
        <p class="bt-accept-no">验收记录 {{ acceptance.验收编号 }} · {{ acceptance.accepted_at }} · {{ acceptance.model_name }}</p>
        <div class="bt-recon-stats">
          <span class="up-text">升级 {{ acceptance.stats.upgraded }}</span>
          <span class="down-text">降级 {{ acceptance.stats.downgraded }}</span>
          <span class="ok-text">一致 {{ acceptance.stats.consistent }}</span>
          <span class="fail-text">失败 {{ acceptance.stats.failed }}</span>
          <span class="invalid-text">排除 {{ acceptance.stats.excluded }}</span>
          <span :class="acceptance.online_grade_unchanged ? 'ok-text' : 'fail-text'" data-testid="bt-online-grade">
            在线等级全部维持原值：{{ acceptance.online_grade_unchanged ? '是' : '否' }}
          </span>
        </div>
        <p class="bt-conclusion">{{ acceptance.conclusion }}</p>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>样本</th><th>合同</th><th>已发布评估</th><th>验收采用等级</th><th>当前在线等级</th><th>追溯</th></tr>
            </thead>
            <tbody>
              <tr v-for="trace in acceptance.grade_trace" :key="`acc-trace-${trace.evaluation_no}-${trace.sample_code}`">
                <td class="bt-nowrap">{{ trace.sample_code }}</td>
                <td class="bt-nowrap">{{ trace.contract_code }}</td>
                <td class="bt-nowrap">{{ trace.evaluation_no }}</td>
                <td><span class="bt-grade" :class="gradeClass(trace.adopted_grade)">{{ trace.adopted_grade }}</span></td>
                <td><span class="bt-grade" :class="gradeClass(trace.current_online_grade)">{{ trace.current_online_grade }}</span></td>
                <td>
                  <span class="bt-badge" :class="trace.grade_unchanged ? 'ok' : 'fail'" data-testid="bt-online-grade-unchanged">
                    {{ trace.grade_unchanged ? '等级未变 · 来源可追溯' : '等级发生变化' }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="runTrace" class="bt-trace" data-testid="bt-trace">
        <p class="bt-hint">
          批次 {{ runTrace.run_no }} 关联 {{ runTrace.traces.length }} 份已发布评估，
          <strong :class="runTrace.all_unchanged ? 'ok-text' : 'fail-text'">
            {{ runTrace.all_unchanged ? '在线等级均维持原值' : '存在等级变化' }}
          </strong>。
        </p>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { runAction } from '@/api/backend-service'
import {
  acceptDiffList,
  createBacktestRun,
  createDiffList,
  fetchCatalog,
  listDiffLists,
  reconcileRun,
  regenerateSampleList,
  retryBacktestItems,
  traceRun,
  type BtCatalog,
  type BtDiffList,
  type BtItem,
  type BtRun,
  type BtReconciliation,
  type BtSampleList,
  type BtAcceptance,
} from '@/api/backtest'

type Feedback = { kind: 'ok' | 'err' | 'warn'; text: string }

const catalog = ref<BtCatalog | null>(null)
const loading = ref(false)
const errorMessage = ref('')
const feedback = ref<Feedback | null>(null)

const selectedSampleIds = ref<number[]>([])
const selectedModelCodes = ref<string[]>(['CAND-A', 'CAND-B'])
const materialReason = ref('')

const running = ref(false)
const retryingId = ref<number | null>(null)
const run = ref<BtRun | null>(null)
const activeModel = ref('CAND-A')

const recon = ref<BtReconciliation | null>(null)
const reconLoading = ref(false)
const sampleList = ref<BtSampleList | null>(null)
const sampleListLoading = ref(false)

const diffLists = ref<BtDiffList[]>([])
const selectedDiffId = ref<number | null>(null)
const diffDetail = ref<BtDiffList | null>(null)
const accepting = ref(false)
const acceptance = ref<BtAcceptance | null>(null)

const runTrace = ref<{ run_no: string; all_unchanged: boolean; traces: unknown[] } | null>(null)
const traceLoading = ref(false)

let feedbackTimer: ReturnType<typeof setTimeout> | undefined
function setFeedback(kind: Feedback['kind'], text: string) {
  feedback.value = { kind, text }
  if (feedbackTimer) clearTimeout(feedbackTimer)
  feedbackTimer = setTimeout(() => {
    feedback.value = null
  }, 6000)
}

const contractByCode = computed(() => {
  const map = new Map<string, BtCatalog['contracts'][number]>()
  for (const contract of catalog.value?.contracts ?? []) map.set(contract.合同编号, contract)
  return map
})

function contractMaterial(code: string): string {
  return contractByCode.value.get(code)?.材料状态 ?? '材料未知'
}

const allSamplesSelected = computed(
  () => !!catalog.value && selectedSampleIds.value.length === catalog.value.samples.length,
)
const someSamplesSelected = computed(() => selectedSampleIds.value.length > 0)

const activeStats = computed(
  () => run.value?.summary.by_model.find((m) => m.model_code === activeModel.value)
    ?? { total: 0, success: 0, failed: 0, excluded: 0, consistent: 0, upgraded: 0, downgraded: 0, countable: 0 },
)

const visibleItems = computed<BtItem[]>(
  () => (run.value?.items ?? []).filter((item) => item.model_code === activeModel.value),
)

function modelName(code: string): string {
  return catalog.value?.models.find((m) => m.模型代码 === code)?.模型名称 ?? code
}

function gradeClass(grade: string | null | undefined): string {
  if (grade === '高') return 'grade-high'
  if (grade === '中') return 'grade-mid'
  if (grade === '低') return 'grade-low'
  return 'grade-none'
}

async function loadCatalog() {
  loading.value = true
  errorMessage.value = ''
  try {
    catalog.value = await fetchCatalog()
    if (!selectedSampleIds.value.length) {
      selectedSampleIds.value = catalog.value.samples.map((s) => s.id)
    }
    if (!selectedModelCodes.value.length) {
      selectedModelCodes.value = catalog.value.models.map((m) => m.模型代码)
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '回测目录读取失败'
  } finally {
    loading.value = false
  }
}

function toggleSample(id: number) {
  if (selectedSampleIds.value.includes(id)) {
    selectedSampleIds.value = selectedSampleIds.value.filter((value) => value !== id)
  } else {
    selectedSampleIds.value = [...selectedSampleIds.value, id]
  }
}

function toggleAllSamples(event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  selectedSampleIds.value = checked ? (catalog.value?.samples.map((s) => s.id) ?? []) : []
}

function toggleModel(code: string) {
  if (selectedModelCodes.value.includes(code)) {
    selectedModelCodes.value = selectedModelCodes.value.filter((value) => value !== code)
  } else {
    selectedModelCodes.value = [...selectedModelCodes.value, code]
  }
}

async function loadDiffLists() {
  try {
    const result = await listDiffLists()
    diffLists.value = result.items
    if (selectedDiffId.value == null && result.items.length) {
      selectedDiffId.value = result.items[0].id
    }
  } catch {
    // 差异清单列表不是首屏必需，静默保留空态。
  }
}

async function runBatch() {
  if (!selectedSampleIds.value.length || !selectedModelCodes.value.length) return
  running.value = true
  errorMessage.value = ''
  try {
    const result = await createBacktestRun({
      sample_ids: [...selectedSampleIds.value].sort((a, b) => a - b),
      model_ids: selectedModelCodes.value,
      group_name: `工作台整组回测 ${new Date().toLocaleString()}`,
    })
    if (!result.ok) throw new Error(result.message)
    run.value = result.run
    activeModel.value = selectedModelCodes.value[0]
    recon.value = null
    diffDetail.value = null
    acceptance.value = null
    runTrace.value = null
    setFeedback('ok', result.message)
    await loadDiffLists()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量回测执行失败'
  } finally {
    running.value = false
  }
}

async function retryItem(item: BtItem) {
  if (!run.value) return
  retryingId.value = item.id
  errorMessage.value = ''
  try {
    const result = await retryBacktestItems(run.value.id, { item_ids: [item.id] })
    if (!result.ok) throw new Error(result.message)
    run.value = result.run
    setFeedback('ok', result.message)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '单独续做失败'
  } finally {
    retryingId.value = null
  }
}

async function invalidateContract(code: string) {
  const contract = contractByCode.value.get(code)
  if (!contract) {
    errorMessage.value = `未找到合同 ${code} 的材料记录`
    return
  }
  try {
    const result = await runAction(
      'contract', contract.id, '标记材料失效', materialReason.value.trim() || undefined,
    )
    if (!result.ok) throw new Error(result.message)
    setFeedback('warn', result.message)
    await loadCatalog()
    if (run.value && recon.value) await runReconcile(true)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '材料失效标记失败'
  }
}

async function correctContract(code: string) {
  const contract = contractByCode.value.get(code)
  if (!contract) return
  try {
    const result = await runAction(
      'contract', contract.id, '材料更正', materialReason.value.trim() || undefined,
    )
    if (!result.ok) throw new Error(result.message)
    setFeedback('ok', result.message)
    await loadCatalog()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '材料更正登记失败'
  }
}

async function runReconcile(silent = false) {
  if (!run.value) return
  reconLoading.value = true
  try {
    recon.value = await reconcileRun(run.value.id, activeModel.value)
    if (!silent) setFeedback('ok', `对账完成：${recon.value.notice}`)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '对账请求失败'
  } finally {
    reconLoading.value = false
  }
}

async function regenerate() {
  sampleListLoading.value = true
  try {
    const result = await regenerateSampleList()
    sampleList.value = result.sample_list
    setFeedback('ok', result.sample_list.notice)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '可用样本清单生成失败'
  } finally {
    sampleListLoading.value = false
  }
}

async function makeDiffList() {
  if (!run.value) return
  try {
    const result = await createDiffList(run.value.id, activeModel.value)
    if (!result.ok) throw new Error(result.message)
    diffLists.value = [result.diff_list, ...diffLists.value.filter((d) => d.id !== result.diff_list.id)]
    selectedDiffId.value = result.diff_list.id
    diffDetail.value = result.diff_list
    setFeedback('ok', result.message)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '差异清单生成失败'
  }
}

function openSelectedDiff() {
  const list = diffLists.value.find((d) => d.id === selectedDiffId.value)
  if (list) diffDetail.value = list
}

async function acceptSelected() {
  if (selectedDiffId.value == null) return
  const list = diffLists.value.find((d) => d.id === selectedDiffId.value)
  if (!list) {
    errorMessage.value = '请先选择一份差异清单'
    return
  }
  accepting.value = true
  try {
    const result = await acceptDiffList({ model_id: list.model_code, diff_list_id: list.id })
    if (!result.ok) throw new Error(result.message)
    acceptance.value = result.acceptance
    setFeedback('ok', result.message)
    await loadDiffLists()
    await loadCatalog()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '模型验收失败'
  } finally {
    accepting.value = false
  }
}

async function loadTrace() {
  if (!run.value) return
  traceLoading.value = true
  try {
    runTrace.value = await traceRun(run.value.id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '已发布评估回查失败'
  } finally {
    traceLoading.value = false
  }
}

onMounted(() => {
  void loadCatalog()
  void loadDiffLists()
})
</script>

<style scoped>
.bt-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
  margin: 14px 0 24px;
}
.bt-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.bt-title {
  margin: 0;
  font-size: 18px;
}
.bt-desc {
  margin: 6px 0 0;
  color: var(--muted);
  font-size: 13px;
  max-width: 900px;
  line-height: 1.6;
}
.bt-head-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.bt-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 14px 16px;
  box-shadow: 0 1px 2px rgb(16 24 40 / 4%);
}
.bt-card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.bt-card-head h4 {
  margin: 0;
  font-size: 15px;
}
.bt-run-no {
  color: var(--muted);
  font-size: 12px;
}
.bt-alert {
  border-radius: 8px;
  padding: 9px 12px;
  font-size: 13px;
  margin: 8px 0;
  line-height: 1.6;
}
.bt-alert.ok { background: #ecfdf3; color: #027a48; border: 1px solid #abefc6; }
.bt-alert.warn { background: #fffaeb; color: #b54708; border: 1px solid #fedf89; }
.bt-alert.error { background: #fef3f2; color: #b42318; border: 1px solid #fecdca; }
.bt-check-all {
  font-size: 13px;
  color: #344054;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.bt-col-check { width: 36px; text-align: center; }
.bt-nowrap { white-space: nowrap; }
.bt-text-cell {
  min-width: 220px;
  max-width: 360px;
  font-size: 12px;
  color: #475467;
  line-height: 1.5;
}
.bt-text-cell span {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.bt-source {
  display: block;
  color: var(--brand);
  font-size: 11px;
  margin-top: 2px;
}
.bt-source-line {
  font-size: 11px;
  color: var(--muted);
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.bt-grade {
  display: inline-block;
  min-width: 30px;
  text-align: center;
  border-radius: 6px;
  padding: 2px 8px;
  font-size: 12px;
  font-weight: 600;
}
.grade-high { background: #fef3f2; color: #b42318; border: 1px solid #fecdca; }
.grade-mid { background: #fffaeb; color: #b54708; border: 1px solid #fedf89; }
.grade-low { background: #ecfdf3; color: #027a48; border: 1px solid #abefc6; }
.grade-none { background: #f2f4f7; color: #667085; }
.bt-badge {
  display: inline-block;
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}
.bt-badge.ok { background: #ecfdf3; color: #027a48; }
.bt-badge.fail { background: #fef3f2; color: #b42318; }
.bt-badge.up { background: #fef3f2; color: #b42318; }
.bt-badge.down { background: #fffaeb; color: #b54708; }
.bt-badge.invalid { background: #f2f4f7; color: #475467; border: 1px dashed #98a2b3; }
.link.danger { color: #b42318; }
.bt-model-pick {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 10px;
  margin: 12px 0;
}
.bt-model-card {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  background: #fbfcfe;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.bt-model-card.active {
  border-color: var(--brand);
  box-shadow: 0 0 0 2px rgb(31 111 235 / 12%);
  background: #f5f9ff;
}
.bt-model-card label { display: flex; align-items: center; gap: 8px; cursor: pointer; }
.bt-model-name { font-weight: 600; font-size: 14px; }
.bt-model-meta { margin: 6px 0 2px; font-size: 12px; color: var(--muted); }
.bt-model-desc { margin: 0; font-size: 12px; color: #475467; line-height: 1.5; }
.bt-run-bar {
  display: flex;
  gap: 12px;
  align-items: flex-end;
  flex-wrap: wrap;
}
.bt-reason-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
  flex: 1 1 280px;
}
.bt-reason-field input {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px 10px;
  font-size: 13px;
}
.bt-run-btn { padding: 9px 18px; font-size: 14px; }
.bt-hint { color: var(--muted); font-size: 12px; margin: 8px 0 0; line-height: 1.6; }
.bt-model-tabs { display: flex; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }
.bt-tab {
  border: 1px solid var(--border);
  background: #fff;
  border-radius: 999px;
  padding: 5px 14px;
  font-size: 13px;
  cursor: pointer;
}
.bt-tab.active { background: var(--brand); border-color: var(--brand); color: #fff; }
.bt-summary {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}
.bt-stat {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  background: #fbfcfe;
}
.bt-stat-label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 4px; }
.bt-stat-value { font-size: 22px; }
.bt-stat-value.ok { color: #027a48; }
.bt-stat-value.up { color: #b42318; }
.bt-stat-value.down { color: #b54708; }
.bt-stat-value.fail { color: #b42318; }
.bt-stat-value.excluded { color: #475467; }
.bt-basis {
  font-size: 11px;
  color: var(--muted);
  max-width: 240px;
  margin-top: 4px;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.bt-reason-cell { min-width: 180px; }
.bt-exit-reason {
  font-size: 12px;
  color: #b42318;
  background: #fef3f2;
  border-radius: 6px;
  padding: 5px 8px;
  margin-bottom: 6px;
  line-height: 1.5;
}
.bt-retry-tag {
  display: inline-block;
  margin-left: 6px;
  font-size: 11px;
  color: #b54708;
  background: #fffaeb;
  border-radius: 4px;
  padding: 0 6px;
}
.bt-muted { color: var(--muted); font-size: 12px; }
.bt-recon-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 13px;
  padding: 8px 0;
}
.ok-text { color: #027a48; font-weight: 600; }
.up-text { color: #b42318; font-weight: 600; }
.down-text { color: #b54708; font-weight: 600; }
.fail-text { color: #b42318; font-weight: 600; }
.invalid-text { color: #475467; font-weight: 600; }
.bt-make-diff-bar { margin-top: 10px; }
.bt-sample-list {
  margin-top: 12px;
  border: 1px dashed var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  background: #fbfcfe;
}
.bt-sample-list-head { margin: 0 0 6px; font-size: 13px; }
.bt-excluded-list { margin: 0; padding-left: 18px; font-size: 12px; color: #b54708; line-height: 1.8; }
.bt-diff-picker {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
  margin-top: 12px;
  font-size: 13px;
}
.bt-diff-picker select {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 7px 10px;
  font-size: 13px;
  min-width: 320px;
  max-width: 100%;
}
.bt-diff-page { margin-top: 14px; border-top: 1px solid var(--border); padding-top: 12px; }
.bt-accept-result {
  margin-top: 12px;
  border: 1px solid #abefc6;
  background: #f6fef9;
  border-radius: 10px;
  padding: 12px;
}
.bt-accept-no { margin: 0 0 6px; font-size: 13px; font-weight: 600; }
.bt-conclusion { font-size: 13px; line-height: 1.7; color: #344054; margin: 8px 0; }
.bt-trace { margin-top: 10px; }
@media (max-width: 720px) {
  .bt-head { flex-direction: column; }
  .bt-diff-picker select { min-width: 0; width: 100%; }
}
</style>
