import { AssignmentControls, Suppliers, Review, Distribution, Batches, Finance, Journal } from './Operations'
import { ask, notify } from '../components/Dialog'
import { useEffect, useMemo, useState } from 'react'
import { Link, NavLink, Route, Routes, useParams } from 'react-router-dom'
import { api, download, fmtDate, fmtNum, fmtUsdt, ITEM_STATUS, STATUS } from '../api'

export default function Admin() {
  return (
    <>
      <div className="page-head">
        <h1>Админка</h1>
        <div className="tabs inline">
          <NavLink to="/admin" end>
            Заказы
          </NavLink>
          <NavLink to="/admin/sites">Сайты</NavLink>
          <NavLink to="/admin/review">Проверка платежей</NavLink>
          <NavLink to="/admin/suppliers">Поставщики</NavLink>
          <NavLink to="/admin/batches">Пакеты и Google</NavLink>
          <NavLink to="/admin/finance">Финансы</NavLink>
          <NavLink to="/admin/audit">Журнал</NavLink>
        </div>
      </div>
      <Routes>
        <Route index element={<AdminOrders key="all" />} />
        <Route path="review" element={<AdminOrders key="review" initial="payment_review" />} />
        <Route path="suppliers" element={<Suppliers />} />
        <Route path="batches" element={<Batches />} />
        <Route path="finance" element={<Finance />} />
        <Route path="audit" element={<Journal />} />
        <Route path="orders/:id" element={<AdminOrder />} />
        <Route path="sites" element={<AdminSites />} />
      </Routes>
    </>
  )
}

