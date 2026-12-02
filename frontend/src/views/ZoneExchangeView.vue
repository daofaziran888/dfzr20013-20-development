<template>
  <section class="page zone-page">
    <header class="page-head">
      <div>
        <h2>布置分区资料交换</h2>
        <p class="page-desc">
          场地人员上传实际复尺文件，按分区生成复尺交付单供搭建班组领取相符尺寸的底板与饰面；
          尺寸数值与量具单位分两列，厘米与米不混用；更正只影响后续领用，已领规格冻结，返工补领独立留痕。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="refresh" type="button" @click="reload">刷新数据</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>
    <p v-if="noticeMessage" class="notice-text" role="status">{{ noticeMessage }}</p>

    <div class="stat-row">
      <article v-for="(value, label) in snapshot?.stats ?? {}" :key="label" class="stat-card">
        <span class="stat-label">{{ label }}</span>
        <strong class="stat-value">{{ value }}</strong>
      </article>
    </div>

    <!-- 一、复尺文件导入与手工更正 -->
    <section class="zone-section">
      <h3>一、复尺文件导入（场地方入口）</h3>
      <div class="zone-grid">
        <form class="zone-card" @submit.prevent="submitUpload">
          <h4>上传实际复尺文件</h4>
          <p class="hint">CSV 列：分区,测量项,实测尺寸,量具单位,复尺日期[,备注]；尺寸列只填数值，单位单列。</p>
          <label class="create-field">
            <span>选择复尺 CSV 文件</span>
            <input data-testid="upload-file" type="file" accept=".csv,text/csv" @change="onFilePicked" />
          </label>
          <label class="create-field">
            <span>或直接粘贴 CSV 内容</span>
            <textarea v-model="uploadForm.content" data-testid="upload-content" rows="4"
              placeholder="分区,测量项,实测尺寸,量具单位,复尺日期&#10;西区,底板,284,厘米,2026-11-25"></textarea>
          </label>
          <label class="create-field">
            <span>文件名</span>
            <input v-model="uploadForm.filename" data-testid="upload-filename" placeholder="现场复尺.csv" />
          </label>
          <label class="create-field">
            <span>上传人</span>
            <input v-model="uploadForm.uploadedBy" data-testid="upload-by" placeholder="场地测量员" />
          </label>
          <button class="btn primary" data-testid="upload-submit" type="submit" :disabled="busy">
            {{ busy ? '导入中…' : '导入并生成交付单' }}
          </button>
        </form>

        <form class="zone-card" @submit.prevent="submitCorrection">
          <h4>录入复尺更正</h4>
          <p class="hint">更正必须填写独立说明；旧交付单关闭、已领料批次保留实际领走规格。</p>
          <label class="create-field"><span>分区</span>
            <input v-model="correctionForm.zone" data-testid="corr-zone" required placeholder="西区" /></label>
          <label class="create-field"><span>测量项</span>
            <input v-model="correctionForm.item" data-testid="corr-item" required placeholder="底板" /></label>
          <label class="create-field"><span>更正后尺寸（纯数值）</span>
            <input v-model.number="correctionForm.value" data-testid="corr-value" type="number" step="0.1" min="0.1" required /></label>
          <label class="create-field"><span>量具单位（独立列）</span>
            <select v-model="correctionForm.unit" data-testid="corr-unit">
              <option>厘米</option><option>毫米</option><option>米</option>
            </select></label>
          <label class="create-field"><span>复尺日期</span>
            <input v-model="correctionForm.measured_on" data-testid="corr-date" type="date" required /></label>
          <label class="create-field"><span>更正说明（必填，独立留痕）</span>
            <textarea v-model="correctionForm.reason" data-testid="corr-reason" rows="2" required
              placeholder="例：西侧墙体粉刷层加厚，内宽更正为284厘米"></textarea></label>
          <label class="create-field"><span>操作人</span>
            <input v-model="correctionForm.operator" data-testid="corr-operator" placeholder="场地测量员" /></label>
          <button class="btn primary" data-testid="corr-submit" type="submit" :disabled="busy">录入更正</button>
        </form>
      </div>

      <div class="table-scroll">
        <table class="data-table">
          <thead><tr>
            <th>上传记录</th><th>文件名</th><th>上传人</th><th>上传日期</th><th>数据行</th><th>重传来源</th>
          </tr></thead>
          <tbody>
            <tr v-for="file in snapshot?.files ?? []" :key="file.id" :data-testid="`file-${file.id}`">
              <td>#{{ file.id }}</td>
              <td>{{ file.filename }}</td>
              <td>{{ file.uploaded_by }}</td>
              <td>{{ file.uploaded_on }}</td>
              <td>{{ file.row_count }}</td>
              <td>{{ file.duplicate_of ? `同内容重传（记录 #${file.duplicate_of}），未重复建单` : '首次上传' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 二、分区测量（尺寸数值与量具单位分两列） -->
    <section class="zone-section">
      <h3>二、分区测量记录（尺寸、量具单位、复尺日期、来源可查）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr>
            <th>复尺批次</th><th>分区</th><th>测量项</th>
            <th>实测尺寸数值</th><th>量具单位</th><th>折合厘米</th>
            <th>复尺日期</th><th>来源文件</th><th>更正/备注</th><th>交付单</th>
          </tr></thead>
          <tbody>
            <tr v-for="m in snapshot?.measurements ?? []" :key="m.id" :data-testid="`measurement-${m.id}`">
              <td>{{ m.batch_no }}</td>
              <td>{{ m.zone }}</td>
              <td>{{ m.item }}</td>
              <td class="num-cell">{{ m.value }}</td>
              <td><span class="unit-badge">{{ m.unit }}</span></td>
              <td class="num-cell">{{ m.value_cm }}</td>
              <td>{{ m.measured_on }}</td>
              <td>{{ m.source_filename }}</td>
              <td>{{ m.supersedes_id ? `更正测量 #${m.supersedes_id}；${m.remark}` : m.remark || '—' }}</td>
              <td>#{{ m.slip_id }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 三、复尺交付单与领料 -->
    <section class="zone-section">
      <h3>三、复尺交付单（搭建班组按分区领料，校验区位与尺寸）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr>
            <th>交付单号</th><th>复尺批次</th><th>分区</th><th>测量项</th>
            <th>要求尺寸</th><th>量具单位</th><th>复尺日期</th>
            <th>计划/剩余</th><th>状态</th><th>来源与更正</th><th>操作</th>
          </tr></thead>
          <tbody>
            <tr v-for="slip in snapshot?.delivery_slips ?? []" :key="slip.id"
                :data-testid="`slip-${slip.id}`" :data-status="slip.status">
              <td>{{ slip.slip_no }}</td>
              <td>{{ slip.batch_no }}</td>
              <td>{{ slip.zone }}</td>
              <td>{{ slip.item }}</td>
              <td class="num-cell">{{ slip.required_value }}</td>
              <td><span class="unit-badge">{{ slip.required_unit }}</span></td>
              <td>{{ slip.measured_on }}</td>
              <td>{{ slip.plan_qty }} / {{ remainingOf(slip) }}</td>
              <td><span :class="['status-badge', statusClass(slip.status)]">{{ slip.status }}</span></td>
              <td class="reason-cell">
                {{ slip.source_filename }}
                <em v-if="slip.closed_reason">{{ slip.closed_reason }}</em>
              </td>
              <td class="row-actions">
                <button v-if="slip.status === '可领料'" class="link" data-testid="open-issue"
                  type="button" @click="openIssue(slip)">领料</button>
                <button class="link" type="button" @click="downloadBatch(slip.batch_no)">
                  下载{{ slip.batch_no }}材料单
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 四、库存 -->
    <section class="zone-section">
      <h3>四、库存件（同等级底板与饰面，按区归属）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr>
            <th>件号</th><th>材料类别</th><th>归属分区</th><th>等级</th>
            <th>规格数值</th><th>量具单位</th><th>折合厘米</th><th>可发数量</th><th>状态</th>
          </tr></thead>
          <tbody>
            <tr v-for="stock in snapshot?.inventory ?? []" :key="stock.id" :data-testid="`stock-${stock.id}`">
              <td>{{ stock.part_no }}</td>
              <td>{{ stock.item }}</td>
              <td>{{ stock.zone }}</td>
              <td>{{ stock.grade }}</td>
              <td class="num-cell">{{ stock.spec_value }}</td>
              <td><span class="unit-badge">{{ stock.spec_unit }}</span></td>
              <td class="num-cell">{{ stock.spec_cm }}</td>
              <td class="num-cell">{{ stock.available_qty }}</td>
              <td>{{ stock.status }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 五、领料台账（实际规格冻结） -->
    <section class="zone-section">
      <h3>五、领料台账（已领批次保留实际领走规格，更正不改写）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr>
            <th>领料单号</th><th>交付单</th><th>批次</th><th>分区</th><th>件号</th>
            <th>实际领走规格</th><th>量具单位</th><th>数量</th><th>领料方式</th><th>锯改说明</th>
            <th>领用人/日期</th><th>操作</th>
          </tr></thead>
          <tbody>
            <tr v-for="issue in snapshot?.issue_records ?? []" :key="issue.id" :data-testid="`issue-${issue.id}`">
              <td>{{ issue.issue_no }}</td>
              <td>{{ issue.slip_no }}</td>
              <td>{{ issue.batch_no }}</td>
              <td>{{ issue.zone }}</td>
              <td>{{ issue.part_no }}</td>
              <td class="num-cell">{{ issue.issued_spec_value }}</td>
              <td><span class="unit-badge">{{ issue.issued_spec_unit }}</span></td>
              <td class="num-cell">{{ issue.quantity }}</td>
              <td>{{ issue.mode }}</td>
              <td class="reason-cell">{{ issue.cut_plan || '—' }}</td>
              <td>{{ issue.operator }}<br />{{ issue.issued_on }}</td>
              <td class="row-actions">
                <button class="link" data-testid="open-rework" type="button" @click="openRework(issue)">
                  返工/重配
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 六、返工/重配单 -->
    <section class="zone-section">
      <h3>六、返工与重配单（独立说明，不静默改写历史）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr>
            <th>返工单号</th><th>来源领料</th><th>分区/测量项</th><th>原领件与规格</th>
            <th>处理方式</th><th>重配件</th><th>状态</th><th>独立说明</th><th>基准交付单</th>
          </tr></thead>
          <tbody>
            <tr v-for="rework in snapshot?.rework_orders ?? []" :key="rework.id" :data-testid="`rework-${rework.id}`">
              <td>{{ rework.rework_no }}</td>
              <td>{{ rework.issue_no }}</td>
              <td>{{ rework.zone }} / {{ rework.item }}</td>
              <td>{{ rework.original_part_no }} {{ rework.original_spec }}</td>
              <td>{{ rework.action }}</td>
              <td>{{ rework.replacement_part_no ? `${rework.replacement_part_no} ${rework.replacement_spec}` : '—' }}</td>
              <td><span :class="['status-badge', statusClass(rework.status)]">{{ rework.status }}</span></td>
              <td class="reason-cell">{{ rework.reason }}</td>
              <td>{{ rework.effective_slip_no ?? rework.slip_no }}</td>
            </tr>
            <tr v-if="!(snapshot?.rework_orders ?? []).length">
              <td colspan="9" class="empty-state">暂无返工/重配单</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 领料弹窗 -->
    <div v-if="issueModal.show" class="modal-backdrop" data-testid="issue-modal">
      <form class="modal" @submit.prevent="submitIssue">
        <h3>按交付单 {{ issueModal.slip?.slip_no }} 领料（{{ issueModal.slip?.zone }}·{{ issueModal.slip?.item }}）</h3>
        <p class="hint">
          要求尺寸 {{ issueModal.slip?.required_value }}{{ issueModal.slip?.required_unit }}；
          服务端校验区位与尺寸，尺寸不符仅可现场锯短或调领成品。
        </p>
        <label class="create-field"><span>选择库存件（仅显示同分区同类别）</span>
          <select v-model.number="issueModal.inventory_id" data-testid="issue-stock" required>
            <option v-for="stock in eligibleStock" :key="stock.id" :value="stock.id"
              :disabled="stock.available_qty <= 0">
              {{ stock.part_no }}｜{{ stock.spec_value }}{{ stock.spec_unit }}｜可发 {{ stock.available_qty }}｜{{ stock.grade }}
            </option>
          </select></label>
        <label class="create-field"><span>领料数量</span>
          <input v-model.number="issueModal.quantity" data-testid="issue-qty" type="number" min="1" required /></label>
        <label class="create-field"><span>领料方式</span>
          <select v-model="issueModal.mode" data-testid="issue-mode">
            <option>相符直领</option>
            <option>现场锯短</option>
          </select></label>
        <label v-if="issueModal.mode === '现场锯短'" class="create-field">
          <span>锯改说明（下料尺寸、切除量、确认人）</span>
          <textarea v-model="issueModal.cut_plan" data-testid="issue-cut" rows="3" required
            placeholder="例：300厘米板端头切除16厘米至284厘米，班组确认"></textarea>
        </label>
        <label class="create-field"><span>领用人</span>
          <input v-model="issueModal.operator" data-testid="issue-operator" placeholder="搭建班组" /></label>
        <div class="page-actions">
          <button class="btn" type="button" @click="issueModal.show = false">取消</button>
          <button class="btn primary" data-testid="issue-submit" type="submit" :disabled="busy">确认领料</button>
        </div>
      </form>
    </div>

    <!-- 返工/重配弹窗 -->
    <div v-if="reworkModal.show" class="modal-backdrop" data-testid="rework-modal">
      <form class="modal" @submit.prevent="submitRework">
        <h3>领料 {{ reworkModal.issue?.issue_no }} 安排返工/重配</h3>
        <p class="hint">
          原领 {{ reworkModal.issue?.part_no }} 实际规格
          {{ reworkModal.issue?.issued_spec_value }}{{ reworkModal.issue?.issued_spec_unit }} 已冻结；
          返工以现行复尺交付单为合格基准。
        </p>
        <label class="create-field"><span>处理方式</span>
          <select v-model="reworkModal.action" data-testid="rework-action">
            <option>返工锯改</option>
            <option>调领重配</option>
          </select></label>
        <label v-if="reworkModal.action === '调领重配'" class="create-field">
          <span>调领相符成品（现行尺寸）</span>
          <select v-model.number="reworkModal.target_inventory_id" data-testid="rework-target" required>
            <option v-for="stock in reworkEligibleStock" :key="stock.id" :value="stock.id"
              :disabled="stock.available_qty <= 0">
              {{ stock.part_no }}｜{{ stock.spec_value }}{{ stock.spec_unit }}｜可发 {{ stock.available_qty }}
            </option>
          </select></label>
        <label class="create-field"><span>独立说明（必填）</span>
          <textarea v-model="reworkModal.reason" data-testid="rework-reason" rows="3" required
            placeholder="例：西区内宽更正284厘米，首张300厘米底板现场锯短16厘米"></textarea></label>
        <label class="create-field"><span>经办人</span>
          <input v-model="reworkModal.operator" data-testid="rework-operator" placeholder="搭建班组" /></label>
        <div class="page-actions">
          <button class="btn" type="button" @click="reworkModal.show = false">取消</button>
          <button class="btn primary" data-testid="rework-submit" type="submit" :disabled="busy">确认开立</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  createRework,
  downloadBatchMaterial,
  importMeasurements,
  issueMaterial,
  loadZoneSnapshot,
  recordCorrection,
} from '@/api/zone-exchange'
import type {
  DeliverySlip,
  IssueRecord,
  InventoryItem,
  ZoneSnapshot,
} from '@/api/zone-exchange'

const snapshot = ref<ZoneSnapshot | null>(null)
const busy = ref(false)
const errorMessage = ref('')
const noticeMessage = ref('')

const uploadForm = reactive({ filename: '', content: '', uploadedBy: '' })
const correctionForm = reactive({
  zone: '', item: '', value: 284, unit: '厘米',
  measured_on: new Date().toISOString().slice(0, 10),
  reason: '', operator: '',
})

const issueModal = reactive({
  show: false,
  slip: null as DeliverySlip | null,
  inventory_id: 0,
  quantity: 1,
  mode: '相符直领' as '相符直领' | '现场锯短',
  cut_plan: '',
  operator: '',
})

const reworkModal = reactive({
  show: false,
  issue: null as IssueRecord | null,
  action: '返工锯改' as '返工锯改' | '调领重配',
  target_inventory_id: null as number | null,
  reason: '',
  operator: '',
})

const eligibleStock = computed<InventoryItem[]>(() => {
  if (!snapshot.value || !issueModal.slip) return []
  const slip = issueModal.slip
  return snapshot.value.inventory.filter(
    (stock) => stock.zone === slip.zone && stock.item === slip.item && stock.available_qty > 0,
  )
})

const reworkEligibleStock = computed<InventoryItem[]>(() => {
  if (!snapshot.value || !reworkModal.issue) return []
  const issue = reworkModal.issue
  return snapshot.value.inventory.filter(
    (stock) => stock.zone === issue.zone && stock.item === issue.item && stock.available_qty > 0,
  )
})

function remainingOf(slip: DeliverySlip): number {
  if (!snapshot.value) return slip.plan_qty
  const issued = snapshot.value.issue_records
    .filter((row) => row.slip_id === slip.id)
    .reduce((sum, row) => sum + row.quantity, 0)
  const reissued = snapshot.value.rework_orders
    .filter((row) => row.effective_slip_no === slip.slip_no && row.status === '已重配出库')
    .reduce((sum, row) => sum + row.quantity, 0)
  return Math.max(slip.plan_qty - issued - reissued, 0)
}

function statusClass(status: string): string {
  if (status === '可领料' || status === '已返工' || status === '已重配出库') return 'status-open'
  if (status === '已更正关闭' || status === '隔离待退') return 'status-closed'
  return 'status-done'
}

function onFilePicked(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  uploadForm.filename = file.name
  const reader = new FileReader()
  reader.onload = () => {
    uploadForm.content = String(reader.result ?? '')
  }
  reader.readAsText(file, 'utf-8')
}

async function reload() {
  errorMessage.value = ''
  try {
    snapshot.value = await loadZoneSnapshot()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '数据读取失败'
  }
}

function flash(message: string, ok: boolean) {
  if (ok) {
    noticeMessage.value = message
    errorMessage.value = ''
  } else {
    errorMessage.value = message
    noticeMessage.value = ''
  }
}

async function submitUpload() {
  if (!uploadForm.content.trim()) {
    flash('请选择复尺文件或粘贴 CSV 内容', false)
    return
  }
  busy.value = true
  try {
    const result = await importMeasurements(
      uploadForm.filename || '现场复尺.csv',
      uploadForm.content,
      uploadForm.uploadedBy,
    )
    flash(result.message, result.ok)
    if (result.ok) {
      uploadForm.content = ''
      await reload()
    }
  } finally {
    busy.value = false
  }
}

async function submitCorrection() {
  busy.value = true
  try {
    const result = await recordCorrection({ ...correctionForm })
    flash(result.message, result.ok)
    if (result.ok) {
      correctionForm.reason = ''
      await reload()
    }
  } finally {
    busy.value = false
  }
}

function openIssue(slip: DeliverySlip) {
  issueModal.slip = slip
  issueModal.quantity = 1
  issueModal.mode = '相符直领'
  issueModal.cut_plan = ''
  issueModal.inventory_id = eligibleStock.value[0]?.id ?? 0
  issueModal.show = true
}

async function submitIssue() {
  if (!issueModal.slip) return
  busy.value = true
  try {
    const result = await issueMaterial({
      slip_id: issueModal.slip.id,
      inventory_id: issueModal.inventory_id,
      quantity: issueModal.quantity,
      mode: issueModal.mode,
      operator: issueModal.operator,
      cut_plan: issueModal.cut_plan,
    })
    flash(result.message, result.ok)
    if (result.ok) {
      issueModal.show = false
      await reload()
    }
  } finally {
    busy.value = false
  }
}

function openRework(issue: IssueRecord) {
  reworkModal.issue = issue
  reworkModal.action = '返工锯改'
  reworkModal.target_inventory_id = null
  reworkModal.reason = ''
  reworkModal.show = true
}

async function submitRework() {
  if (!reworkModal.issue) return
  busy.value = true
  try {
    const result = await createRework({
      issue_id: reworkModal.issue.id,
      action: reworkModal.action,
      target_inventory_id: reworkModal.action === '调领重配' ? reworkModal.target_inventory_id : null,
      reason: reworkModal.reason,
      operator: reworkModal.operator,
    })
    flash(result.message, result.ok)
    if (result.ok) {
      reworkModal.show = false
      await reload()
    }
  } finally {
    busy.value = false
  }
}

async function downloadBatch(batchNo: string) {
  try {
    await downloadBatchMaterial(batchNo)
    flash(`批次 ${batchNo} 材料单已开始下载`, true)
  } catch (error) {
    flash(error instanceof Error ? error.message : '材料单下载失败', false)
  }
}

onMounted(reload)
</script>

<style scoped>
.zone-page { display: flex; flex-direction: column; gap: 18px; }
.zone-section {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
}
.zone-section h3 { margin: 0 0 12px; font-size: 16px; }
.zone-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: 14px;
  margin-bottom: 14px;
}
.zone-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px;
  background: #fafdfb;
}
.zone-card h4 { margin: 0 0 6px; }
.hint { font-size: 12px; color: var(--muted); margin: 0 0 10px; line-height: 1.5; }
.create-field textarea, .create-field select {
  width: 100%;
  font: inherit;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
}
.num-cell { font-family: "IBM Plex Mono", monospace; text-align: right; }
.unit-badge {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 999px;
  background: #e6ede7;
  color: #344e40;
  font-size: 12px;
  white-space: nowrap;
}
.status-badge { padding: 2px 8px; border-radius: 999px; font-size: 12px; white-space: nowrap; }
.status-open { background: #dcfce7; color: #166534; }
.status-closed { background: #fee2e2; color: #991b1b; }
.status-done { background: #e0e7ff; color: #3730a3; }
.reason-cell { max-width: 260px; font-size: 12px; line-height: 1.5; }
.reason-cell em { display: block; color: #991b1b; font-style: normal; margin-top: 2px; }
.notice-text { color: #166534; background: #f0fdf4; border: 1px solid #bbf7d0; padding: 8px 12px; border-radius: 8px; }
</style>
