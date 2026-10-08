<script setup>
import { onMounted, ref } from 'vue'
import { CheckCircle2, Database, KeyRound, Network, ShieldCheck } from '@lucide/vue'
import PageHeader from '../components/PageHeader.vue'
import StatusBadge from '../components/StatusBadge.vue'
import { api } from '../services/api'
const health=ref(null);const error=ref('');onMounted(async()=>{try{health.value=await api.health()}catch(e){error.value=e.message}})
const items=[{icon:Database,title:'知识库管理',desc:'法规政策、产品参数、历史采购案例',state:'待后端接口'}, {icon:ShieldCheck,title:'规则库管理',desc:'硬规则、软规则与语义规则版本',state:'待后端接口'}, {icon:KeyRound,title:'用户与权限',desc:'科室、角色、数据范围和审计权限',state:'待后端接口'}, {icon:Network,title:'模型与部署',desc:'多模型路由、私有化部署与密钥配置',state:'后端环境配置'}]
</script>
<template><div><PageHeader eyebrow="配置中心" title="系统管理" description="当前版本展示系统连接状态，并预留商业化部署所需的管理能力。"/><section class="panel health-card"><div><span class="health-icon"><CheckCircle2 :size="24"/></span><div><small>FastAPI 服务状态</small><h3>{{ health?'后端服务连接正常':'正在检测后端服务' }}</h3><p v-if="health">应用：{{ health.app }} · 模型模式：{{ health.llm_mode }}</p><p v-else-if="error" class="form-error">{{ error }}</p></div></div><StatusBadge :status="health?'completed':'pending'" :label="health?'运行正常':'检测中'"/></section><div class="settings-grid"><article v-for="item in items" :key="item.title" class="settings-card"><span><component :is="item.icon" :size="23"/></span><div><h3>{{ item.title }}</h3><p>{{ item.desc }}</p></div><em>{{ item.state }}</em></article></div><div class="notice-bar commercial"><strong>产品化说明</strong><span>当前后端未提供账号、组织、项目持久化、知识库管理、规则管理和人工审核处理接口，因此这些页面仅作为信息架构预留。</span></div></div></template>
