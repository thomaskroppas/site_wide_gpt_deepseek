import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, linkPrice } from '../api'
import { useApp } from '../App'
import { Hint } from '../components/Controls'
import { useData, Feedback } from './Cabinet'
import { ask } from '../components/Dialog'

export default function Cart() {
  const { cart, config, change, busy, reloadCart, user } = useApp()
  const nav = useNavigate()
  const [buying, setBuying] = useState(false)
  const [error, setError] = useState('')
  const [consent, setConsent] = useState(user.reminders)
  if (!cart.mode || !cart.count)
    return (
      <section className="card empty">
        <h2>Корзина пуста</h2>
        <Link
          to={{ auto: '/auto', groups: '/plan', sites: '/sites' }[cart.mode] || '/sites'}
          className="btn"
        >
          {cart.mode ? 'Вернуться к редактированию' : 'Каталог сайтов'}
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
          <Link className="btn ghost" to={{ sites: '/sites', groups: '/plan', auto: '/auto' }[cart.mode]}>
            Вернуться к редактированию
          </Link>
          {cart.groups.map((g, i) => (
            <section className="card" key={i}>
              <h3>{g.anchor || 'Список ' + (i + 1)}</h3>
              <p className="break">{g.acceptor}</p>
              <p>
                Размещений {g.placements} · ${g.placements * price}
              </p>
              <p>
                {g.useDates
                  ? g.date_from + ' — ' + (g.date_to || g.date_from)
                  : 'Завтра после подтверждения платежа'}
              </p>
              {cart.mode !== 'auto' ? (
                <Selected index={i} />
              ) : (
                <p>
                  Автоподбор ·{' '}
                  {Object.entries(g.filters)
                    .filter(([, v]) => v)
                    .map(
                      ([k, v]) =>
                        ({ country: 'GEO', drMin: 'DR от', drMax: 'DR до', q: 'Домен' })[k] + ' ' + v,
                    )
                    .join(' · ') || 'Все доступные сайты'}
                </p>
              )}
              {g.useDates && g.date_to > g.date_from && (
                <div className="row">
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={g.randomDates}
                      onChange={(e) =>
                        change({ op: 'group', index: i, values: { randomDates: e.target.checked } })
                      }
                    />
                    Распределить рандомно по датам
                  </label>
                  <Hint text="Количество по дням меняется в пределах периода. Общее число ссылок сохраняется." />
                </div>
              )}
            </section>
          ))}
          {days.length > 0 && (
            <section className="card">
              <h3>График размещений</h3>
              <div className="date-chart">
                {days.map(([day, n]) => (
                  <div key={day}>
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
          {cart.mode !== 'auto' && <p>Уникальных доноров: {cart.unique}</p>}
          {cart.count * price < config.min_total && (
            <p>Минимальная сумма для оплаты — ${config.min_total}.</p>
          )}
          {error && <p className="alert error">{error}</p>}
          <button
            className="btn primary wide"
            disabled={busy || buying || !cart.ready || !cart.count || cart.count * price < config.min_total}
            onClick={buy}
          >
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

function Selected({ index }) {
  const { cart, change, busy } = useApp(),
    [page, setPage] = useState(1)
  const [data, error] = useData('/cart/selected?index=' + index + '&page=' + page, cart.version)
  if (!data) return <Feedback error={error} />
  return (
    <>
      <ul>
        {data.items.map((s) => (
          <li key={s.id}>
            <span>
              {s.domain} × {s.quantity}{' '}
            </span>
            <button
              className="btn sm"
              disabled={busy}
              onClick={async () => {
                if (
                  (await change({ op: 'drop', index, ids: [s.id] })) &&
                  data.items.length === 1 &&
                  page > 1
                )
                  setPage(page - 1)
              }}
            >
              Убрать
            </button>
          </li>
        ))}
      </ul>
      {data.total > 50 && (
        <div className="row">
          <button className="btn sm" disabled={page === 1} onClick={() => setPage(page - 1)}>
            Назад
          </button>
          {page}
          <button className="btn sm" disabled={page * 50 >= data.total} onClick={() => setPage(page + 1)}>
            Далее
          </button>
        </div>
      )}
    </>
  )
}
