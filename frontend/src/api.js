export async function api(path, { method = 'GET', body } = {}) {
  const token = localStorage.getItem('token')
  const res = await fetch(`/api${path}`, {
    method,
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (res.status === 401 && !path.startsWith('/auth')) {
    localStorage.removeItem('token')
    window.location.href = '/login'
  }
  const data = res.headers.get('content-type')?.includes('json') ? await res.json() : await res.text()
  if (!res.ok) throw new Error(errorText(data))
  return data
}

function errorText(data) {
  if (typeof data?.detail === 'string') return data.detail
  if (Array.isArray(data?.detail)) return data.detail.map(d => d.msg.replace(/^Value error, /, '')).join('; ')
  return 'Ошибка запроса'
}

export async function download(path, filename) {
  const res = await fetch(`/api${path}`, { headers: { Authorization: `Bearer ${localStorage.getItem('token')}` } })
  const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(await res.blob()), download: filename })
  a.click()
}

export const emptyGroup = () => ({ acceptor: '', anchor: '', useDates: false, date_from: '', date_to: '', siteIds: [] })

export const getCart = () => JSON.parse(localStorage.getItem('cart') || 'null')
export const setCart = cart => localStorage.setItem('cart', JSON.stringify(cart))
export const clearCart = () => localStorage.removeItem('cart')

export const STATUS = {
  awaiting_payment: 'Ожидает оплаты', paid: 'Оплачен', in_progress: 'В работе', done: 'Выполнен',
  cancelled: 'Отменён', expired: 'Истёк срок оплаты',
}
export const ITEM_STATUS = { pending: 'Ожидает', placed: 'Размещена', unavailable: 'Нет возможности' }
export const fmtDate = d => (d ? new Date(d).toLocaleDateString('ru-RU') : '')
export const fmtNum = n => (n || 0).toLocaleString('ru-RU')
