import { ask } from '../components/Dialog'
import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { TTL, cartCount, drop, emptyGroup, getCart, load, save, setCart, validIds } from '../api'
import { useApp } from '../App'
import SitePicker, { useSites } from '../components/SitePicker'

export default function Sites() {
  return (
    <>
      <div className="page-head"><h1>Каталог сайтов</h1></div>
      <SitewideCatalog />
    </>
  )
}

function SitewideCatalog() {
  const { config, refreshCart } = useApp()
  const nav = useNavigate()
  const sites = useSites()
  const cart = getCart()
  // «Изменить выбор» из корзины правит её содержимое; обычный заход — свой черновик, который добавится к корзине
  const editing = useLocation().state?.edit && cart?.mode === 'sites'
  const [selected, setSelected] = useState(() => (editing ? cart.siteIds : load('sitesDraft', validIds)) || [])
  useEffect(() => { if (!editing) save('sitesDraft', selected, TTL.draft) }, [selected, editing])
  const merged = cart?.mode === 'sites' && !editing ? [...new Set([...cart.siteIds, ...selected])] : selected
  const enough = merged.length >= config.min_links

  const order = async () => {
    if (cart && cart.mode !== 'sites' && cartCount(cart) && !(await ask('В корзине уже есть другой заказ. Заменить его?'))) return
    setCart({ mode: 'sites', siteIds: merged, groups: cart?.mode === 'sites' ? cart.groups : [emptyGroup()] })
    if (!editing) drop('sitesDraft')
    refreshCart()
    nav('/cart')
  }

  if (!sites) return <div className="muted">Загрузка сайтов…</div>
  return (
    <>
      <SitePicker sites={sites} selected={selected} onChange={setSelected} />
      <div className="sticky-bar">
        <span>Выбрано <b>{selected.length}</b> · ${selected.length * config.price_per_link}
          {merged.length > selected.length && <span className="muted"> · в корзине станет {merged.length}</span>}
          {!enough && <span className="muted"> · минимум {config.min_links}</span>}</span>
        <button className="btn primary" disabled={!enough} onClick={order}>Заказать</button>
      </div>
    </>
  )
}
