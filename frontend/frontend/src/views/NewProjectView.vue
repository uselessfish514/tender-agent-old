<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowLeft, ArrowRight, Check, Plus, Trash2 } from '@lucide/vue'
import PageHeader from '../components/PageHeader.vue'
import { addProject } from '../state/workspace'

const router = useRouter()
const step = ref(1)
const form = reactive({ title: '', department: '', owner: '', category: '医疗设备', budgetMin: null, budgetMax: null, functionsText: '', serviceText: '', indicators: [{ name: '', operator: '>=', target: '', unit: '', required: true }] })
const error = ref('')
function next() { if (!form.title.trim()) { error.value = '请填写采购项目名称'; return } error.value = ''; step.value += 1 }
function addIndicator() { form.indicators.push({ name: '', operator: '>=', target: '', unit: '', required: true }) }
function submit() {
  const project = addProject({ ...form, functions: form.functionsText.split('\n').map(v => v.trim()).filter(Boolean), serviceRequirements: form.serviceText.split('\n').map(v => v.trim()).filter(Boolean), indicators: form.indicators.filter(v => v.name && v.target !== '') })
  router.push(`/projects/${project.id}`)
}
</script>
<template>
  <div class="narrow-page">
    <PageHeader eyebrow="采购项目" title="新建采购项目" description="先建立项目档案，再进入市场调研与文件编制流程。"><button class="button ghost" @click="router.push('/projects')"><ArrowLeft :size="17" /> 返回</button></PageHeader>
    <div class="stepper"><div v-for="item in 3" :key="item" :class="['step', { active: step >= item, current: step === item }]"><span><Check v-if="step > item" :size="14" /><template v-else>{{ item }}</template></span><div><strong>{{ ['基本信息', '采购需求', '确认创建'][item-1] }}</strong><small>{{ ['确定项目归属', '录入指标与服务要求', '核对项目内容'][item-1] }}</small></div></div></div>
    <form class="form-card" @submit.prevent="submit">
      <template v-if="step === 1">
        <div class="form-section-title"><span>01</span><div><h3>项目基本信息</h3><p>用于建立院内采购项目档案。</p></div></div>
        <div class="form-grid"><label class="field span-2"><span>项目名称 <b>*</b></span><input v-model="form.title" placeholder="例如：检验科全自动生化分析仪采购" /></label><label class="field"><span>申请科室</span><input v-model="form.department" placeholder="例如：检验科" /></label><label class="field"><span>项目负责人</span><input v-model="form.owner" placeholder="姓名" /></label><label class="field"><span>采购类型</span><select v-model="form.category"><option>医疗设备</option><option>医用耗材</option><option>信息化服务</option><option>工程项目</option><option>其他服务</option></select></label><label class="field"><span>预算下限（元）</span><input v-model.number="form.budgetMin" type="number" min="0" /></label><label class="field"><span>预算上限（元）</span><input v-model.number="form.budgetMax" type="number" min="0" /></label></div>
        <p v-if="error" class="form-error">{{ error }}</p><div class="form-actions"><button type="button" class="button primary" @click="next">下一步 <ArrowRight :size="17" /></button></div>
      </template>
      <template v-else-if="step === 2">
        <div class="form-section-title"><span>02</span><div><h3>采购需求</h3><p>结构化需求会直接传给市场调研智能体。</p></div></div>
        <div class="form-grid"><label class="field span-2"><span>功能诉求</span><textarea v-model="form.functionsText" rows="4" placeholder="每行填写一项，例如：&#10;支持急诊样本优先检测&#10;具备自动复检能力"></textarea></label><label class="field span-2"><span>服务与维保要求</span><textarea v-model="form.serviceText" rows="3" placeholder="每行填写一项，例如：三年整机质保"></textarea></label></div>
        <div class="subsection-heading"><div><h4>关键指标</h4><p>区分必达项与加分项，避免无依据的排他参数。</p></div><button type="button" class="button secondary small" @click="addIndicator"><Plus :size="16" /> 添加指标</button></div>
        <div class="indicator-list"><div v-for="(item, index) in form.indicators" :key="index" class="indicator-row"><input v-model="item.name" placeholder="指标名称" /><select v-model="item.operator"><option>&gt;=</option><option>&lt;=</option><option>=</option><option>contains</option></select><input v-model="item.target" placeholder="目标值" /><input v-model="item.unit" placeholder="单位" /><label class="check-field"><input v-model="item.required" type="checkbox" /> 必达</label><button type="button" class="icon-button danger-icon" :disabled="form.indicators.length === 1" @click="form.indicators.splice(index,1)"><Trash2 :size="16" /></button></div></div>
        <div class="form-actions split"><button type="button" class="button ghost" @click="step--"><ArrowLeft :size="17" /> 上一步</button><button type="button" class="button primary" @click="step++">核对信息 <ArrowRight :size="17" /></button></div>
      </template>
      <template v-else>
        <div class="form-section-title"><span>03</span><div><h3>确认创建</h3><p>项目创建后仍可在市场调研页面调整指标和候选产品。</p></div></div>
        <div class="review-summary"><div><small>项目名称</small><strong>{{ form.title }}</strong></div><div><small>申请科室</small><strong>{{ form.department || '未填写' }}</strong></div><div><small>采购类型</small><strong>{{ form.category }}</strong></div><div><small>关键指标</small><strong>{{ form.indicators.filter(v => v.name).length }} 项</strong></div><div class="span-2"><small>重要说明</small><p>智能体输出仅作为采购立项、文件编制和合规审查的辅助材料，不替代采购委员会、法务或采购管理部门的最终判断。</p></div></div>
        <div class="form-actions split"><button type="button" class="button ghost" @click="step--"><ArrowLeft :size="17" /> 上一步</button><button type="submit" class="button primary"><Check :size="17" /> 创建并进入项目</button></div>
      </template>
    </form>
  </div>
</template>
