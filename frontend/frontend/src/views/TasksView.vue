<script setup>
import { ref } from 'vue'
import { RefreshCw } from '@lucide/vue'
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import StatusBadge from '../components/StatusBadge.vue'
import { api } from '../services/api'
import { recordTask, workspace } from '../state/workspace'
import { formatDate, taskTypeLabel } from '../utils/format'
const refreshing=ref('');async function refresh(task){refreshing.value=task.id;try{const latest=await api.getTask(task.id);recordTask(latest,task.projectId)}finally{refreshing.value=''}}
</script>
<template><div><PageHeader eyebrow="运行追溯" title="任务与审计" description="查看本浏览器发起的智能体任务，追踪任务类型、状态和执行时间。"/><div v-if="workspace.tasks.length" class="table-panel"><table><thead><tr><th>任务类型</th><th>任务 ID</th><th>关联项目</th><th>状态</th><th>创建时间</th><th>更新时间</th><th></th></tr></thead><tbody><tr v-for="task in workspace.tasks" :key="task.id"><td><strong>{{ taskTypeLabel[task.task_type]||task.task_type }}</strong></td><td><code>{{ task.id }}</code></td><td>{{ workspace.projects.find(v=>v.id===task.projectId)?.title||'—' }}</td><td><StatusBadge :status="task.status"/></td><td>{{ formatDate(task.created_at) }}</td><td>{{ formatDate(task.updated_at||task.savedAt) }}</td><td><button class="icon-button" :disabled="refreshing===task.id" title="刷新任务状态" @click="refresh(task)"><RefreshCw :class="{spin:refreshing===task.id}" :size="16"/></button></td></tr></tbody></table></div><EmptyState v-else title="暂无任务记录" description="开始市场调研、招标文件生成或合规检测后，任务会显示在这里。"/></div></template>
