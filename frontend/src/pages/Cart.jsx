import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, clearCart, emptyGroup, fmtDate, getCart, setCart } from '../api'
import { useApp } from '../App'
import GroupFields, { groupError, groupPayload } from '../components/GroupFields'
import { useSites } from '../components/SitePicker'

export default function Cart() {
  const { config, refreshCart } = useApp()
  const nav = useNavigate()
  const sites = useSites()
  const [cart, setLocal] = useState(getCart)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const byId = Object.fromEntries((sites || []).map(s => [s.id, s]))
  const save = c => { setCart(c); setLocal(c); refreshCart() }

  const count = !cart ? 0 : cart.mode === 'sites' ? cart.siteIds.length : cart.groups.reduce((s, g) => s + g.siteIds.length, 0)
  if (!count) return (
    <div className="card center empty">
      <h2>Корзина пуста</h2>
      <p className="muted">Выберите сайты в каталоге или начните с акцепторов.</p>
      <div className="row center-row"><Link to="/sites" className="btn primary">Каталог сайтов</Link><Link to="/plan" className="btn">Сначала акцепторы</Link></div>
    </div>
  )

  const buy = async () => {
    const err = cart.groups.map(groupError).find(Boolean) || (count < config.min_links ? `Минимальный заказ — ${config.min_links} ссылок` : '')
    if (err) return setError(err)
    setError(''); setBusy(true)
    try {
      const order = await api('/orders', { method: 'POST', body: { mode: cart.mode, site_ids: cart.siteIds || [], groups: cart.groups.map(groupPayload) } })
      clearCart(); localStorage.removeItem('planDraft'); refreshCart()
      nav(`/orders/${order.id}`)
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }

  const perGroup = cart.mode === 'sites' ? cart.groups.map((_, i) => cart.siteIds.filter((__, k) => k % cart.groups.length === i).length) : null

  return (
    <>
      <div className="page-head"><h1>Корзина</h1></div>
      <div className="cart-layout">
        <div>
          {cart.mode === 'sites' ? (
            <>
              <div className="card">
                <h3>Акцепторы и анкоры</h3>
                <p className="muted small">Выбранные сайты распределятся по акцепторам равномерно.</p>
                {cart.groups.map((g, i) => (
                  <div className="group" key={i}>
                    <div className="group-head">
                      <b>Акцептор {i + 1} <span className="muted">· {perGroup[i]} ссылок</span></b>
                      {cart.groups.length > 1 && <button className="btn ghost sm" onClick={() => save({ ...cart, groups: cart.groups.filter((_, j) => j !== i) })}>Удалить</button>}
                    </div>
                    <GroupFields group={g} onChange={v => save({ ...cart, groups: cart.groups.map((x, j) => (j === i ? v : x)) })} />
                  </div>
                ))}
                <button className="btn ghost wide" disabled={cart.groups.length >= cart.siteIds.length}
                  onClick={() => save({ ...cart, groups: [...cart.groups, emptyGroup()] })}>+ Добавить акцептор</button>
              </div>
              <div className="card">
                <div className="group-head"><h3>Сайты ({cart.siteIds.length})</h3><Link to="/sites" className="btn ghost sm">Изменить выбор</Link></div>
                <div className="chips">
                  {cart.siteIds.map(id => (
                    <span className="chip" key={id}>{byId[id]?.domain || `#${id}`}
                      <button aria-label="Убрать" onClick={() => save({ ...cart, siteIds: cart.siteIds.filter(x => x !== id) })}>×</button>
                    </span>
                  ))}
                </div>
              </div>
            </>
          ) : (
            <>
              {cart.groups.map((g, i) => (
                <div className="card" key={i}>
                  <div className="group-head"><h3>Список {i + 1} <span className="muted">· {g.siteIds.length} ссылок</span></h3></div>
                  <dl className="kv">
                    <dt>Акцептор</dt><dd className="break">{g.acceptor}</dd>
                    <dt>Анкор</dt><dd>{g.anchor}</dd>
                    {g.useDates && <><dt>Период</dt><dd>{fmtDate(g.date_from)} — {fmtDate(g.date_to)}</dd></>}
                  </dl>
                  <div className="chips">{g.siteIds.map(id => <span className="chip" key={id}>{byId[id]?.domain || `#${id}`}</span>)}</div>
                </div>
              ))}
              <Link to="/plan" className="btn ghost wide">Изменить списки</Link>
            </>
          )}
        </div>
        <aside className="card summary">
          <h3>Итого</h3>
          <div className="sum-row"><span>Ссылок</span><b>{count}</b></div>
          <div className="sum-row"><span>Цена за ссылку</span><b>${config.price_per_link}</b></div>
          <div className="sum-row total"><span>К оплате</span><b>${count * config.price_per_link}</b></div>
          <div className="sum-row"><span>Способ оплаты</span><b>USDT TRC20</b></div>
          {error && <div className="alert error">{error}</div>}
          <button className="btn primary wide" disabled={busy} onClick={buy}>Купить</button>
          <button className="btn ghost wide sm" onClick={() => { if (confirm('Очистить корзину?')) { clearCart(); setLocal(null); refreshCart() } }}>Очистить корзину</button>
        </aside>
      </div>
    </>
  )
}
