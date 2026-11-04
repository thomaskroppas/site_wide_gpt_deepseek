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
  if (!res.ok) throw new Error(errorText(await res.json().catch(() => null)))  // иначе JSON ошибки скачается как CSV
  const href = URL.createObjectURL(await res.blob())
  Object.assign(document.createElement('a'), { href, download: filename }).click()
  setTimeout(() => URL.revokeObjectURL(href), 0)
}

export const emptyGroup = () => ({ acceptor: '', anchor: '', useDates: false, date_from: '', date_to: '', siteIds: [] })

// Черновики и корзина живут в localStorage под ключом конкретного пользователя и с ограниченным сроком жизни,
// чтобы выбор одной учётки не всплывал у другой и брошенный выбор не висел вечно.
let uid = 'anon'
export const setStorageUser = id => { uid = id ?? 'anon' }
const HOUR = 3600000
export const TTL = { cart: 72 * HOUR, draft: 2 * HOUR }
// valid — проверка формы данных: старая или битая запись не должна ронять страницу
export function load(name, valid = () => true) {
  const key = `${name}:${uid}`
  try {
    const v = JSON.parse(localStorage.getItem(key) || 'null')
    if (v && v.exp > Date.now() && valid(v.data)) return v.data
  } catch { /* битый JSON — считаем, что данных нет */ }
  localStorage.removeItem(key)
  return null
}
export const save = (name, data, ttl) => localStorage.setItem(`${name}:${uid}`, JSON.stringify({ data, exp: Date.now() + ttl }))
export const drop = name => localStorage.removeItem(`${name}:${uid}`)

for (const k of ['cart', 'planDraft']) localStorage.removeItem(k) // старые общие ключи без привязки к пользователю

const isIds = a => Array.isArray(a) && a.every(Number.isInteger)
export const validGroups = gs => Array.isArray(gs) && gs.length > 0
  && gs.every(g => g && typeof g.acceptor === 'string' && typeof g.anchor === 'string' && isIds(g.siteIds))
export const validIds = isIds
const validCart = c => c && ['sites', 'groups', 'auto'].includes(c.mode) && validGroups(c.groups) && (c.mode !== 'sites' || isIds(c.siteIds))
export const getCart = () => load('cart', validCart)
export const setCart = cart => save('cart', cart, TTL.cart)
export const clearCart = () => drop('cart')
export const cartCount = c => !c ? 0 : c.mode === 'sites' ? c.siteIds.length
  : c.groups.reduce((s, g) => s + (c.mode === 'auto' ? +g.count || 0 : g.siteIds.length), 0)
export const linkPrice = (config, mode) => (mode === 'auto' ? config.price_auto : config.price_per_link)
// для показа: запятая и 4 знака, чтобы 30.755 не читалось как 30 755; копируем с точкой — её принимают все кошельки
export const fmtUsdt = v => Number(v).toFixed(4).replace('.', ',')

export const STATUS = {
  awaiting_payment: 'Ожидает оплаты', paid: 'Оплачен', in_progress: 'В работе', done: 'Выполнен',
  cancelled: 'Отменён', expired: 'Истёк срок оплаты',
}
export const ITEM_STATUS = { pending: 'Ожидает', placed: 'Размещена', unavailable: 'Нет возможности' }
export const fmtDate = d => (d ? new Date(d).toLocaleDateString('ru-RU') : '')
export const fmtNum = n => (n || 0).toLocaleString('ru-RU')
