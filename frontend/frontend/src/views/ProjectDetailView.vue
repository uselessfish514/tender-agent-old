<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, Building2, CalendarDays, CircleCheck, CircleDot, ClipboardList, FileSearch, Scale, WalletCards } from '@lucide/vue'
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import StatusBadge from '../components/StatusBadge.vue'
import { getProject } from '../state/workspace'
import { formatDate, formatMoney } from '../utils/format'

const route = useRoute(); const router = useRouter()
const project = computed(() => getProject(route.params.id))
const stages = computed(() => project.value ? [
  { key: 'requirement', title: '需求确认', desc: '采购需求与关键指标', done: true },
  { key: 'market_research', title: '市场调研', desc: '产品对比、评分与来源佐证', to: `/projects/${project.value.id}/market`, done: !!project.value.tasks.market_research },
  { key: 'tender_generation', title: '招标文件编制', desc: '共性参数与章节草案', to: `/projects/${project.value.id}/tender`, done: !!project.value.tasks.tender_generation },
  { key: 'compliance_review', title: '合规检测', desc: '风险分级与修改建议', to: `/projects/${project.value.id}/review`, done: !!project.value.tasks.compliance_review },
] : [])
</script>
<template>
  <div v-if="project">
    <PageHeader eyebrow="采购项目详情" :title="project.title" description="所有智能体结果均需经业务、采购或法务人员确认后使用。"><button class="button primary" @click="router.push(`/projects/${project.id}/market`)">继续项目 <ArrowRight :size="17" /></button></PageHeader>
    <div class="project-meta-bar"><div><Building2 :size="17" /><span>申请科室</span><strong>{{ project.department || '未指定' }}</strong></div><div><WalletCards :size="17" /><span>预算上限</span><strong>{{ formatMoney(project.budgetMax) }}</strong></div><div><ClipboardList :size="17" /><span>采购类型</span><strong>{{ project.category }}</strong></div><div><CalendarDays :size="17" /><span>最近更新</span><strong>{{ formatDate(project.updatedAt) }}</strong></div></div>
    <section class="panel process-panel"><div class="panel-heading"><div><h3>项目流程</h3><p>按顺序完成三类智能体任务，确保输入和证据连续传递。</p></div></div><div class="process-track"><button v-for="(item,index) in stages" :key="item.key" :class="['process-stage',{ done:item.done }]" :disabled="!item.to" @click="item.to && router.push(item.to)"><span class="process-number"><CircleCheck v-if="item.done" :size="19" /><CircleDot v-else :size="19" /></span><div><small>阶段 {{ index+1 }}</small><strong>{{ item.title }}</strong><p>{{ item.desc }}</p></div><ArrowRight v-if="item.to" :size="17" /></button></div></section>
    <section class="content-grid two-one">
      <div class="panel"><div class="panel-heading"><div><h3>采购需求概览</h3><p>当前项目的结构化输入</p></div></div><div class="requirement-block"><h4>功能诉求</h4><ul v-if="project.functions?.length"><li v-for="item in project.functions" :key="item">{{ item }}</li></ul><p v-else class="muted">未填写功能诉求</p></div><div class="requirement-block"><h4>关键指标</h4><div class="tag-list"><span v-for="item in project.indicators" :key="item.name" class="requirement-tag">{{ item.name }} {{ item.operator }} {{ item.target }}{{ item.unit }} <b>{{ item.required ? '必达' : '加分' }}</b></span><span v-if="!project.indicators?.length" class="muted">未设置指标</span></div></div><div class="requirement-block"><h4>服务要求</h4><ul v-if="project.serviceRequirements?.length"><li v-for="item in project.serviceRequirements" :key="item">{{ item }}</li></ul><p v-else class="muted">未填写服务要求</p></div></div>
      <div class="panel"><div class="panel-heading"><div><h3>任务状态</h3><p>项目关联的真实后端任务</p></div></div><div class="task-status-list"><div v-for="stage in stages.slice(1)" :key="stage.key"><span :class="['task-stage-icon',{ done:stage.done }]"><component :is="stage.key === 'market_research' ? FileSearch : Scale" :size="17" /></span><div><strong>{{ stage.title }}</strong><small>{{ stage.done ? '已有可用结果' : '尚未执行' }}</small></div><StatusBadge :status="stage.done ? 'completed' : 'pending'" /></div></div></div>
    </section>
  </div>
  <EmptyState v-else title="项目不存在" description="该项目可能只保存在另一浏览器中，或本地记录已被清除。"><button class="button primary small" @click="router.push('/projects')">返回项目列表</button></EmptyState>
</template>
