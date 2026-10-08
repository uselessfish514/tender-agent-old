<script setup>
import { useRoute } from 'vue-router'
import { LayoutDashboard, FolderKanban, ClipboardCheck, FileStack, BookOpen, ScrollText, Settings, ShieldCheck } from '@lucide/vue'

const route = useRoute()
const items = [
  { to: '/', label: '工作台', icon: LayoutDashboard },
  { to: '/projects', label: '采购项目', icon: FolderKanban },
  { to: '/tasks', label: '任务与审计', icon: ClipboardCheck },
  { to: '/documents', label: '文档中心', icon: FileStack },
]
const futureItems = [
  { to: '/settings', label: '知识与规则', icon: BookOpen },
  { to: '/settings', label: '模板管理', icon: ScrollText },
  { to: '/settings', label: '系统管理', icon: Settings },
]
const active = (to) => to === '/' ? route.path === '/' : route.path.startsWith(to)
</script>

<template>
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-mark"><ShieldCheck :size="22" /></div>
      <div><strong>招采智审</strong><span>采购人侧智能工作台</span></div>
    </div>
    <nav class="nav-list">
      <router-link v-for="item in items" :key="item.label" :to="item.to" :class="['nav-item', { active: active(item.to) }]">
        <component :is="item.icon" :size="19" /><span>{{ item.label }}</span>
      </router-link>
      <div class="nav-section">配置中心</div>
      <router-link v-for="item in futureItems" :key="item.label" :to="item.to" :class="['nav-item', { active: item.label === '系统管理' && route.path === '/settings' }]">
        <component :is="item.icon" :size="19" /><span>{{ item.label }}</span>
      </router-link>
    </nav>
    <div class="sidebar-footer">
      <span class="environment-dot"></span>
      <div><strong>院内安全模式</strong><small>数据仅用于辅助决策</small></div>
    </div>
  </aside>
</template>
