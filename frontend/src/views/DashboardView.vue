<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, CircleAlert, FileCheck2, FolderKanban, Plus, ScanSearch, Sparkles } from '@lucide/vue'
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
  <div>
    <PageHeader eyebrow="采购工作总览" title="上午好，采购管理员" description="从采购需求到合规审查，所有智能体结论均需人工复核。">
      <button class="button primary" @click="router.push('/projects/new')"><Plus :size="18" /> 新建采购项目</button>
    </PageHeader>

    <section class="hero-panel">
      <div class="hero-copy"><span class="hero-kicker"><Sparkles :size="15" /> 三智能体协同工作流</span><h3>让每一个参数都有依据，每一项风险都能追溯</h3><p>围绕医院采购项目，连续完成市场调研、招标文件编制和合法合规检测。</p></div>
      <div class="workflow-strip">
        <div><span>01</span><strong>市场调研</strong><small>产品对比与来源佐证</small></div><ArrowRight :size="18" />
        <div><span>02</span><strong>文件编制</strong><small>提炼多产品共性参数</small></div><ArrowRight :size="18" />
        <div><span>03</span><strong>合规检测</strong><small>风险定位与修改建议</small></div>
      </div>
    </section>

    <section class="metric-grid">
      <article class="metric-card"><span class="metric-icon blue"><FolderKanban :size="21" /></span><div><small>采购项目</small><strong>{{ workspace.projects.length }}</strong><p>浏览器工作台项目</p></div></article>
      <article class="metric-card"><span class="metric-icon green"><FileCheck2 :size="21" /></span><div><small>已完成任务</small><strong>{{ completedTasks }}</strong><p>含调研、编制与检测</p></div></article>
      <article class="metric-card"><span class="metric-icon amber"><CircleAlert :size="21" /></span><div><small>待人工复核</small><strong>{{ riskTasks }}</strong><p>建议优先处理高风险项</p></div></article>
      <article class="metric-card"><span class="metric-icon violet"><ScanSearch :size="21" /></span><div><small>已解析资料</small><strong>{{ workspace.documents.length }}</strong><p>DOCX 与 PDF 文档</p></div></article>
    </section>

    <section class="content-grid two-one">
      <div class="panel">
        <div class="panel-heading"><div><h3>最近项目</h3><p>继续处理采购流程中的未完成事项</p></div><button class="text-button" @click="router.push('/projects')">查看全部 <ArrowRight :size="15" /></button></div>
        <div v-if="activeProjects.length" class="project-list">
          <button v-for="project in activeProjects" :key="project.id" class="project-row" @click="router.push(`/projects/${project.id}`)">
            <span class="project-avatar">{{ project.title.slice(0, 1) }}</span>
            <div><strong>{{ project.title }}</strong><small>{{ project.department || '未指定科室' }} · {{ project.category || '货物采购' }}</small></div>
            <StatusBadge :status="project.stage === 'review' ? 'needs_review' : 'running'" :label="project.stage === 'review' ? '合规复核' : '流程进行中'" />
            <time>{{ formatDate(project.updatedAt) }}</time><ArrowRight :size="17" />
          </button>
        </div>
        <EmptyState v-else title="还没有采购项目" description="新建项目后，可在统一流程中调用三个专项智能体。"><button class="button primary small" @click="router.push('/projects/new')">新建项目</button></EmptyState>
      </div>
      <div class="panel">
        <div class="panel-heading"><div><h3>最近任务</h3><p>真实后端任务执行记录</p></div></div>
        <div v-if="workspace.tasks.length" class="compact-list">
          <div v-for="task in workspace.tasks.slice(0, 5)" :key="task.id" class="compact-row"><span class="mini-dot"></span><div><strong>{{ taskTypeLabel[task.task_type] }}</strong><small>{{ formatDate(task.updated_at || task.savedAt) }}</small></div><StatusBadge :status="task.status" /></div>
        </div>
        <EmptyState v-else title="暂无智能体任务" description="任务执行后会在这里显示状态与结果。" />
      </div>
    </section>
  </div>
</template>
