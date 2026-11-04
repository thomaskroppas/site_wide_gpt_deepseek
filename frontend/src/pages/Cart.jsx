import { ask } from '../components/Dialog'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, cartCount, clearCart, emptyGroup, fmtDate, getCart, linkPrice, setCart } from '../api'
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

  const count = cartCount(cart)
  const price = cart && linkPrice(config, cart.mode)
  const setGroup = (i, v) => save({ ...cart, groups: cart.groups.map((x, j) => (j === i ? v : x)) })
  // в авто-режиме корзина не пустеет, пока пользователь правит количество
  if (!count && cart?.mode !== 'auto') return (
    <div className="card center empty">
      <h2>Корзина пуста</h2>
      <p className="muted">Выберите сайты в каталоге, укажите акцепторы в разделе «Сквозные ссылки» или воспользуйтесь авто-подбором на главной.</p>
      <div className="row center-row"><Link to="/sites" className="btn primary">Каталог сайтов</Link><Link to="/plan" className="btn">Сквозные ссылки</Link></div>
    </div>
  )

  const buy = async () => {
    const err = cart.groups.map(groupError).find(Boolean)
      || (cart.mode === 'auto' && cart.groups.map((g, i) => !(g.count >= 1) ? `Акцептор ${i + 1}: укажите количество ссылок`
        : sites && g.count > sites.length ? `Акцептор ${i + 1}: в каталоге только ${sites.length} сайтов` : '').find(Boolean))
      || (count < config.min_links ? `Минимальный заказ — ${config.min_links} ссылок` : '')
      || (count * price < config.min_total ? `Минимальная сумма заказа — $${config.min_total}, сейчас $${count * price}` : '')
    if (err) return setError(err)
    setError(''); setBusy(true)
    try {
      const order = await api('/orders', { method: 'POST', body: { mode: cart.mode, site_ids: cart.siteIds || [], groups: cart.groups.map(groupPayload) } })
      clearCart(); refreshCart()
      nav(`/orders/${order.id}`)
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }

  const perGroup = cart.mode === 'sites' ? cart.groups.map((_, i) => cart.siteIds.filter((__, k) => k % cart.groups.length === i).length) : null

  return (
    <>
      <div className="page-head"><h1>Корзина</h1></div>
      <div className="cart-layout">
        <div>
          {cart.mode === 'auto' ? (
            <div className="card">
              <h3>Авто-подбор</h3>
              <p className="muted small">Укажите акцептор, анкор и сколько ссылок на него нужно — сайты-доноры подберём сами, без повторов для одного акцептора.</p>
              {cart.groups.map((g, i) => (
                <div className="group" key={i}>
                  <div className="group-head">
                    <b>Акцептор {i + 1} <span className="muted">· {+g.count || 0} ссылок · ${(+g.count || 0) * price}</span></b>
                    {cart.groups.length > 1 && <button className="btn ghost sm" onClick={() => save({ ...cart, groups: cart.groups.filter((_, j) => j !== i) })}>Удалить</button>}
                  </div>
                  <GroupFields group={g} onChange={v => setGroup(i, v)}>
                    <label>Количество ссылок<input type="number" min="1" max={sites?.length} step="1" value={g.count}
                      onChange={e => setGroup(i, { ...g, count: e.target.value === '' ? '' : Math.max(0, parseInt(e.target.value, 10) || 0) })} /></label>
                  </GroupFields>
                </div>
              ))}
              <button className="btn ghost wide" onClick={() => save({ ...cart, groups: [...cart.groups, { ...emptyGroup(), count: 1 }] })}>+ Добавить акцептор</button>
            </div>
          ) : cart.mode === 'sites' ? (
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
                    <GroupFields group={g} onChange={v => setGroup(i, v)} />
                  </div>
                ))}
                <button className="btn ghost wide" disabled={cart.groups.length >= cart.siteIds.length}
                  onClick={() => save({ ...cart, groups: [...cart.groups, emptyGroup()] })}>+ Добавить акцептор</button>
              </div>
              <div className="card">
                <div className="group-head"><h3>Сайты ({cart.siteIds.length})</h3><Link to="/sites" state={{ edit: true }} className="btn ghost sm">Изменить выбор</Link></div>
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
              <Link to="/plan" state={{ edit: true }} className="btn ghost wide">Изменить списки</Link>
            </>
          )}
        </div>
        <aside className="card summary">
          <h3>Итого</h3>
          <div className="sum-row"><span>Ссылок</span><b>{count}</b></div>
          <div className="sum-row"><span>Цена за ссылку</span><b>${price}</b></div>
          <div className="sum-row total"><span>К оплате</span><b>${count * price}</b></div>
          <div className="sum-row"><span>Способ оплаты</span><b>USDT TRC20</b></div>
          {error && <div className="alert error">{error}</div>}
          <button className="btn primary wide" disabled={busy} onClick={buy}>Купить</button>
          <button className="btn ghost wide sm" onClick={async () => { if (await ask('Очистить корзину?', { ok: 'Очистить', danger: true })) { clearCart(); setLocal(null); refreshCart() } }}>Очистить корзину</button>
        </aside>
      </div>
    </>
  )
}
