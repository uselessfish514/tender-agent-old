export function formatDate(value) {
  if (!value) return '—'
  return new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }).format(new Date(value))
}

export function formatMoney(value) {
  if (value === null || value === undefined || value === '') return '未设置'
  return new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY', maximumFractionDigits: 0 }).format(Number(value))
}

export const taskTypeLabel = {
  market_research: '市场调研', tender_generation: '招标文件编制', compliance_review: '合规检测',
}

export const statusLabel = {
  pending: '等待执行', running: '正在执行', completed: '已完成', needs_review: '待人工复核', failed: '执行失败',
}

export function statusTone(status) {
  return status === 'failed' || status === 'high' ? 'danger'
    : status === 'needs_review' || status === 'medium' ? 'warning'
      : status === 'completed' || status === 'low' ? 'success' : 'info'
}
