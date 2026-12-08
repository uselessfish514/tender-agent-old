<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, FileUp, LoaderCircle, Play, SearchCheck } from '@lucide/vue'
import PageHeader from '../components/PageHeader.vue'
import StatusBadge from '../components/StatusBadge.vue'
import ArtifactDownloads from '../components/ArtifactDownloads.vue'
import { api, waitForTask } from '../services/api'
import { attachProjectTask, getProject, recordDocument, recordTask } from '../state/workspace'

const route = useRoute()
const router = useRouter()
const project = computed(() => getProject(route.params.id))
const tenderTask = computed(() => project.value?.tasks?.tender_generation)

const sourceMode = ref(tenderTask.value ? 'generated' : 'upload')
const uploaded = ref(null)
const vendorCount = ref(3)
const busy = ref(false)
const uploadBusy = ref(false)
const error = ref('')
const taskStatus = ref('')
const resultBundle = ref(project.value?.tasks?.compliance_review?.result || null)
const selectedFinding = ref(0)

async function upload(event) {
  const file = event.target.files[0]
  if (!file) return
  uploadBusy.value = true
  error.value = ''
  try {
    uploaded.value = await api.uploadDocument(file)
    recordDocument(uploaded.value, project.value.id)
  } catch (e) {
    error.value = e.message
  } finally {
    uploadBusy.value = false
    event.target.value = ''
  }
}

