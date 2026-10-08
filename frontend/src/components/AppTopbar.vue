<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { Bell, CircleHelp, UserRound } from '@lucide/vue'
import { openReviewCount } from '../state/workspace'

const route = useRoute()
const title = computed(() => route.meta.title || '招采智审平台')
</script>

<template>
  <header class="topbar">
    <div><span class="topbar-eyebrow">市第一人民医院 · 采购管理中心</span><h1>{{ title }}</h1></div>
    <div class="topbar-actions">
      <button class="icon-button" title="帮助"><CircleHelp :size="19" /></button>
      <button class="icon-button notification" title="待办"><Bell :size="19" /><b v-if="openReviewCount">{{ openReviewCount }}</b></button>
      <div class="user-chip"><span><UserRound :size="17" /></span><div><strong>采购管理员</strong><small>系统管理员</small></div></div>
    </div>
  </header>
</template>
