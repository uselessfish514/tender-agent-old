<script setup>
import { computed, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft, CircleAlert, Database, ExternalLink, FileSearch, FileUp,
  Globe2, LoaderCircle, Plus, RotateCcw, Search, Trash2,
} from '@lucide/vue'
import PageHeader from '../components/PageHeader.vue'
import StatusBadge from '../components/StatusBadge.vue'
import ArtifactDownloads from '../components/ArtifactDownloads.vue'
import { api, waitForTask } from '../services/api'
import {
  attachProjectTask, getProject, recordDocument, recordTask, workspace,
} from '../state/workspace'

const route = useRoute()
const router = useRouter()
const project = computed(() => getProject(route.params.id))
const busy = ref(false)
const uploadBusy = ref(false)
const error = ref('')
const taskStatus = ref('')
const resultBundle = ref(project.value?.tasks?.market_research?.result || null)
const uploadedDocs = ref(workspace.documents.filter((item) => item.projectId === route.params.id))
const weights = reactive({ price: 40, performance: 40, service: 20, adjustment_reason: '' })
const candidates = reactive([])

const weightTotal = computed(() => weights.price + weights.performance + weights.service)
const research = computed(() => resultBundle.value?.result?.web_research || {})
const sources = computed(() => resultBundle.value?.result?.evidence || [])
const webSources = computed(() => sources.value.filter((item) => item.url))
const documentSources = computed(() => sources.value.filter((item) => !item.url))
const historicalTransactions = computed(
  () => resultBundle.value?.result?.historical_transactions || [],
)
const researchModeLabel = computed(() => ({
  disabled: '自动检索未启用',
  deterministic_tools: '自动搜索已完成',
  langchain_tool_agent: '智能检索与抽取已完成',
}[research.value.mode] || '等待调研'))
const sourceTypeLabel = {
  products: '产品型号', vendors: '主流厂商', transactions: '历史成交',
}

function blankCandidate() {
  return {
    product_name: '', vendor_name: '', price: null, performance_score: 80,
    service_score: 80, meets_required: true, parametersText: '',
  }
}

function parseParameters(text) {
  return Object.fromEntries(text.split('\n').map((value) => value.trim()).filter(Boolean).map((line) => {
    const index = line.indexOf('=')
    return index < 0
      ? [line, '是']
      : [line.slice(0, index).trim(), line.slice(index + 1).trim()]
  }))
}

async function upload(event) {
  const files = [...event.target.files]
  if (!files.length) return
  uploadBusy.value = true
  error.value = ''
  try {
    for (const file of files) {
      const document = await api.uploadDocument(file)
      uploadedDocs.value.push(document)
      recordDocument(document, project.value.id)
    }
  } catch (uploadError) {
    error.value = uploadError.message
  } finally {
    uploadBusy.value = false
    event.target.value = ''
  }
}

