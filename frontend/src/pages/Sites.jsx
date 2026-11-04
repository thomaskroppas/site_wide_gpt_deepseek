import { useState } from 'react'
import { NavLink, useNavigate } from 'react-router-dom'
import { emptyGroup, getCart, setCart } from '../api'
import { useApp } from '../App'
import SitePicker, { useSites } from '../components/SitePicker'

export default function Sites({ articles }) {
  return (
    <>
      <div className="page-head">
        <h1>Каталог сайтов</h1>
        <div className="tabs inline">
          <NavLink to="/sites">Сквозные ссылки</NavLink>
          <NavLink to="/articles">Статьи <span className="tag">в разработке</span></NavLink>
        </div>
      </div>
      {articles ? (
        <div className="card center empty">
          <h2>Размещение статей — в разработке</h2>
          <p className="muted">Скоро здесь можно будет заказать статьи на сайтах из каталога. Пока доступны сквозные ссылки.</p>
          <NavLink to="/sites" className="btn primary">К сквозным ссылкам</NavLink>
        </div>
      ) : <SitewideCatalog />}
    </>
  )
}

function SitewideCatalog() {
  const { config, refreshCart } = useApp()
  const nav = useNavigate()
  const sites = useSites()
  const cart = getCart()
  const [selected, setSelected] = useState(cart?.mode === 'sites' ? cart.siteIds : [])
  const enough = selected.length >= config.min_links

  const order = () => {
    if (cart?.mode === 'groups' && !confirm('В корзине уже есть заказ «Сначала акцепторы». Заменить его?')) return
    setCart({ mode: 'sites', siteIds: selected, groups: cart?.mode === 'sites' ? cart.groups : [emptyGroup()] })
    refreshCart()
    nav('/cart')
  }

  if (!sites) return <div className="muted">Загрузка сайтов…</div>
  return (
    <>
      <SitePicker sites={sites} selected={selected} onChange={setSelected} />
      <div className="sticky-bar">
        <span>Выбрано <b>{selected.length}</b> · ${selected.length * config.price_per_link}
          {!enough && <span className="muted"> · минимум {config.min_links}</span>}</span>
        <button className="btn primary" disabled={!enough} onClick={order}>Заказать</button>
      </div>
    </>
  )
}