function AdminOrders({ initial = '' }) {
  const [status, setStatus] = useState(initial)
  const [orders, setOrders] = useState(null)
  useEffect(() => {
    api(`/admin/orders?status=${status}`)
      .then(setOrders)
      .catch((e) => notify(e.message))
  }, [status])
  return (
    <>
      <div className="filters">
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Все статусы</option>
          {Object.entries(STATUS).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </div>
      <div className="table-wrap card flush">
        <table>
          <thead>
            <tr>
              <th>№</th>
              <th>Дата</th>
              <th>Клиент</th>
              <th>Ссылок</th>
              <th>Сумма</th>
              <th>К оплате</th>
              <th>Статус</th>
            </tr>
          </thead>
          <tbody>
            {(orders || []).map((o) => (
              <tr key={o.id}>
                <td>
                  <Link to={`/admin/orders/${o.id}`}>#{o.id}</Link>
                </td>
                <td>{fmtDate(o.created_at)}</td>
                <td>{o.user}</td>
                <td>{o.links_count}</td>
                <td>${o.total}</td>
                <td>{fmtUsdt(o.pay_amount)}</td>
                <td>
                  <span className={`badge ${o.status}`}>{STATUS[o.status]}</span>
                </td>
              </tr>
            ))}
            {orders && !orders.length && (
              <tr>
                <td colSpan="7" className="center muted">
                  Заказов нет
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  )
}

function AdminOrder() {
  const { id } = useParams()
  const [o, setO] = useState(null)
  const [note, setNote] = useState('')
  const [comment, setComment] = useState('')
  const [domains, setDomains] = useState([])
  const [msg, setMsg] = useState('')
  useEffect(() => {
    api(`/admin/orders/${id}`)
      .then((x) => {
        setO(x)
        setNote(x.admin_note || '')
        setComment(x.client_comment || '')
      })
      .catch((e) => notify(e.message))
    api('/admin/sites')
      .then((s) => setDomains(s.filter((x) => x.is_active).map((x) => x.domain)))
      .catch((e) => notify(e.message))
  }, [id])
  if (!o) return <div className="muted">Загрузка…</div>

  const patch = async (body) => {
    try {
      setO(await api(`/admin/orders/${id}`, { method: 'PATCH', body }))
      setMsg('Сохранено')
    } catch (e) {
      setMsg(e.message)
    }
  }
  const patchItem = async (iid, body) => {
    try {
      setO(await api(`/admin/items/${iid}`, { method: 'PATCH', body }))
    } catch (e) {
      notify(e.message)
    }
  }

  return (
    <>
      <div className="card">
        <div className="group-head">
          <h2>
            Заказ #{o.id} <span className={`badge ${o.status}`}>{STATUS[o.status]}</span>
          </h2>
          <span className="row">
            <button
              className="btn sm"
              onClick={() =>
                download(`/admin/orders/${id}/csv`, `order-${id}.csv`).catch((e) => notify(e.message))
              }
            >
              Внутренний CSV заказа
            </button>
          </span>
        </div>
        <dl className="kv">
          <dt>Клиент</dt>
          <dd>{o.user}</dd>
          <dt>Создан</dt>
          <dd>{new Date(o.created_at + 'Z').toLocaleString('ru-RU')}</dd>
          <dt>Сумма / к оплате</dt>
          <dd>
            ${o.total} / {fmtUsdt(o.pay_amount)} USDT
          </dd>
          {o.tx_id && (
            <>
              <dt>Транзакция</dt>
              <dd>
                <a href={`https://tronscan.org/#/transaction/${o.tx_id}`} target="_blank" rel="noreferrer">
                  {o.tx_id.slice(0, 16)}…
                </a>
              </dd>
            </>
          )}
        </dl>
        <div className="row wrap">
          <label>
            Статус
            <select value={o.status} onChange={(e) => patch({ status: e.target.value })}>
              {Object.entries(STATUS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label className="grow">
            Внутренняя заметка
            <input value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <label>
            Комментарий клиенту
            <input value={comment} onChange={(e) => setComment(e.target.value)} />
          </label>
          <button className="btn" onClick={() => patch({ admin_note: note, client_comment: comment })}>
            Сохранить
          </button>
          {msg && <span className="muted small">{msg}</span>}
        </div>
      </div>
      <Review order={o} update={setO} />
      {o.paid_at && <Distribution o={o} />}
      <datalist id="domains">
        {domains.map((d) => (
          <option key={d} value={d} />
        ))}
      </datalist>
      {o.items.length < o.links_count && (
        <div className="muted small">
          Показаны первые {o.items.length} из {o.links_count} позиций — полный список в «Внутренний CSV
          заказа».
        </div>
      )}
      <div className="table-wrap card flush">
        <table>
          <thead>
            <tr>
              <th>Список</th>
              <th>Донор</th>
              <th>Акцептор / анкор</th>
              <th>Период</th>
              <th>Статус</th>
              <th>URL размещения</th>
              <th>Замена донора</th>
            </tr>
          </thead>
          <tbody>
            {o.items.map((i) => (
              <ItemRow
                key={i.id}
                i={i}
                reload={() => api('/admin/orders/' + id).then(setO)}
                onPatch={(b) => patchItem(i.id, b)}
              />
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

function ItemRow({ i, onPatch, reload }) {
  const [url, setUrl] = useState(i.placed_url)
  const [domain, setDomain] = useState('')
  useEffect(() => setUrl(i.placed_url), [i.placed_url])
  return (
    <tr className={i.status === 'unavailable' ? 'warn-row' : ''}>
      <td>{i.group_no}</td>
      <td className="domain">{i.domain}</td>
      <td className="break">
        <div>{i.acceptor}</div>
        <div className="muted small">{i.anchor}</div>
      </td>
      <td className="nowrap">
        <input
          type="date"
          aria-label="Дата размещения"
          defaultValue={i.scheduled_date || ''}
          onBlur={async (e) => {
            const day = e.target.value
            if (
              day &&
              day !== i.scheduled_date &&
              (!i.assigned || (await ask('Изменить дату в рабочей таблице поставщика?')))
            )
              onPatch({ scheduled_date: day, confirm_file_change: !!i.assigned })
          }}
        />
        {i.date_from ? `${fmtDate(i.date_from)} — ${fmtDate(i.date_to)}` : '—'}
      </td>
      <td>
        <select value={i.status} onChange={(e) => onPatch({ status: e.target.value })}>
          {Object.entries(ITEM_STATUS).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </td>
      <td>
        <div className="row nowrap">
          <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://donor.com/" />
          <button
            className="btn sm"
            disabled={url === i.placed_url}
            onClick={() => onPatch({ placed_url: url, ...(url ? { status: 'placed' } : {}) })}
          >
            OK
          </button>
        </div>
      </td>
      <td>
        <div className="row nowrap">
          <input
            list="domains"
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            placeholder="новый домен"
          />
          <button
            className="btn sm"
            disabled={!domain}
            onClick={async () => {
              if (!i.assigned || (await ask('Зафиксировать согласованную с клиентом замену из таблицы?'))) {
                onPatch({ domain, confirm_file_change: !!i.assigned })
                setDomain('')
              }
            }}
          >
            Заменить
          </button>
        </div>
        {i.assigned && <AssignmentControls item={i} done={reload} />}
      </td>
    </tr>
  )
}

function AdminSites() {
  const [sites, setSites] = useState(null)
  const [addText, setAddText] = useState('')
  const [delText, setDelText] = useState('')
  const [q, setQ] = useState('')
  const [show, setShow] = useState('active')
  const [msg, setMsg] = useState('')
  const load = () =>
    api('/admin/sites')
      .then(setSites)
      .catch((e) => notify(e.message))
  useEffect(() => {
    load()
  }, [])

  const run = async (path, text, done) => {
    try {
      const r = await api(path, { method: 'POST', body: { text } })
      setMsg(
        r.removed !== undefined
          ? `Убрано из каталога: ${r.removed}`
          : `Добавлено: ${r.added}, обновлено: ${r.updated}`,
      )
      done('')
      load()
    } catch (e) {
      setMsg(e.message)
    }
  }
  const readFile = (e, set) => {
    const f = e.target.files[0]
    if (f) f.text().then(set)
    e.target.value = ''
  }
  const toggle = (s) =>
    api(`/admin/sites/${s.id}`, { method: 'PATCH', body: { is_active: !s.is_active } })
      .then(load)
      .catch((e) => notify(e.message))
  const [editing, setEditing] = useState(null)
  const saveSite = async (body) => {
    try {
      await api(`/admin/sites/${editing}`, { method: 'PATCH', body })
      setEditing(null)
      setMsg('Сайт сохранён')
      load()
    } catch (e) {
      notify(e.message)
    }
  }

  const list = useMemo(
    () =>
      (sites || []).filter(
        (s) =>
          (show === 'all' ||
            (show === 'missing' ? s.is_active && !s.available : (show === 'active') === s.is_active)) &&
          s.domain.includes(q.trim().toLowerCase()),
      ),
    [sites, q, show],
  )
  const active = (sites || []).filter((s) => s.is_active).length

  return (
    <>
      <div className="grid2">
        <div className="card stack">
          <h3>Добавить / обновить сайты списком</h3>
          <p className="muted small">
            По строке на сайт: <code>домен; DR; трафик; страна; язык; тематика</code>. Можно только домен.
            Подходит вставка из Excel/Google Sheets (табуляция) или CSV-файл. Существующие сайты обновятся и
            вернутся в каталог.
          </p>
          <textarea
            rows="8"
            value={addText}
            onChange={(e) => setAddText(e.target.value)}
            placeholder={'example.com; 45; 12000; US; en; Tech\nsite2.net'}
          />
          <div className="row">
            <button
              className="btn primary"
              disabled={!addText.trim()}
              onClick={() => run('/admin/sites/import', addText, setAddText)}
            >
              Добавить
            </button>
            <label className="btn ghost sm file">
              Загрузить CSV
              <input type="file" accept=".csv,.txt,.tsv" onChange={(e) => readFile(e, setAddText)} />
            </label>
          </div>
        </div>
        <div className="card stack">
          <h3>Удалить сайты списком</h3>
          <p className="muted small">
            По домену на строку. Сайты пропадут из каталога, но останутся в истории заказов — их можно вернуть
            повторным добавлением.
          </p>
          <textarea
            rows="8"
            value={delText}
            onChange={(e) => setDelText(e.target.value)}
            placeholder={'example.com\nhttps://www.site2.net/'}
          />
          <div className="row">
            <button
              className="btn danger"
              disabled={!delText.trim()}
              onClick={async () =>
                (await ask('Убрать эти сайты из каталога?', { ok: 'Удалить', danger: true })) &&
                run('/admin/sites/remove', delText, setDelText)
              }
            >
              Удалить
            </button>
          </div>
        </div>
      </div>
      {msg && <div className="alert info">{msg}</div>}
      <div className="filters">
        <input placeholder="Поиск по домену" value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={show} onChange={(e) => setShow(e.target.value)}>
          <option value="active">В каталоге ({active})</option>
          <option value="inactive">Удалённые ({(sites || []).length - active})</option>
          <option value="missing">Без предложения</option>
          <option value="all">Все ({(sites || []).length})</option>
        </select>
      </div>
      <div className="table-wrap card flush">
        <table>
          <thead>
            <tr>
              <th>Сайт</th>
              <th>DR</th>
              <th>Трафик</th>
              <th>Страна</th>
              <th>Язык</th>
              <th>Тематика</th>
              {show !== 'active' && <th>Удалён</th>}
              <th></th>
            </tr>
          </thead>
          <tbody>
            {list.slice(0, 500).map((s) =>
              editing === s.id ? (
                <SiteEditRow
                  key={s.id}
                  s={s}
                  removedCol={show !== 'active'}
                  onSave={saveSite}
                  onCancel={() => setEditing(null)}
                />
              ) : (
                <tr key={s.id} className={s.is_active ? '' : 'muted'}>
                  <td className="domain">{s.domain}</td>
                  <td>{s.dr}</td>
                  <td>{fmtNum(s.traffic)}</td>
                  <td>{s.country}</td>
                  <td>{s.language}</td>
                  <td>{s.category}</td>
                  {show !== 'active' && (
                    <td className="nowrap">{s.removed_at ? fmtDate(s.removed_at + 'Z') : ''}</td>
                  )}
                  <td>
                    <span className="row nowrap">
                      <button className="btn ghost sm" onClick={() => setEditing(s.id)}>
                        Изменить
                      </button>
                      <button className="btn ghost sm" onClick={() => toggle(s)}>
                        {s.is_active ? 'Убрать' : 'Вернуть'}
                      </button>
                    </span>
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      </div>
      {list.length > 500 && (
        <p className="muted small">Показаны первые 500 из {list.length} — уточните поиск.</p>
      )}
    </>
  )
}

const SITE_FIELDS = ['domain', 'dr', 'traffic', 'country', 'language', 'category']

function SiteEditRow({ s, removedCol, onSave, onCancel }) {
  const [v, setV] = useState(() => Object.fromEntries(SITE_FIELDS.map((k) => [k, s[k] ?? ''])))
  const save = () => onSave({ ...v, dr: +v.dr || 0, traffic: +v.traffic || 0 })
  return (
    <tr
      className="selected editing"
      onKeyDown={(e) => {
        if (e.key === 'Enter') save()
        if (e.key === 'Escape') onCancel()
      }}
    >
      {SITE_FIELDS.map((k) => (
        <td key={k}>
          <input
            aria-label={k}
            type={k === 'dr' || k === 'traffic' ? 'number' : 'text'}
            inputMode={k === 'dr' || k === 'traffic' ? 'numeric' : undefined}
            value={v[k]}
            onChange={(e) => setV({ ...v, [k]: e.target.value })}
          />
        </td>
      ))}
      {removedCol && <td className="nowrap">{s.removed_at ? fmtDate(s.removed_at + 'Z') : ''}</td>}
      <td>
        <span className="row nowrap">
          <button className="btn primary sm" onClick={save}>
            Сохранить
          </button>
          <button className="btn ghost sm" onClick={onCancel}>
            Отмена
          </button>
        </span>
      </td>
    </tr>
  )
}
