<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, FilePenLine, LoaderCircle, Play, ShieldAlert } from '@lucide/vue'
import PageHeader from '../components/PageHeader.vue'
import StatusBadge from '../components/StatusBadge.vue'
import ArtifactDownloads from '../components/ArtifactDownloads.vue'
import EmptyState from '../components/EmptyState.vue'
import { api, waitForTask } from '../services/api'
import { attachProjectTask, getProject, recordTask } from '../state/workspace'

const route=useRoute(); const router=useRouter(); const project=computed(()=>getProject(route.params.id))
const marketTask=computed(()=>project.value?.tasks?.market_research)
const resultBundle=ref(project.value?.tasks?.tender_generation?.result || null)
const busy=ref(false); const error=ref(''); const taskStatus=ref('')
async function generate(){busy.value=true;error.value='';taskStatus.value='pending';try{const task=await api.createTender({market_research_task_id:marketTask.value.id});recordTask(task,project.value.id);const bundle=await waitForTask(task.id,current=>{taskStatus.value=current.status;recordTask(current,project.value.id)});resultBundle.value=bundle;recordTask(bundle.task,project.value.id,bundle);attachProjectTask(project.value.id,'tender_generation',task.id,bundle)}catch(e){error.value=e.message}finally{busy.value=false}}
const sectionEntries=computed(()=>Object.entries(resultBundle.value?.result?.sections || {}))
</script>
<template>
  <div v-if="project">
    <PageHeader eyebrow="智能体 02" title="招标文件编制" :description="`${project.title} · 从市场调研前三产品中提炼共性参数，生成采购人侧草案。`"><button class="button ghost" @click="router.push(`/projects/${project.id}`)"><ArrowLeft :size="17" /> 项目详情</button></PageHeader>
    <div v-if="!marketTask" class="panel prerequisite"><div class="prerequisite-icon"><ShieldAlert :size="28" /></div><div><h3>需要先完成市场调研</h3><p>招标文件智能体必须读取市场调研任务中的产品排名、前三产品和参数佐证。</p></div><button class="button primary" @click="router.push(`/projects/${project.id}/market`)">前往市场调研</button></div>
    <template v-else>
      <div class="source-banner"><div><FilePenLine :size="22" /><span><small>上游任务</small><strong>市场调研 {{ marketTask.id.slice(0,8).toUpperCase() }}</strong></span></div><StatusBadge status="completed" label="结果可用" /><button class="button primary" :disabled="busy" @click="generate"><LoaderCircle v-if="busy" class="spin" :size="18" /><Play v-else :size="18" />{{ busy?'正在生成草案':'生成招标文件草案' }}</button></div>
      <p v-if="error" class="form-error standalone">{{ error }}</p><div v-if="taskStatus && busy" class="center-status"><StatusBadge :status="taskStatus" /><span>正在读取调研结果、提炼共性参数并进行排他性预检…</span></div>
      <EmptyState v-if="!resultBundle && !busy" title="尚未生成招标文件草案" description="智能体将按照采购项目需求和市场调研结果生成结构化章节。" />
      <section v-if="resultBundle" class="editor-shell">
        <aside class="document-outline"><span class="eyebrow">章节目录</span><button v-for="([title],index) in sectionEntries" :key="title"><span>{{ String(index+1).padStart(2,'0') }}</span>{{ title }}</button></aside>
        <div class="document-canvas"><header><span>智能生成草案 · 需人工复核</span><h2>{{ project.title }} 招标文件草案</h2><p>采购人侧文件 · 当前版本 V1</p></header><article v-for="([title,content],index) in sectionEntries" :key="title" class="document-section"><div class="doc-section-number">{{ index+1 }}</div><div><h3>{{ title }}</h3><template v-if="typeof content === 'object'"><div v-for="(value,key) in content" :key="key" class="doc-field"><strong>{{ key }}</strong><p v-if="!Array.isArray(value)">{{ typeof value==='object' ? JSON.stringify(value,null,2) : value || '待补充' }}</p><ul v-else><li v-for="item in value" :key="JSON.stringify(item)">{{ typeof item==='object' ? `${item.name} ${item.operator} ${item.target}${item.unit||''}` : item }}</li><li v-if="!value.length">待补充</li></ul></div></template><p v-else>{{ content }}</p></div></article></div>
        <aside class="evidence-panel"><div class="panel-heading"><div><h3>参数依据</h3><p>来自前三产品共同参数</p></div></div><div class="common-param-list"><div v-for="(value,key) in resultBundle.result.common_parameters" :key="key"><span>{{ key }}</span><strong>{{ value }}</strong></div><p v-if="!Object.keys(resultBundle.result.common_parameters).length" class="inline-empty">未提取到三家产品共同参数。</p></div><div class="risk-summary"><h4>覆盖情况</h4><strong>{{ resultBundle.result.vendor_coverage_count }} 家</strong><p>原则上至少三家产品应实质性满足核心需求。</p></div><div class="finding-list compact"><div v-for="item in resultBundle.result.review_items" :key="item.message" class="finding-row"><StatusBadge :status="item.severity" /><div><strong>{{ item.category }}</strong><p>{{ item.message }}</p></div></div></div><ArtifactDownloads :artifacts="resultBundle.artifacts" /></aside>
      </section>
    </template>
  </div>
</template>
