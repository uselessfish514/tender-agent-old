import { createRouter, createWebHistory } from 'vue-router'
import DashboardView from './views/DashboardView.vue'
import ProjectsView from './views/ProjectsView.vue'
import NewProjectView from './views/NewProjectView.vue'
import ProjectDetailView from './views/ProjectDetailView.vue'
import MarketResearchView from './views/MarketResearchView.vue'
import TenderGenerationView from './views/TenderGenerationView.vue'
import ComplianceReviewView from './views/ComplianceReviewView.vue'
import DocumentsView from './views/DocumentsView.vue'
import KnowledgeBaseView from './views/KnowledgeBaseView.vue'
import TasksView from './views/TasksView.vue'
import SettingsView from './views/SettingsView.vue'

const routes = [
  { path: '/', name: 'dashboard', component: DashboardView, meta: { title: '工作台' } },
  { path: '/projects', name: 'projects', component: ProjectsView, meta: { title: '采购项目' } },
  { path: '/projects/new', name: 'new-project', component: NewProjectView, meta: { title: '新建采购项目' } },
  { path: '/projects/:id', name: 'project-detail', component: ProjectDetailView, meta: { title: '项目详情' } },
  { path: '/projects/:id/market', name: 'market', component: MarketResearchView, meta: { title: '市场调研' } },
  { path: '/projects/:id/tender', name: 'tender', component: TenderGenerationView, meta: { title: '招标文件编制' } },
  { path: '/projects/:id/review', name: 'review', component: ComplianceReviewView, meta: { title: '合规检测' } },
  { path: '/documents', name: 'documents', component: DocumentsView, meta: { title: '文档中心' } },
  { path: '/knowledge', name: 'knowledge', component: KnowledgeBaseView, meta: { title: '知识库' } },
  { path: '/tasks', name: 'tasks', component: TasksView, meta: { title: '任务与审计' } },
  { path: '/settings', name: 'settings', component: SettingsView, meta: { title: '系统管理' } },
]

export default createRouter({ history: createWebHistory(), routes })
