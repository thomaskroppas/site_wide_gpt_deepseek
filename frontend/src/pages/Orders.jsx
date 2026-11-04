import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtDate, STATUS } from '../api'

export default function Orders() {
  const [orders, setOrders] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { api('/orders').then(setOrders).catch(e => setError(e.message)) }, [])
  if (error) return <div className="alert error">{error}</div>
  if (!orders) return <div className="muted">Загрузка…</div>
  return (
    <>
      <div className="page-head"><h1>Мои заказы</h1></div>
      {!orders.length ? (
        <div className="card center empty"><h2>Заказов пока нет</h2><Link to="/" className="btn primary">Как заказать</Link></div>
      ) : (
        <div className="table-wrap card flush">
          <table>
            <thead><tr><th>№</th><th>Дата</th><th>Ссылок</th><th>Сумма</th><th>Статус</th><th></th></tr></thead>
            <tbody>
              {orders.map(o => (
                <tr key={o.id}>
                  <td>#{o.id}</td><td>{fmtDate(o.created_at)}</td><td>{o.links_count}</td><td>${o.total}</td>
                  <td><span className={`badge ${o.status}`}>{STATUS[o.status]}</span></td>
                  <td><Link to={`/orders/${o.id}`}>{o.status === 'awaiting_payment' ? 'Оплатить' : 'Открыть'}</Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
