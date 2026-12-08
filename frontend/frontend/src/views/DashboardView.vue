<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, CircleAlert, FileCheck2, FolderKanban, Plus, ScanSearch } from '@lucide/vue'
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import StatusBadge from '../components/StatusBadge.vue'
import { workspace } from '../state/workspace'
import { formatDate, taskTypeLabel } from '../utils/format'

const router = useRouter()
const activeProjects = computed(() => workspace.projects.slice(0, 5))
const completedTasks = computed(() => workspace.tasks.filter((item) => item.status === 'completed').length)
const riskTasks = computed(() => workspace.tasks.filter((item) => item.status === 'needs_review').length)
</script>

<template>
  <div class="dashboard-container">
    <PageHeader
      eyebrow="采购工作总览"
      title="上午好，采购管理员"
      description="所有智能体输出结论均需人工复核。"
    >
      <button class="btn-primary" @click="router.push('/projects/new')">
        <Plus :size="18" /> 新建采购项目
      </button>
    </PageHeader>

    <!-- 指标卡片区域 -->
    <section class="metric-grid">
      <article class="metric-card">
        <span class="metric-icon blue"><FolderKanban :size="21" /></span>
        <div>
          <small>采购项目</small>
          <strong>{{ workspace.projects.length }}</strong>
        </div>
      </article>
      <article class="metric-card">
        <span class="metric-icon green"><FileCheck2 :size="21" /></span>
        <div>
          <small>已完成任务</small>
          <strong>{{ completedTasks }}</strong>
        </div>
      </article>
      <article class="metric-card">
        <span class="metric-icon amber"><CircleAlert :size="21" /></span>
        <div>
          <small>待人工复核</small>
          <strong>{{ riskTasks }}</strong>
        </div>
      </article>
      <article class="metric-card">
        <span class="metric-icon violet"><ScanSearch :size="21" /></span>
        <div>
          <small>已解析资料</small>
          <strong>{{ workspace.documents.length }}</strong>
        </div>
      </article>
    </section>

    <!-- 主内容双栏 -->
    <section class="content-grid two-one">
      <div class="panel">
        <div class="panel-heading">
          <h3>最近项目</h3>
          <button class="text-btn" @click="router.push('/projects')">
            查看全部 <ArrowRight :size="15" />
          </button>
        </div>
        <div v-if="activeProjects.length" class="project-list">
          <button
            v-for="project in activeProjects"
            :key="project.id"
            class="project-row"
            @click="router.push(`/projects/${project.id}`)"
          >
            <span class="project-avatar">{{ project.title.slice(0, 1) }}</span>
            <div>
              <strong>{{ project.title }}</strong>
              <small>{{ project.department || '未指定科室' }}</small>
            </div>
            <StatusBadge
              :status="project.stage === 'review' ? 'needs_review' : 'running'"
              :label="project.stage === 'review' ? '合规复核' : '进行中'"
            />
            <time>{{ formatDate(project.updatedAt) }}</time>
            <ArrowRight :size="17" />
          </button>
        </div>
        <EmptyState v-else title="暂无采购项目" description="点击上方按钮创建新项目">
          <button class="btn-primary small" @click="router.push('/projects/new')">新建项目</button>
        </EmptyState>
      </div>

      <div class="panel">
        <div class="panel-heading">
          <h3>最近任务</h3>
        </div>
        <div v-if="workspace.tasks.length" class="compact-list">
          <div v-for="task in workspace.tasks.slice(0, 5)" :key="task.id" class="compact-row">
            <span class="mini-dot"></span>
            <div>
              <strong>{{ taskTypeLabel[task.task_type] }}</strong>
              <small>{{ formatDate(task.updated_at || task.savedAt) }}</small>
            </div>
            <StatusBadge :status="task.status" />
          </div>
        </div>
        <EmptyState v-else title="暂无智能体任务" description="执行任务后记录将展示于此" />
      </div>
    </section>
  </div>
</template>

<style scoped>
.dashboard-container {
  padding: 28px 32px;
  max-width: 1400px;
  margin: 0 auto;
  font-family: -apple-system, BlinkMacSystemFont, 'SF Pro Display', 'Segoe UI', Roboto, sans-serif;
  color: #1d1d1f;
  background-color: #f5f5f7;
}

