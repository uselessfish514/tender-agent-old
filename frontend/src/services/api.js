const API_BASE = import.meta.env.VITE_API_BASE_URL || ''

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, options)
  if (!response.ok) {
    let message = `请求失败（${response.status}）`
    try {
      const data = await response.json()
      message = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail || data)
    } catch {
      // Keep the HTTP fallback message when the response is not JSON.
    }
    throw new Error(message)
  }
  return response.json()
}

export const api = {
  health: () => request('/api/v1/health'),
  uploadDocument(file) {
    const body = new FormData()
    body.append('file', file)
    return request('/api/v1/documents', { method: 'POST', body })
  },
  getDocument: (id) => request(`/api/v1/documents/${id}`),
  createMarketResearch: (payload) => request('/api/v1/tasks/market-research', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  }),
  createTender: (payload) => request('/api/v1/tasks/tender-generation', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  }),
  createComplianceReview: (payload) => request('/api/v1/tasks/compliance-review', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  }),
  getTask: (id) => request(`/api/v1/tasks/${id}`),
  getTaskResult: (id) => request(`/api/v1/tasks/${id}/result`),
  artifactUrl: (url) => `${API_BASE}${url}`,
}

export async function waitForTask(taskId, onUpdate, timeoutMs = 180000) {
  const startedAt = Date.now()
  while (Date.now() - startedAt < timeoutMs) {
    const task = await api.getTask(taskId)
    onUpdate?.(task)
    if (!['pending', 'running'].includes(task.status)) {
      if (task.status === 'failed') throw new Error(task.error || '任务执行失败')
      return api.getTaskResult(taskId)
    }
    await new Promise((resolve) => window.setTimeout(resolve, 900))
  }
  throw new Error('任务仍在执行，可前往“任务与审计”页面继续查看。')
}
