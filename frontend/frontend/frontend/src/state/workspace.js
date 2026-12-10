import { computed, reactive } from 'vue'

const STORAGE_KEY = 'tender-agent-workspace-v1'

function loadState() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}')
    return { projects: saved.projects || [], tasks: saved.tasks || [], documents: saved.documents || [] }
  } catch {
    return { projects: [], tasks: [], documents: [] }
  }
}

export const workspace = reactive(loadState())

function persist() {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(workspace))
}

export function newId() {
  return crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`
}

export function addProject(project) {
  workspace.projects.unshift({
    id: newId(), createdAt: new Date().toISOString(), updatedAt: new Date().toISOString(),
    stage: 'requirement', tasks: {}, documents: [], ...project,
  })
  persist()
  return workspace.projects[0]
}

export function getProject(id) {
  return workspace.projects.find((item) => item.id === id)
}

export function updateProject(id, patch) {
  const project = getProject(id)
  if (!project) return
  Object.assign(project, patch, { updatedAt: new Date().toISOString() })
  persist()
}

export function recordDocument(document, projectId) {
  const entry = { ...document, projectId, savedAt: new Date().toISOString() }
  const existing = workspace.documents.findIndex((item) => item.id === document.id)
  if (existing >= 0) workspace.documents.splice(existing, 1, entry)
  else workspace.documents.unshift(entry)
  const project = getProject(projectId)
  if (project && !project.documents.includes(document.id)) project.documents.push(document.id)
  persist()
}

export function recordTask(task, projectId, result = undefined) {
  const entry = { ...task, projectId, savedAt: new Date().toISOString() }
  if (result !== undefined) entry.result = result
  const existing = workspace.tasks.findIndex((item) => item.id === task.id)
  if (existing >= 0) workspace.tasks.splice(existing, 1, { ...workspace.tasks[existing], ...entry })
  else workspace.tasks.unshift(entry)
  persist()
}

export function attachProjectTask(projectId, type, taskId, result) {
  const project = getProject(projectId)
  if (!project) return
  project.tasks[type] = { id: taskId, result, updatedAt: new Date().toISOString() }
  project.stage = type === 'market_research' ? 'market' : type === 'tender_generation' ? 'tender' : 'review'
  project.updatedAt = new Date().toISOString()
  persist()
}

export const openReviewCount = computed(() => workspace.tasks.filter((task) => task.status === 'needs_review').length)

/** 清空浏览器端的项目/任务/文档缓存，回到全新工作区（不影响后端库）。 */
export function resetWorkspace() {
  workspace.projects.splice(0, workspace.projects.length)
  workspace.tasks.splice(0, workspace.tasks.length)
  workspace.documents.splice(0, workspace.documents.length)
  localStorage.removeItem(STORAGE_KEY)
}