/* 指标卡片网格 */
.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
  margin: 20px 0 24px;
}
.metric-card {
  background: rgba(255,255,255,0.72);
  backdrop-filter: blur(18px);
  border-radius: 20px;
  padding: 20px;
  box-shadow: 0 4px 16px rgba(0,0,0,0.05);
  border: 1px solid rgba(255,255,255,0.8);
  display: flex;
  align-items: flex-start;
  gap: 14px;
}
.metric-icon {
  width: 38px;
  height: 38px;
  border-radius: 12px;
  display: grid;
  place-items: center;
}
.metric-icon.blue { background: #e8f0fe; color:#007aff; }
.metric-icon.green { background: #e6f7ef; color:#34c759; }
.metric-icon.amber { background: #fff4e5; color:#ff9500; }
.metric-icon.violet { background: #f3efff; color:#af52de; }

.metric-card small {
  display: block;
  font-size: 13px;
  color: #86868b;
  margin-bottom: 4px;
}
.metric-card strong {
  font-size: 26px;
  font-weight: 600;
  color: #1d1d1f;
  line-height: 1;
}

/* 双栏面板 */
.content-grid.two-one {
  display: grid;
  grid-template-columns: 2fr 1fr;
  gap: 16px;
}
.panel {
  background: rgba(255,255,255,0.72);
  backdrop-filter: blur(18px);
  border-radius: 20px;
  padding: 22px;
  box-shadow: 0 4px 16px rgba(0,0,0,0.05);
  border: 1px solid rgba(255,255,255,0.8);
}
.panel-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 18px;
}
.panel-heading h3 {
  font-size: 18px;
  font-weight: 600;
  margin: 0;
}

/* 项目列表 */
.project-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.project-row {
  width: 100%;
  display: flex;
  align-items: center;
  gap:14px;
  padding:13px 16px;
  border-radius:14px;
  background: rgba(246,246,248,0.65);
  border: none;
  cursor: pointer;
  transition: background 0.2s ease;
  text-align: left;
}
.project-row:hover {
  background: rgba(238,238,242,0.85);
}
.project-avatar {
  width:36px;
  height:36px;
  border-radius:10px;
  background:#e8f0fe;
  color:#007aff;
  display:grid;
  place-items:center;
  font-weight:600;
}
.project-row div strong {
  display:block;
  font-weight:500;
}
.project-row div small {
  color:#86868b;
  font-size:12px;
}
.project-row time {
  margin-left:auto;
  color:#86868b;
  font-size:13px;
}

/* 任务列表 */
.compact-list {
  display:flex;
  flex-direction:column;
  gap:10px;
}
.compact-row {
  display:flex;
  align-items:center;
  gap:12px;
  padding:10px 12px;
  border-radius:12px;
  background: rgba(246,246,248,0.65);
}
.mini-dot {
  width:8px;
  height:8px;
  border-radius:50%;
  background:#007aff;
}
.compact-row div strong {
  display:block;
  font-weight:500;
  font-size:14px;
}
.compact-row div small {
  color:#86868b;
  font-size:12px;
}

/* Apple 按钮 */
.btn-primary {
  display:inline-flex;
  align-items:center;
  gap:6px;
  background:#007aff;
  color:#fff;
  border:none;
  padding:9px 16px;
  border-radius:12px;
  font-weight:500;
  cursor:pointer;
  transition: background 0.2s ease;
}
.btn-primary:hover { background:#0066dd; }
.btn-primary.small {
  padding:7px 12px;
  font-size:13px;
}
.text-btn {
  display:inline-flex;
  align-items:center;
  gap:4px;
  color:#007aff;
  background:transparent;
  border:none;
  font-size:14px;
  font-weight:500;
  cursor:pointer;
}
.text-btn:hover { text-decoration:underline; }

/* 响应式 */
@media (max-width:1100px) {
  .metric-grid { grid-template-columns: repeat(2,1fr); }
  .content-grid.two-one { grid-template-columns:1fr; }
}
@media (max-width:640px) {
  .dashboard-container { padding:20px; }
  .metric-grid { grid-template-columns:1fr; }
}
</style>
