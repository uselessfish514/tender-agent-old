<script setup>
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, Plus, Search } from '@lucide/vue'
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import { workspace } from '../state/workspace'
import { formatDate, formatMoney } from '../utils/format'

const router = useRouter()
const query = ref('')
const filtered = computed(() => workspace.projects.filter((item) => `${item.title}${item.department}${item.owner}`.toLowerCase().includes(query.value.toLowerCase())))
const stageLabels = { requirement: '需求确认', market: '市场调研', tender: '文件编制', review: '合规复核' }
</script>
<template>
  <div>
    <PageHeader eyebrow="全流程管理" title="采购项目" description="以项目为主线管理资料、智能体任务、风险和交付产物。"><button class="button primary" @click="router.push('/projects/new')"><Plus :size="18" /> 新建项目</button></PageHeader>
    <div class="toolbar"><label class="search-box"><Search :size="18" /><input v-model="query" placeholder="搜索项目名称、科室或负责人" /></label><span class="toolbar-count">共 {{ filtered.length }} 个项目</span></div>
    <div v-if="filtered.length" class="table-panel">
      <table><thead><tr><th>项目名称</th><th>申请科室</th><th>采购类型</th><th>预算上限</th><th>当前阶段</th><th>负责人</th><th>更新时间</th><th></th></tr></thead>
        <tbody><tr v-for="project in filtered" :key="project.id" @click="router.push(`/projects/${project.id}`)"><td><strong>{{ project.title }}</strong><small class="cell-sub">编号 {{ project.id.slice(0, 8).toUpperCase() }}</small></td><td>{{ project.department || '—' }}</td><td>{{ project.category }}</td><td>{{ formatMoney(project.budgetMax) }}</td><td><span class="stage-pill">{{ stageLabels[project.stage] }}</span></td><td>{{ project.owner || '未指定' }}</td><td>{{ formatDate(project.updatedAt) }}</td><td><ArrowRight :size="17" /></td></tr></tbody>
      </table>
    </div>
    <EmptyState v-else title="没有匹配的采购项目" description="调整搜索条件，或新建第一个采购项目。"><button class="button primary small" @click="router.push('/projects/new')">新建项目</button></EmptyState>
  </div>
</template>
