import { Select } from '../components/Controls'
import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import QRCode from 'qrcode'
import { api, fmtUsdt, STATUS } from '../api'
import { useApp } from '../App'
import { ask, notify } from '../components/Dialog'
import { Feedback, LinksTable } from './Cabinet'

export default function Order() {
  const { id } = useParams(),
    nav = useNavigate()
  const { cart, reloadCart } = useApp()
  const [order, setOrder] = useState(null),
    [error, setError] = useState(''),
    [mode, setMode] = useState('copy'),
    [rev, refresh] = useState(0)
  useEffect(() => {
    let live = true
    setOrder(null)
    setError('')
    const load = () =>
      api('/orders/' + id)
        .then((o) => {
          if (live) {
            setOrder(o)
            setError('')
            refresh((v) => v + 1)
          }
        })
        .catch((e) => live && setError(e.message))
    load()
    const timer = setInterval(load, 30000)
    return () => {
      live = false
      clearInterval(timer)
    }
  }, [id])
  async function repeat() {
    if (cart.count > 0 && !(await ask('Заменить текущую корзину данными заказа?'))) return
    try {
      await api('/orders/' + id + '/repeat', {
        method: 'POST',
        body: { version: cart.version, mode, replace: !!cart.mode },
      })
      await reloadCart()
      nav(mode === 'targets' ? '/auto' : '/plan')
    } catch (e) {
      notify(e.detail?.message || e.message)
    }
  }
  if (!order) return <Feedback error={error} />
  return (
    <>
      <div className="page-head">
        <h1>Заказ #{id}</h1>
        <span className="badge">{STATUS[order.status]}</span>
      </div>
      {order.client_comment && <p className="alert info">{order.client_comment}</p>}
      {['awaiting_payment', 'payment_review'].includes(order.status) && (
        <Payment o={order} onSubmit={setOrder} />
      )}
      <div className="card">
        <h3>
          Размещено {order.placed} из {order.links_count} ·{' '}
          {Math.round((100 * order.placed) / order.links_count)}%
        </h3>
        {order.progress_delayed && <p className="alert">Обновление прогресса задерживается.</p>}
        {order.progress_updated && (
          <small>Обновлено {new Date(order.progress_updated + 'Z').toLocaleString('ru-RU')}</small>
        )}
        <progress value={order.placed} max={order.links_count} />
        {order.status === 'done' && <p>Поставщики отчитались о выполнении заказа.</p>}
        <p>
          {order.links_count} × ${order.price_per_link} = ${order.total}
        </p>
        <div className="row">
          <Select value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="copy">Повторить доноров и параметры</option>
            <option value="donors">Доноры с новыми акцепторами</option>
            <option value="targets">Подобрать других доноров</option>
          </Select>
          <button className="btn sm" onClick={repeat}>
            Повторить в корзине
          </button>
        </div>
      </div>
      <LinksTable oid={id} revision={rev} />
    </>
  )
}
function Payment({ o, onSubmit }) {
  const [qr, setQr] = useState(''),
    [hash, setHash] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('')
  useEffect(() => {
    if (o.wallet) QRCode.toDataURL(o.wallet, { width: 220, margin: 1 }).then(setQr)
  }, [o.wallet])
  const copy = (t) =>
    navigator.clipboard
      .writeText(t)
      .then(() => notify('Скопировано'))
      .catch(() => notify('Скопируйте значение вручную'))
  async function send() {
    setBusy(true)
    setError('')
    try {
      onSubmit(
        await api('/orders/' + o.id + '/payment', { method: 'POST', body: { tx_hash: hash.trim() } }),
      )
      setHash('')
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="card pay">
      {qr && <img src={qr} width="220" height="220" alt="QR-код кошелька" />}
      <div className="pay-info stack">
        <h2>Оплата USDT TRC20</h2>
        {o.wallet ? (
          <>
            <div className="copy-row">
              <code>{o.wallet}</code>
              <button className="btn sm" onClick={() => copy(o.wallet)}>
                Копировать адрес
              </button>
            </div>
            <div className="copy-row">
              <b>{fmtUsdt(o.pay_amount)} USDT</b>
              <button className="btn sm" onClick={() => copy(o.pay_amount)}>
                Копировать сумму
              </button>
            </div>
          </>
        ) : (
          <p className="alert">Адрес этого счёта ещё не подтверждён. Свяжитесь с поддержкой.</p>
        )}
        <details>
          <summary>Инструкция</summary>
          <ol>
            <li>Переведите точную сумму USDT в сети TRC20. Комиссию оплачивает отправитель.</li>
            <li>Скопируйте хэш транзакции из истории кошелька.</li>
            <li>Вставьте хэш и отправьте его на проверку. Оплату подтвердит администратор.</li>
          </ol>
        </details>
        {o.status === 'payment_review' && <p className="alert info">{o.payment_message}</p>}
        <label>
          Хэш транзакции
          <input
            value={hash}
            onChange={(e) => setHash(e.target.value)}
            autoComplete="off"
            maxLength="128"
          />
        </label>
        <button
          className="btn primary"
          disabled={busy || !/^[a-f0-9]{64}$/i.test(hash.trim())}
          onClick={send}
        >
          Отправить на проверку
        </button>
        {error && <p className="alert error">{error}</p>}
      </div>
    </div>
  )
}
