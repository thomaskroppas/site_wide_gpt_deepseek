import { Select } from '../components/Controls'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, download, fmtDate, ITEM_STATUS, STATUS } from '../api'
import { notify } from '../components/Dialog'
import { useApp } from '../App'

export function useData(path, revision = 0) {
  const [data, setData] = useState(null),
    [error, setError] = useState('')
  useEffect(() => {
    let live = true
    setData(null)
    setError('')
    api(path)
      .then((x) => live && setData(x))
      .catch((e) => live && setError(e.message))
    return () => {
      live = false
    }
  }, [path, revision])
  return [data, error]
}
export function Feedback({ error }) {
  return <p className={error ? 'alert error' : 'muted'}>{error || 'Загрузка…'}</p>
}

export function LinksTable({ oid, revision = 0 }) {
  const [page, setPage] = useState(1),
    [search, setSearch] = useState(''),
    [status, setStatus] = useState('')
  const params = new URLSearchParams({ search, status })
  const base = oid ? `/orders/${oid}` : '/links'
  const [data, error] = useData(
    (oid ? base + '/progress' : base) + '?' + params + '&page=' + page,
    revision,
  )
  return (
    <section className="card">
      <div className="group-head">
        <h2>{oid ? 'Прогресс' : 'Мои ссылки'}</h2>
        <span className="row">
          {['csv', 'xlsx'].map((f) => (
            <button
              className="btn sm"
              key={f}
              onClick={() =>
                download(base + '/report?' + params + '&format=' + f, 'links.' + f).catch((e) =>
                  notify(e.message),
                )
              }
            >
              {f.toUpperCase()}
            </button>
          ))}
        </span>
      </div>
      <div className="filters">
        <input
          aria-label="Поиск размещений"
          placeholder="Донор, акцептор или анкор"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setPage(1)
          }}
        />
        <Select
          value={status}
          onChange={(e) => {
            setStatus(e.target.value)
            setPage(1)
          }}
        >
          <option value="">Все статусы</option>
          {Object.entries(ITEM_STATUS).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </Select>
      </div>
      {!data ? (
        <Feedback error={error} />
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  {['Донор', 'DR', 'Анкор', 'Акцептор', 'Дата', 'Статус', 'Заказ'].map((v) => (
                    <th key={v}>{v}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.items.map((i) => (
                  <tr key={i.id}>
                    <td>
                      {i.replaced_at && <small>{i.original_domain} → </small>}
                      {i.domain}
                      {i.replaced_at && <small> · {fmtDate(i.replaced_at)}</small>}
                    </td>
                    <td>{i.dr}</td>
                    <td>{i.anchor}</td>
                    <td className="break">{i.acceptor}</td>
                    <td>{i.scheduled_date || '—'}</td>
                    <td>
                      {ITEM_STATUS[i.status]}{' '}
                      {/^https?:\/\//i.test(i.placed_url || '') && (
                        <a href={i.placed_url} rel="noreferrer" target="_blank">
                          Открыть
                        </a>
                      )}
                    </td>
                    <td>
                      <Link to={'/orders/' + i.order_id}>#{i.order_id}</Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="row">
            <button className="btn sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
              Назад
            </button>
            <span>
              {page} / {Math.max(1, Math.ceil(data.total / 50))}
            </span>
            <button className="btn sm" disabled={page * 50 >= data.total} onClick={() => setPage(page + 1)}>
              Далее
            </button>
          </div>
        </>
      )}
    </section>
  )
}
export function Overview() {
  const [d, error] = useData('/overview')
  return (
    <>
      <h1>Обзор</h1>
      {!d ? (
        <Feedback error={error} />
      ) : (
        <>
          <div className="card">
            <dl className="kv">
              {[
                ['Заказов', d.orders],
                ['В работе', d.in_progress],
                ['Куплено ссылок', d.links],
                ['Потрачено, USDT', d.spent],
              ].map(([k, v]) => (
                <div key={k}>
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
          </div>
          <div className="card">
            <h2>Активные заказы</h2>
            {d.projects.length > 0 && (
              <p>
                Последние проекты · <Link to="/projects">{d.projects.join(', ')}</Link>
              </p>
            )}
            {d.active.map((o) => (
              <p key={o.id}>
                <Link to={'/orders/' + o.id}>#{o.id}</Link> · {STATUS[o.status]} · {o.done} / {o.count}
              </p>
            ))}
          </div>
        </>
      )}
    </>
  )
}
export function Payments() {
  const [d, e] = useData('/payments')
  return (
    <>
      <h1>Платежи</h1>
      {!d ? (
        <Feedback error={e} />
      ) : (
        <div className="card table-wrap">
          <table>
            <thead>
              <tr>
                {['Дата', 'Заказ', 'Сумма', 'Сеть', 'Хэш транзакции', 'Статус'].map((k) => (
                  <th key={k}>{k}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {d.map((p) => (
                <tr key={p.order_id}>
                  <td>{fmtDate(p.date)}</td>
                  <td>
                    <Link to={'/orders/' + p.order_id}>#{p.order_id}</Link>
                  </td>
                  <td>{p.amount}</td>
                  <td>{p.network || '—'}</td>
                  <td className="break">{p.hash || '—'}</td>
                  <td>{STATUS[p.status]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
export function Projects() {
  const { startMode, reloadCart } = useApp()
  const add = async (lines) => {
    try {
      const data = await api('/cart/import-preview', {
        method: 'POST',
        body: { mode: 'auto', text: lines.join('\n') },
      })
      if (data.errors.length) throw new Error(data.errors.join(' · '))
      if (!data.rows.length || !(await startMode('auto'))) return
      const cart = await api('/cart')
      await api('/cart', {
        method: 'PATCH',
        body: { version: cart.version, op: 'import', rows: data.rows },
      })
      await reloadCart()
      notify('Группы добавлены в корзину')
    } catch (e) {
      notify(e.detail?.message || e.message)
    }
  }
  const [rev, refresh] = useState(0),
    [d, error] = useData('/projects', rev)
  const [edit, setEdit] = useState({ name: '', anchors: [] })
  const save = async () => {
    try {
      await api('/projects' + (edit.id ? '/' + edit.id : ''), {
        method: edit.id ? 'PUT' : 'POST',
        body: edit,
      })
      setEdit({ name: '', anchors: [] })
      refresh(rev + 1)
    } catch (e) {
      notify(e.message)
    }
  }
  return (
    <>
      <h1>Мои проекты</h1>
      {!d ? (
        <Feedback error={error} />
      ) : (
        <>
          <div className="card">
            <h2>Оплаченные размещения</h2>
            {Object.entries(d.purchased).map(([host, urls]) => (
              <details key={host}>
                <summary>{host}</summary>
                {urls.map((r) => (
                  <p key={r.order + r.anchor + r.url}>
                    <Link to={'/orders/' + r.order}>#{r.order}</Link> · {r.url} · {r.anchor} · {r.count}{' '}
                    <button className="btn sm" onClick={() => add([r.anchor + '\t' + r.url])}>
                      В корзину
                    </button>
                  </p>
                ))}
              </details>
            ))}
          </div>
          <div className="card stack">
            <h2>Сохранённые проекты</h2>
            {d.saved.map((p) => (
              <button className="btn ghost" key={p.id} onClick={() => setEdit(p)}>
                {p.name}
              </button>
            ))}
            <label>
              Название
              <input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} />
            </label>
            <label>
              Анкор и URL через табуляцию
              <textarea
                value={edit.anchors.join('\n')}
                onChange={(e) => setEdit({ ...edit, anchors: e.target.value.split('\n') })}
              />
            </label>
            <button className="btn" disabled={!edit.name.trim()} onClick={save}>
              Сохранить проект
            </button>
            <button className="btn ghost" disabled={!edit.anchors.length} onClick={() => add(edit.anchors)}>
              Использовать в корзине
            </button>
          </div>
        </>
      )}
    </>
  )
}
