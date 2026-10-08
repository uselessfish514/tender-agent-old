<script setup>
import { Download, FileJson, FileText } from '@lucide/vue'
import { api } from '../services/api'
defineProps({ artifacts: { type: Array, default: () => [] } })
const iconFor = (kind) => kind === 'json' ? FileJson : FileText
</script>
<template>
  <div class="artifact-list">
    <a v-for="item in artifacts" :key="item.id" class="artifact-item" :href="api.artifactUrl(item.download_url)" target="_blank" rel="noopener">
      <component :is="iconFor(item.kind)" :size="20" /><div><strong>{{ item.kind.toUpperCase() }} 文件</strong><small>智能体任务产物</small></div><Download :size="17" />
    </a>
  </div>
</template>