async function review() {
  if (sourceMode.value === 'generated' && !tenderTask.value) {
    error.value = '请先生成招标文件，或改为上传文件检测'
    return
  }
  if (sourceMode.value === 'upload' && !uploaded.value) {
    error.value = '请先上传待检测的 DOCX 或 PDF 文件'
    return
  }
  busy.value = true
  error.value = ''
  taskStatus.value = 'pending'
  try {
    const payload = sourceMode.value === 'generated'
      ? { generation_task_id: tenderTask.value.id }
      : { document_id: uploaded.value.id, vendor_coverage_count: Number(vendorCount.value) }
    const task = await api.createComplianceReview(payload)
    recordTask(task, project.value.id)
    const bundle = await waitForTask(task.id, current => {
      taskStatus.value = current.status
      recordTask(current, project.value.id)
    })
    resultBundle.value = bundle
    recordTask(bundle.task, project.value.id, bundle)
    attachProjectTask(project.value.id, 'compliance_review', task.id, bundle)
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

const activeFinding = computed(() => resultBundle.value?.result?.findings?.[selectedFinding.value])
</script>

<template>
  <div v-if="project" class="container">
    <PageHeader
      eyebrow="智能体 03"
      title="招标文件合法合规检测"
      :description="`${project.title} · 识别不合理限制、参数排他、厂商覆盖不足等风险`"
    >
      <button class="btn-ghost" @click="router.push(`/projects/${project.id}`)">
        <ArrowLeft :size="17" /> 项目详情
      </button>
    </PageHeader>

    <!-- 检测来源卡片 -->
    <section class="panel source-panel">
      <div class="panel-heading">
        <span class="step-indicator">1</span>
        <div>
          <h3>选择检测来源</h3>
          <p>检测系统生成草案，或上传本地招标文件。</p>
        </div>
      </div>

      <div class="segmented-control">
        <button :class="{active: sourceMode === 'generated'}" :disabled="!tenderTask" @click="sourceMode='generated'">
          系统生成草案
        </button>
        <button :class="{active: sourceMode === 'upload'}" @click="sourceMode='upload'">
          上传招标文件
        </button>
      </div>

      <div v-if="sourceMode === 'generated'" class="source-row">
        <SearchCheck :size="20" class="icon-blue"/>
        <div>
          <small>已选择上游任务</small>
          <strong v-if="tenderTask">招标文件草案 {{ tenderTask.id.slice(0,8).toUpperCase() }}</strong>
          <strong v-else>暂无招标文件草案</strong>
        </div>
      </div>

      <div v-else class="upload-row">
        <label class="upload-label">
          <FileUp :size="24" />
          <span>
            <strong>{{ uploaded?.filename || (uploadBusy ? '正在解析文件' : '点击上传待检测文件') }}</strong>
            <small>支持 DOCX、PDF</small>
          </span>
          <input type="file" accept=".docx,.pdf" :disabled="uploadBusy" @change="upload" />
        </label>
        <div class="vendor-input-wrap">
          <span>可满足厂商或产品数量</span>
          <input v-model.number="vendorCount" type="number" min="0" />
        </div>
      </div>

      <p v-if="error" class="error-text">{{ error }}</p>
      <button class="btn-primary" :disabled="busy" @click="review">
        <LoaderCircle v-if="busy" class="spin" :size="18" />
        <Play v-else :size="18" />
        {{ busy ? '正在执行合规检测' : '开始合规检测' }}
      </button>
    </section>

    <!-- 运行中状态提示 -->
    <div v-if="taskStatus && busy" class="status-notice">
      <StatusBadge :status="taskStatus" />
      <span>正在运行确定性规则、敏感词扫描和语义审查…</span>
    </div>

    <!-- 检测结果区域 -->
    <section v-if="resultBundle" class="result-panel">
      <!-- 风险概览指标行（压缩面积） -->
      <div class="risk-summary">
        <div class="summary-text">
          <span class="eyebrow">检测摘要</span>
          <h3>{{ resultBundle.result.status === 'needs_review' ? '发现需要人工复核的风险' : '未发现高风险规则命中' }}</h3>
          <p>{{ resultBundle.result.summary }}</p>
        </div>
        <div class="risk-metrics">
          <div class="risk-card high">
            <small>高风险</small>
            <strong>{{ resultBundle.result.risk_counts.high }}</strong>
          </div>
          <div class="risk-card medium">
            <small>中风险</small>
            <strong>{{ resultBundle.result.risk_counts.medium }}</strong>
          </div>
          <div class="risk-card low">
            <small>低风险</small>
            <strong>{{ resultBundle.result.risk_counts.low }}</strong>
          </div>
        </div>
        <ArtifactDownloads :artifacts="resultBundle.artifacts" />
      </div>

      <!-- 风险清单 + 详情双栏 -->
      <div class="risk-workspace">
        <aside class="risk-sidebar">
          <header>
            <h3>风险清单</h3>
            <span>{{ resultBundle.result.findings.length }} 项</span>
          </header>
          <button
            v-for="(item, index) in resultBundle.result.findings"
            :key="item.rule_id"
            :class="{active: selectedFinding === index}"
            @click="selectedFinding = index"
            class="risk-list-item"
          >
            <StatusBadge :status="item.severity" :label="item.severity==='high'?'高':item.severity==='medium'?'中':'低'" />
            <div>
              <strong>{{ item.category }}</strong>
              <small>{{ item.location }}</small>
            </div>
          </button>
          <p v-if="!resultBundle.result.findings.length" class="empty-tip">本次规则检测未发现风险项。</p>
        </aside>

        <main class="risk-detail">
          <div v-if="activeFinding">
            <div class="detail-header">
              <div>
                <StatusBadge :status="activeFinding.severity" />
                <h3>{{ activeFinding.category }}</h3>
              </div>
              <span class="rule-id">{{ activeFinding.rule_id }}</span>
            </div>
            <div class="detail-block">
              <small>条款位置</small>
              <p class="plain-text">{{ activeFinding.location }}</p>
            </div>
            <div class="detail-block">
              <small>原文或问题描述</small>
              <blockquote>{{ activeFinding.original_text }}</blockquote>
            </div>
            <div class="detail-block">
              <small>风险说明</small>
              <p class="plain-text">{{ activeFinding.explanation }}</p>
            </div>
            <div class="detail-block suggestion">
              <small>修改建议</small>
              <p class="plain-text">{{ activeFinding.suggestion }}</p>
            </div>
            <div class="action-row">
              <button class="btn-secondary">标记已阅</button>
              <button class="btn-primary">记录人工处理意见</button>
            </div>
          </div>
          <div v-else class="empty-detail">
            <SearchCheck :size="42" class="icon-blue" />
            <h3>暂无风险项</h3>
            <p>该结果仅代表当前规则未命中，仍应履行人工复核程序。</p>
          </div>
        </main>
      </div>
    </section>
  </div>
</template>

<style scoped>
.container {
  padding: 20px 24px;
  max-width: 1400px;
  margin: 0 auto;
  font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', 'Segoe UI', Roboto, sans-serif;
  color: #1d1d1f;
  background-color: #f5f5f7;
}

.panel {
  background: rgba(255,255,255,0.72);
  backdrop-filter: blur(18px);
  border-radius: 20px;
  padding: 18px;
  margin: 14px 0;
  box-shadow: 0 4px 16px rgba(0,0,0,0.05);
  border: 1px solid rgba(255,255,255,0.8);
}
.panel-heading {
  display: flex;
  align-items: flex-start;
  gap:12px;
  margin-bottom: 16px;
}
.step-indicator {
  width:28px;
  height:28px;
  border-radius: 50%;
  background:#007aff;
  color:#fff;
  display:grid;
  place-items:center;
  flex-shrink:0;
  font-weight:500;
  font-size:14px;
}
.panel-heading h3 {
  margin:0;
  font-size:17px;
  font-weight:600;
}
.panel-heading p {
  margin:3px 0 0;
  color:#86868b;
  font-size:12px;
}

/* Apple 分段控制器 */
.segmented-control {
  display: inline-flex;
  border:1px solid #d2d2d7;
  border-radius:10px;
  overflow:hidden;
  margin-bottom:16px;
}
.segmented-control button {
  border:none;
  background:transparent;
  padding:7px 14px;
  font-size:13px;
  cursor:pointer;
  transition: 0.2s ease;
}
.segmented-control button.active {
  background:#007aff;
  color:white;
}
.segmented-control button:disabled {
  opacity:0.45;
  cursor:not-allowed;
}

/* 上传区域字体缩小 */
.source-row, .upload-row {
  padding:12px;
  border-radius:12px;
  background: rgba(246,246,248,0.65);
  display:flex;
  align-items:center;
  gap:12px;
  margin-bottom:14px;
  flex-wrap:wrap;
}
.icon-blue {
  color:#007aff;
  flex-shrink:0;
}
.source-row small, .upload-row small {
  display:block;
  color:#86868b;
  font-size:11px;
}
.source-row strong, .upload-row strong {
  color:#1d1d1f;
  font-weight:500;
  font-size:13px;
}

.upload-label {
  display:flex;
  align-items:center;
  gap:10px;
  cursor:pointer;
  font-size:13px;
}
.upload-label input {
  display:none;
}
.vendor-input-wrap {
  display:flex;
  align-items:center;
  gap:8px;
  margin-top:10px;
  font-size:12px;
}
.vendor-input-wrap input {
  width:72px;
  padding:6px 8px;
  border-radius:8px;
  border:1px solid #d2d2d7;
  outline:none;
  font-size:12px;
}
.vendor-input-wrap input:focus {
  border-color:#007aff;
}

.error-text {
  color:#ff3b30;
  font-size:12px;
  margin:0 0 14px;
}

/* Apple 按钮 */
.btn-primary {
  display:inline-flex;
  align-items:center;
  gap:6px;
  background:#007aff;
  color:#fff;
  border:none;
  padding:8px 16px;
  border-radius:10px;
  font-weight:500;
  font-size:14px;
  cursor:pointer;
  transition: background 0.2s ease;
}
.btn-primary:hover { background:#0066dd; }
.btn-primary:disabled { opacity:0.6; cursor:not-allowed; }
.btn-secondary {
  padding:8px 16px;
  border-radius:10px;
  border:1px solid #d2d2d7;
  background:#f5f5f7;
  font-weight:500;
  font-size:14px;
  cursor:pointer;
}
.btn-ghost {
  display:inline-flex;
  align-items:center;
  gap:4px;
  color:#007aff;
  background:transparent;
  border:none;
  font-size:13px;
  font-weight:500;
  cursor:pointer;
}
.spin {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.status-notice {
  display:flex;
  align-items:center;
  gap:8px;
  margin:12px 0;
  color:#6e6e73;
  font-size:13px;
}

/* 结果卡片 */
.result-panel {
  background: rgba(255,255,255,0.72);
  backdrop-filter: blur(18px);
  border-radius: 20px;
  padding:16px; /* 整体卡片内边距减少，压缩检测摘要区域高度 */
  box-shadow:0 4px 16px rgba(0,0,0,0.05);
  border:1px solid rgba(255,255,255,0.8);
}
.risk-summary {
  display:grid;
  grid-template-columns: 1.1fr 0.9fr auto;
  gap:14px;
  margin-bottom:16px; /* 摘要区域底部间距压缩 */
  align-items:stretch;
}
.eyebrow {
  font-size:11px;
  color:#86868b;
  font-weight:500;
}
.summary-text h3 {
  margin:2px 0 4px;
  font-size:15px; /* 检测摘要标题继续缩小 */
  font-weight:600;
  line-height:1.3;
}
.summary-text p {
  color:#6e6e73;
  font-size:11px; /* 摘要描述缩小 */
  margin:0;
  line-height:1.35;
}
.risk-metrics {
  display:grid;
  grid-template-columns: repeat(3, 1fr);
  gap:8px;
}
.risk-card {
  background:rgba(246,246,248,0.65);
  border-radius:12px;
  padding:10px; /* 风险指标卡片内边距减小，缩小整块摘要面积 */
  text-align:center;
}
.risk-card.high small { color:#ff3b30; }
.risk-card.medium small { color:#ff9500; }
.risk-card.low small { color:#34c759; }
.risk-card small {
  display:block;
  font-size:11px;
  color:#86868b;
  margin-bottom:2px;
}
.risk-card strong {
  font-size:20px;
  font-weight:600;
  color:#1d1d1f;
}

/* 风险双栏布局 */
.risk-workspace {
  display:grid;
  grid-template-columns: 300px 1fr;
  gap:16px;
}
.risk-sidebar {
  background:rgba(246,246,248,0.65);
  border-radius:14px;
  padding:14px;
}
.risk-sidebar header {
  display:flex;
  justify-content:space-between;
  align-items:center;
  margin-bottom:12px;
}
.risk-sidebar h3 {
  margin:0;
  font-size:15px;
  font-weight:600;
}
.risk-sidebar > header span {
  color:#86868b;
  font-size:12px;
}
.risk-list-item {
  width:100%;
  text-align:left;
  border:none;
  background:transparent;
  border-radius:10px;
  padding:10px;
  margin-bottom:5px;
  cursor:pointer;
  transition: background 0.2s;
  display:flex;
  align-items:center;
  gap:8px;
}
.risk-list-item.active {
  background:#e8f0fe;
}
.risk-list-item:hover:not(.active) {
  background:rgba(232,232,238,0.6);
}
.risk-list-item div strong {
  display:block;
  font-weight:500;
  font-size:13px;
}
.risk-list-item div small {
  color:#86868b;
  font-size:11px;
}
.empty-tip {
  color:#86868b;
  font-size:12px;
  margin-top:8px;
}

.risk-detail {
  background:rgba(246,246,248,0.65);
  border-radius:14px;
  padding:16px;
}
.detail-header {
  display:flex;
  justify-content:space-between;
  align-items:flex-start;
  margin-bottom:16px;
}
.detail-header h3 {
  margin:4px 0 0;
  font-size:16px;
  font-weight:600;
}
.rule-id {
  color:#86868b;
  font-size:12px;
}
.detail-block {
  margin-bottom:14px;
}
.detail-block small {
  display:block;
  color:#86868b;
  font-size:12px;
  margin-bottom:4px;
}
.plain-text {
  margin:0;
  color:#1d1d1f;
  line-height:1.4;
  font-size:13px;
}
blockquote {
  margin:0;
  padding:10px;
  background:#fff;
  border-radius:8px;
  border-left:3px solid #007aff;
  line-height:1.4;
  font-size:13px;
}
.suggestion p {
  color:#0066dd;
}
.action-row {
  display:flex;
  gap:10px;
  margin-top:18px;
}
.empty-detail {
  height:100%;
  min-height:240px;
  display:flex;
  flex-direction:column;
  align-items:center;
  justify-content:center;
  color:#86868b;
  gap:10px;
  text-align:center;
}
.empty-detail h3 {
  margin:0;
  color:#1d1d1f;
  font-weight:600;
  font-size:17px;
}

/* 响应式适配 */
@media (max-width:1200px) {
  .risk-summary {
    grid-template-columns: 1fr;
  }
  .risk-workspace {
    grid-template-columns:1fr;
  }
}
@media (max-width:640px) {
  .container { padding:16px; }
  .risk-metrics { grid-template-columns:1fr; }
}
</style>
