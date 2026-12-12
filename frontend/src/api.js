let csrf = ''
export async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(`/api${path}`, {
    method,
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(method === 'GET' ? {} : { 'X-CSRF-Token': csrf }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await res.json()
  if (!res.ok) {
    if (res.status === 401 && path !== '/me') window.location.reload()
    throw Object.assign(new Error(errorText(data)), { status: res.status, detail: data.detail })
  }
  if (data.csrf) csrf = data.csrf
  return data
}

function errorText(data) {
  if (typeof data?.detail === 'string') return data.detail
  if (Array.isArray(data?.detail))
    return data.detail.map((d) => d.msg.replace(/^Value error, /, '')).join('; ')
  return 'Ошибка запроса'
}

export async function download(path, filename) {
  const res = await fetch(`/api${path}`, { credentials: 'same-origin' })
  if (!res.ok) throw new Error(errorText(await res.json().catch(() => null))) // иначе JSON ошибки скачается как CSV
  const href = URL.createObjectURL(await res.blob())
  Object.assign(document.createElement('a'), { href, download: filename }).click()
  setTimeout(() => URL.revokeObjectURL(href), 0)
}

export const linkPrice = (config, mode) => (mode === 'auto' ? config.price_auto : config.price_per_link)
// для показа: запятая и 4 знака, чтобы 30.755 не читалось как 30 755; копируем с точкой — её принимают все кошельки
export const fmtUsdt = (v) => Number(v).toFixed(4).replace('.', ',')

export const STATUS = {
  payment_review: 'Проверяется оплата',
  awaiting_payment: 'Ожидает оплаты',
  paid: 'Оплачен',
  in_progress: 'В работе',
  done: 'Выполнен',
  cancelled: 'Отменён',
  expired: 'Истёк срок оплаты',
}
export const ITEM_STATUS = { pending: 'Ожидает', placed: 'Размещена', unavailable: 'Нет возможности' }
export const fmtDate = (d) => (d ? new Date(d).toLocaleDateString('ru-RU') : '')
export const fmtNum = (n) => (n || 0).toLocaleString('ru-RU')