async function runResearch() {
  if (weightTotal.value !== 100) {
    error.value = '评分权重合计必须为 100%'
    return
  }
  busy.value = true
  error.value = ''
  taskStatus.value = 'pending'
  try {
    const payload = {
      requirement: {
        title: project.value.title,
        functions: project.value.functions || [],
        indicators: project.value.indicators || [],
        budget_min: project.value.budgetMin || null,
        budget_max: project.value.budgetMax || null,
        service_requirements: project.value.serviceRequirements || [],
      },
      document_ids: uploadedDocs.value.map((item) => item.id),
      weights: {
        price: weights.price / 100,
        performance: weights.performance / 100,
        service: weights.service / 100,
        adjustment_reason: weights.adjustment_reason || null,
      },
      candidate_products: candidates.filter((item) => item.product_name && item.vendor_name).map(
        (item) => ({
          product_name: item.product_name,
          vendor_name: item.vendor_name,
          price: item.price || null,
          performance_score: Number(item.performance_score),
          service_score: Number(item.service_score),
          meets_required: item.meets_required,
          parameters: parseParameters(item.parametersText),
          source_document_ids: uploadedDocs.value.map((document) => document.id),
        }),
      ),
    }
    const task = await api.createMarketResearch(payload)
    recordTask(task, project.value.id)
    const bundle = await waitForTask(task.id, (current) => {
      taskStatus.value = current.status
      recordTask(current, project.value.id)
    })
    resultBundle.value = bundle
    recordTask(bundle.task, project.value.id, bundle)
    attachProjectTask(project.value.id, 'market_research', task.id, bundle)
  } catch (runError) {
    error.value = runError.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div v-if="project">
    <PageHeader
      eyebrow="智能体 01"
      title="自动市场调研与产品对比"
      :description="`${project.title} · 自动搜索产品、厂商与历史成交，并结合院内资料形成可追溯对比。`"
    >
      <button class="button ghost" @click="router.push(`/projects/${project.id}`)">
        <ArrowLeft :size="17" /> 项目详情
      </button>
    </PageHeader>

    <div class="notice-bar research-notice">
      <Globe2 :size="17" />
      <strong>自动网络调研</strong>
      <span>任务启动后会自动执行产品、厂商和历史成交三类搜索。公开网页仅作为线索，关键参数和价格仍需人工核验。</span>
    </div>

    <div class="workspace-layout">
      <div class="workspace-primary">
        <section class="panel research-plan">
          <div class="panel-heading">
            <div><span class="section-number">1</span><h3>自动调研范围</h3><p>根据项目名称、功能诉求和关键指标自动生成搜索词。</p></div>
          </div>
          <div class="research-plan-grid">
            <article><Search :size="19" /><div><strong>产品型号检索</strong><small>查找产品、型号、技术参数与生产厂商</small></div></article>
            <article><Globe2 :size="19" /><div><strong>主流厂商检索</strong><small>查找主流品牌、厂商与公开对比资料</small></div></article>
            <article><Database :size="19" /><div><strong>历史成交检索</strong><small>查找中标公告、采购单位与成交价格</small></div></article>
          </div>
        </section>

        <section class="panel form-panel">
          <div class="panel-heading">
            <div><span class="section-number">2</span><h3>院内与厂商资料</h3><p>上传的 DOCX、PDF 会与网络来源一起参与检索和佐证。</p></div>
            <label class="button secondary small upload-button">
              <FileUp :size="16" />{{ uploadBusy ? '正在解析' : '上传资料' }}
              <input type="file" multiple accept=".docx,.pdf" :disabled="uploadBusy" @change="upload" />
            </label>
          </div>
          <div v-if="uploadedDocs.length" class="uploaded-list">
            <div v-for="document in uploadedDocs" :key="document.id">
              <FileUp :size="17" /><div><strong>{{ document.filename }}</strong><small>{{ Math.ceil(document.size_bytes / 1024) }} KB · 已解析</small></div><StatusBadge status="completed" label="可检索" />
            </div>
          </div>
          <p v-else class="inline-empty">未上传本地资料。系统仍会执行网络调研，但建议补充产品彩页、历史采购资料或科室论证材料。</p>
        </section>

        <section class="panel form-panel optional-section">
          <div class="panel-heading">
            <div><span class="section-number">3</span><h3>人工补充候选产品</h3><p>可选。适合补充已知品牌型号或已人工核验的数据，系统会与自动检索结果去重合并。</p></div>
            <button class="button secondary small" @click="candidates.push(blankCandidate())"><Plus :size="16" /> 添加产品</button>
          </div>
          <p v-if="!candidates.length" class="inline-empty">无需预先录入候选产品。配置真实模型后，Agent 可从搜索结果中抽取带来源的候选产品。</p>
          <div v-else class="candidate-list">
            <article v-for="(item, index) in candidates" :key="index" class="candidate-card">
              <header><span>人工候选产品 {{ index + 1 }}</span><label class="check-field"><input v-model="item.meets_required" type="checkbox" /> 已核验满足必达指标</label><button class="icon-button danger-icon" @click="candidates.splice(index, 1)"><Trash2 :size="16" /></button></header>
              <div class="form-grid compact">
                <label class="field"><span>产品名称</span><input v-model="item.product_name" placeholder="品牌与型号" /></label>
                <label class="field"><span>厂商名称</span><input v-model="item.vendor_name" placeholder="生产或供应厂商" /></label>
                <label class="field"><span>参考价格（元）</span><input v-model.number="item.price" type="number" min="0" /></label>
                <label class="field"><span>性能评分</span><input v-model.number="item.performance_score" type="number" min="0" max="100" /></label>
                <label class="field"><span>服务评分</span><input v-model.number="item.service_score" type="number" min="0" max="100" /></label>
                <label class="field span-2"><span>关键参数</span><textarea v-model="item.parametersText" rows="2" placeholder="每行填写 名称=值，例如：&#10;样本位=120&#10;整机质保=3年"></textarea></label>
              </div>
            </article>
          </div>
        </section>
      </div>

      <aside class="workspace-aside">
        <section class="panel sticky-panel">
          <div class="panel-heading"><div><h3>评分权重</h3><p>应用于自动抽取与人工补充的合格产品</p></div><strong :class="['weight-total', { invalid: weightTotal !== 100 }]">{{ weightTotal }}%</strong></div>
          <label class="range-field"><span>价格 <b>{{ weights.price }}%</b></span><input v-model.number="weights.price" type="range" min="0" max="100" /></label>
          <label class="range-field"><span>性能 <b>{{ weights.performance }}%</b></span><input v-model.number="weights.performance" type="range" min="0" max="100" /></label>
          <label class="range-field"><span>服务 <b>{{ weights.service }}%</b></span><input v-model.number="weights.service" type="range" min="0" max="100" /></label>
          <label class="field"><span>调权说明</span><textarea v-model="weights.adjustment_reason" rows="3" placeholder="如偏离 40/40/20 基础权重，请说明原因"></textarea></label>
          <p v-if="error" class="form-error">{{ error }}</p>
          <button class="button primary full" :disabled="busy" @click="runResearch">
            <LoaderCircle v-if="busy" class="spin" :size="18" /><RotateCcw v-else :size="18" />{{ busy ? '正在搜索与分析' : '启动自动市场调研' }}
          </button>
          <div v-if="taskStatus" class="run-status"><StatusBadge :status="taskStatus" /><small>{{ busy ? '正在调用调研工具并汇总来源' : '任务已更新' }}</small></div>
        </section>
      </aside>
    </div>

    <section v-if="resultBundle" class="result-section">
      <div class="result-heading">
        <div><span class="eyebrow">智能体输出</span><h3>市场调研结果</h3><p>{{ resultBundle.result.summary }}</p></div>
        <StatusBadge :status="resultBundle.result.status" />
      </div>

      <div class="research-overview">
        <article class="research-status-card"><span><Globe2 :size="20" /></span><div><small>调研模式</small><strong>{{ researchModeLabel }}</strong></div></article>
        <article><small>搜索调用</small><strong>{{ research.search_queries?.length || 0 }}</strong><span>次</span></article>
        <article><small>可追溯来源</small><strong>{{ sources.length }}</strong><span>条</span></article>
        <article><small>候选产品</small><strong>{{ resultBundle.result.products.length }}</strong><span>个</span></article>
        <article><small>历史成交</small><strong>{{ historicalTransactions.length }}</strong><span>条</span></article>
      </div>

      <div class="panel research-conclusion">
        <div><FileSearch :size="20" /><div><strong>自动调研结论</strong><p>{{ research.conclusion || '未返回自动调研说明。' }}</p></div></div>
        <div v-if="research.errors?.length" class="research-errors"><CircleAlert :size="17" /><span>{{ research.errors.join('；') }}</span></div>
      </div>

      <div class="panel table-panel result-table">
        <table><thead><tr><th>排名</th><th>产品与厂商</th><th>价格</th><th>价格分</th><th>性能分</th><th>服务分</th><th>来源</th><th>综合得分</th></tr></thead>
          <tbody><tr v-for="item in resultBundle.result.products" :key="`${item.vendor_name}-${item.product_name}`"><td><span class="rank-number">{{ item.rank }}</span></td><td><strong>{{ item.product_name }}</strong><small class="cell-sub">{{ item.vendor_name }}</small><small v-if="item.evidence_summary" class="evidence-summary">{{ item.evidence_summary }}</small></td><td>{{ item.price ? `¥${Number(item.price).toLocaleString()}` : '缺失' }}</td><td>{{ item.score_breakdown.price }}</td><td>{{ item.score_breakdown.performance }}</td><td>{{ item.score_breakdown.service }}</td><td><span class="source-count">{{ item.source_urls?.length || item.source_document_ids?.length || 0 }} 项</span></td><td><strong class="score-value">{{ item.total_score }}</strong></td></tr></tbody>
        </table>
        <p v-if="!resultBundle.result.products.length" class="inline-empty result-empty">搜索已执行，但尚未形成可验证候选产品。mock 模式不会把网页摘要直接当成产品；请配置真实模型进行结构化抽取，或人工补充已核验产品。</p>
      </div>

      <div class="result-detail-grid">
        <section class="panel query-panel">
          <div class="panel-heading"><div><h3>搜索执行记录</h3><p>Agent 实际调用的搜索工具与返回数量</p></div></div>
          <div v-if="research.search_queries?.length" class="query-list">
            <div v-for="(query, index) in research.search_queries" :key="`${query.tool}-${index}`"><span>{{ index + 1 }}</span><div><strong>{{ sourceTypeLabel[query.tool?.replace('search_', '')] || query.tool }}</strong><p>{{ query.query }}</p></div><b>{{ query.result_count }} 条</b></div>
          </div>
          <p v-else class="inline-empty">未记录搜索调用，可能是自动网络检索已关闭。</p>
        </section>

        <section class="panel source-panel">
          <div class="panel-heading"><div><h3>网络证据来源</h3><p>点击可打开原始网页进行人工核验</p></div><span class="panel-count">{{ webSources.length }}</span></div>
          <div v-if="webSources.length" class="source-list">
            <a v-for="(source, index) in webSources" :key="`${source.url}-${index}`" :href="source.url" target="_blank" rel="noopener noreferrer">
              <span>{{ sourceTypeLabel[source.source_type] || '公开资料' }}</span><div><strong>{{ source.title || source.url }}</strong><p>{{ source.snippet || '暂无摘要' }}</p><small>{{ source.url }}</small></div><ExternalLink :size="15" />
            </a>
          </div>
          <p v-else class="inline-empty">暂无网络来源。请检查自动检索开关和网络连接。</p>
        </section>
      </div>

      <section v-if="historicalTransactions.length" class="panel table-panel transaction-panel">
        <div class="panel-heading table-heading"><div><h3>历史成交记录</h3><p>成交价格和采购单位来自公开公告，使用前请核验原文。</p></div></div>
        <table><thead><tr><th>产品</th><th>采购单位</th><th>成交价格</th><th>公告日期</th><th>来源</th></tr></thead><tbody><tr v-for="(item, index) in historicalTransactions" :key="`${item.source_url}-${index}`"><td>{{ item.product_name || '未标明' }}</td><td>{{ item.purchaser || '未标明' }}</td><td>{{ item.transaction_price ? `¥${Number(item.transaction_price).toLocaleString()}` : '未披露' }}</td><td>{{ item.announcement_date || '—' }}</td><td><a class="source-link" :href="item.source_url" target="_blank" rel="noopener noreferrer">查看公告 <ExternalLink :size="13" /></a></td></tr></tbody></table>
      </section>

      <div v-if="documentSources.length" class="document-evidence-note">另有 {{ documentSources.length }} 条来源来自已上传文件或院内资料检索。</div>

      <div class="result-bottom">
        <div class="panel"><div class="panel-heading"><div><h3>待人工复核</h3><p>以下事项不会被系统自动判定为最终结论</p></div></div><div class="finding-list"><div v-for="item in resultBundle.result.review_items" :key="item.message" class="finding-row"><StatusBadge :status="item.severity" :label="item.severity === 'high' ? '高风险' : '待确认'" /><div><strong>{{ item.category }}</strong><p>{{ item.message }}</p></div></div><p v-if="!resultBundle.result.review_items.length" class="inline-empty">暂无系统生成的待复核事项。</p></div></div>
        <div class="panel"><div class="panel-heading"><div><h3>报告下载</h3><p>下载结果后仍需履行院内审核程序</p></div></div><ArtifactDownloads :artifacts="resultBundle.artifacts" /></div>
      </div>
    </section>
  </div>
</template>
