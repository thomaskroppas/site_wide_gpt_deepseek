import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, linkPrice } from '../api'
import { useApp } from '../App'
import { Groups } from './Plan'
import { ask } from '../components/Dialog'

export default function Cart() {
  const { cart, config, change, busy, reloadCart, user } = useApp()
  const nav = useNavigate()
  const [buying, setBuying] = useState(false)
  const [error, setError] = useState('')
  const [consent, setConsent] = useState(user.reminders)
  if (!cart.mode)
    return (
      <section className="card empty">
        <h2>Корзина пуста</h2>
        <Link to="/sites" className="btn">
          Каталог сайтов
        </Link>
      </section>
    )
  const days = Object.entries(cart.days)
  const max = days.reduce((m, [, n]) => Math.max(m, n), 1)
  const price = linkPrice(config, cart.mode)
  async function buy() {
    setBuying(true)
    setError('')
    try {
      const o = await api('/orders', { method: 'POST', body: { version: cart.version } })
      await reloadCart()
      nav('/orders/' + o.id)
    } catch (e) {
      setError(e.detail?.message || e.message)
      await reloadCart()
    } finally {
      setBuying(false)
    }
  }
  return (
    <>
      <div className="page-head">
        <h1>Корзина</h1>
      </div>
      <div className="cart-layout">
        <div>
          {cart.mode === 'sites' && (
            <Link className="btn ghost" to="/sites">
              Изменить выбор сайтов
            </Link>
          )}
          <Groups pick={cart.mode === 'groups'} />
          {days.length > 0 && (
            <section className="card">
              <h3>График размещений</h3>
              <div className="date-chart">
                {days.map(([day, n]) => (
                  <div key={day} title={day + ' · ' + n}>
                    <b>{n}</b>
                    <i style={{ height: Math.max(1, (80 * n) / max) }} />
                    <small>{day}</small>
                  </div>
                ))}
              </div>
              {cart.forecast && (
                <p className="muted small">
                  Прогноз на {cart.forecast}. Для групп без дат размещение назначается на завтра после
                  подтверждения платежа.
                </p>
              )}
              {cart.groups.some((g) => g.randomDates && g.useDates && g.date_to > g.date_from) && (
                <button className="btn sm" disabled={busy} onClick={() => change({ op: 'reroll' })}>
                  Перераспределить
                </button>
              )}
            </section>
          )}
        </div>
        <aside className="card summary">
          <h3>Итого</h3>
          <div className="sum-row">
            <span>Ссылок</span>
            <b>{cart.count}</b>
          </div>
          <div className="sum-row">
            <span>Цена за ссылку</span>
            <b>${price}</b>
          </div>
          <div className="sum-row total">
            <span>К оплате</span>
            <b>${cart.count * price}</b>
          </div>
          {user.telegram_username || user.display_name ? (
            <label className="check">
              <input
                type="checkbox"
                checked={consent}
                onChange={async (e) => {
                  try {
                    setConsent(
                      (await api('/me/reminders', { method: 'PATCH', body: { enabled: e.target.checked } }))
                        .enabled,
                    )
                  } catch (e) {
                    setError(e.message)
                  }
                }}
              />
              Напомнить в Telegram о незавершённой корзине
            </label>
          ) : null}
          {error && <p className="alert error">{error}</p>}
          <button className="btn primary wide" disabled={busy || buying || !cart.count} onClick={buy}>
            Купить
          </button>
          <button
            className="btn ghost wide"
            disabled={busy}
            onClick={async () => {
              if (await ask('Очистить корзину?')) change({ op: 'clear' })
            }}
          >
            Очистить корзину
          </button>
        </aside>
      </div>
    </>
  )
}
