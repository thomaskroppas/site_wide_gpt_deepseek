import { ask, notify } from '../components/Dialog'
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import QRCode from 'qrcode'
import { api, fmtDate, fmtUsdt, ITEM_STATUS, STATUS } from '../api'

const FLOW = ['awaiting_payment', 'paid', 'in_progress', 'done']

export default function Order() {
  const { id } = useParams()
  const [o, setO] = useState(null)
  const [error, setError] = useState('')
  const [checking, setChecking] = useState(false)

  useEffect(() => {
    let live = true  // ответ по старому id не должен перезаписать новый заказ
    setO(null); setError('')
    api(`/orders/${id}`).then(x => live && setO(x)).catch(e => live && setError(e.message))
    return () => { live = false }
  }, [id])
  useEffect(() => {
    if (o?.status !== 'awaiting_payment') return
    let live = true  // ответ опроса после отмены не должен вернуть статус «ожидает оплаты»
    const t = setInterval(() => api(`/orders/${id}/check`, { method: 'POST' }).then(x => live && setO(x)).catch(() => {}), 30000)
    return () => { live = false; clearInterval(t) }
  }, [id, o?.status])

  if (error) return <div className="alert error">{error}</div>
  if (!o) return <div className="muted">Загрузка…</div>

  const check = async () => {
    setChecking(true)
    try { setO(await api(`/orders/${id}/check`, { method: 'POST' })) } catch (e) { notify(e.message) } finally { setChecking(false) }
  }
  const cancel = async () => {
    if (!(await ask('Отменить заказ?', { ok: 'Отменить заказ', danger: true }))) return
    try { setO(await api(`/orders/${id}/cancel`, { method: 'POST' })) } catch (e) { notify(e.message); api(`/orders/${id}`).then(setO).catch(() => {}) }
  }
  const step = FLOW.indexOf(o.status)
  const { placed } = o

  return (
    <>
      <div className="page-head">
        <h1>Заказ #{o.id}</h1>
        <span className={`badge ${o.status}`}>{STATUS[o.status]}</span>
      </div>
      {step >= 0 && (
        <div className="progress">
          {FLOW.map((s, i) => <div key={s} className={i <= step ? 'done' : ''}><span>{i + 1}</span>{STATUS[s]}</div>)}
        </div>
      )}
      {o.status === 'awaiting_payment' && <Payment o={o} onCheck={check} checking={checking} onCancel={cancel} />}
      {o.status === 'paid' && <div className="alert success">Оплата получена{o.paid_at ? ` ${fmtDate(o.paid_at)}` : ''}. Заказ передан в работу — статус размещения каждой ссылки будет обновляться ниже.</div>}
      {o.status === 'in_progress' && <div className="alert info">Ссылки размещаются: {placed} из {o.links_count} готово.</div>}
      {o.status === 'done' && (
        <div className="alert success big">
          <b>Заказ выполнен ✓</b> Размещено {placed} из {o.links_count} ссылок. Отчёт со страницами размещения — в таблице ниже.
        </div>
      )}
      {['cancelled', 'expired'].includes(o.status) && <div className="alert">Заказ {o.status === 'expired' ? 'не был оплачен вовремя' : 'отменён'}. <Link to="/sites">Оформить новый</Link></div>}
      {o.admin_note && <div className="alert info"><b>Комментарий менеджера:</b> {o.admin_note}</div>}

      <div className="card flush">
        <div className="pad group-head"><h3>Состав заказа</h3><span className="muted">{o.links_count} × ${o.price_per_link} = <b>${o.total}</b></span></div>
        {o.items.length < o.links_count && <div className="pad muted small">Показаны первые {o.items.length} из {o.links_count} ссылок.</div>}
        <div className="table-wrap">
          <table>
            <thead><tr><th>Список</th><th>Донор</th><th>Акцептор</th><th>Анкор</th><th>Период</th><th>Статус</th><th>Размещение</th></tr></thead>
            <tbody>
              {o.items.map(i => (
                <tr key={i.id}>
                  <td>{i.group_no}</td><td className="domain">{i.domain}</td><td className="break">{i.acceptor}</td><td>{i.anchor}</td>
                  <td className="nowrap">{i.date_from ? `${fmtDate(i.date_from)} — ${fmtDate(i.date_to)}` : '—'}</td>
                  <td><span className={`badge ${i.status}`}>{ITEM_STATUS[i.status]}</span></td>
                  <td className="break">{/^https?:\/\//i.test(i.placed_url || '') ? <a href={i.placed_url} target="_blank" rel="noreferrer noopener">{i.placed_url}</a> : i.placed_url || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}

function Payment({ o, onCheck, checking, onCancel }) {
  const [qr, setQr] = useState('')
  const [copied, setCopied] = useState('')
  useEffect(() => { if (o.wallet) QRCode.toDataURL(o.wallet, { width: 220, margin: 1 }).then(setQr) }, [o.wallet])
  const copy = (text, what) => (navigator.clipboard?.writeText(text) ?? Promise.reject())
    .then(() => { setCopied(what); setTimeout(() => setCopied(''), 1500) })
    .catch(() => notify(`Не удалось скопировать, выделите вручную: ${text}`))

  if (!o.wallet) return <div className="alert error">Кошелёк для оплаты не настроен. Свяжитесь с менеджером.</div>
  return (
    <div className="card pay">
      <div className="pay-qr">{qr && <img src={qr} alt="QR-код кошелька" width="220" height="220" />}</div>
      <div className="pay-info stack">
        <h2>Оплата USDT (TRC20)</h2>
        <div>
          <div className="muted small">Сумма к оплате — переведите <b>точно</b> эту сумму</div>
          <div className="copy-row"><span className="amount">{fmtUsdt(o.pay_amount)} USDT</span>
            <button className="btn sm" onClick={() => copy(o.pay_amount, 'amount')}>{copied === 'amount' ? 'Скопировано' : 'Копировать'}</button></div>
        </div>
        <div>
          <div className="muted small">Кошелёк (сеть TRON / TRC20)</div>
          <div className="copy-row"><code className="wallet">{o.wallet}</code>
            <button className="btn sm" onClick={() => copy(o.wallet, 'wallet')}>{copied === 'wallet' ? 'Скопировано' : 'Копировать'}</button></div>
        </div>
        <ul className="hint-list">
          <li>«Копировать» копирует сумму с точкой ({o.pay_amount}) — в таком виде её принимают все кошельки и биржи.</li>
          <li>Тысячные в сумме уникальны для вашего заказа — по ним мы автоматически находим платёж.</li>
          <li>Отправляйте только USDT в сети TRC20. Комиссию сети оплачивает отправитель.</li>
          <li>Статус обновляется сам каждые 30 секунд. Оплатить нужно до {new Date(o.expires_at + 'Z').toLocaleString('ru-RU')}.</li>
        </ul>
        <div className="row">
          <button className="btn primary" onClick={onCheck} disabled={checking}>{checking ? 'Проверяем…' : 'Я оплатил — проверить'}</button>
          <button className="btn ghost" onClick={onCancel}>Отменить заказ</button>
        </div>
      </div>
    </div>
  )
}
