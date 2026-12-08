<script setup>
import { computed, ref } from 'vue'
import { FileText, Search } from '@lucide/vue'
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import StatusBadge from '../components/StatusBadge.vue'
import { workspace } from '../state/workspace'
import { formatDate } from '../utils/format'
const query=ref('');const filtered=computed(()=>workspace.documents.filter(v=>v.filename.toLowerCase().includes(query.value.toLowerCase())));const projectName=id=>workspace.projects.find(v=>v.id===id)?.title||'未关联项目'
</script>
<template><div><PageHeader eyebrow="资料资产" title="文档中心" description="显示通过当前浏览器上传到后端并成功解析的 DOCX、PDF 文档。"/><div class="toolbar"><label class="search-box"><Search :size="18"/><input v-model="query" placeholder="搜索文件名"/></label><span class="toolbar-count">共 {{ filtered.length }} 份资料</span></div><div v-if="filtered.length" class="document-grid"><article v-for="doc in filtered" :key="doc.id" class="document-card"><div class="document-icon"><FileText :size="24"/></div><div><strong>{{ doc.filename }}</strong><small>{{ projectName(doc.projectId) }}</small></div><StatusBadge status="completed" label="已解析"/><dl><div><dt>文件类型</dt><dd>{{ doc.filename.split('.').pop().toUpperCase() }}</dd></div><div><dt>文件大小</dt><dd>{{ Math.ceil(doc.size_bytes/1024) }} KB</dd></div><div><dt>上传时间</dt><dd>{{ formatDate(doc.created_at||doc.savedAt) }}</dd></div></dl><span class="document-id">{{ doc.id }}</span></article></div><EmptyState v-else title="暂无文档记录" description="请在市场调研或合规检测页面上传 DOCX、PDF 资料。"/></div></template>
