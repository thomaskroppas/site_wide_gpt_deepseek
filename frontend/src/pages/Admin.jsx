import { useApp } from '../App'
import { encodeFile } from '../components/ImportGroups'
import { Select, Calendar } from '../components/Controls'
import { useData, Feedback } from './Cabinet'
import {
  AssignmentControls,
  Suppliers,
  Review,
  Distribution,
  Batches,
  Finance,
  Journal,
} from './Operations'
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
        <Route path="review" element={<PaymentQueue />} />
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

function Client({ order: o }) {
  return o.user_url ? (
    <a href={o.user_url} target="_blank" rel="noreferrer">
      {o.user}
    </a>
  ) : (
    o.user
  )
}
function StatusEdit({ order: o, save }) {
  const options = o.paid_at ? ['paid', 'in_progress', 'done'] : [o.status]
  return (
    <Select aria-label={'Статус заказа #' + o.id} value={o.status} onChange={(e) => save(e.target.value)}>
      {options.map((k) => (
        <option key={k} value={k}>
          {STATUS[k] || k}
        </option>
      ))}
    </Select>
  )
}
function Pager({ page, setPage, total }) {
  return (
    total > 50 && (
      <div className="row">
        <button className="btn sm" disabled={page === 1} onClick={() => setPage(page - 1)}>
          Назад
        </button>
        {page} / {Math.ceil(total / 50)}
        <button className="btn sm" disabled={page * 50 >= total} onClick={() => setPage(page + 1)}>
          Далее
        </button>
      </div>
    )
  )
}
function AdminOrders() {
  const [status, setStatus] = useState(''),
    [page, setPage] = useState(1),
    [rev, refresh] = useState(0)
  const [d, error] = useData('/admin/order-list?' + new URLSearchParams({ status, page }), rev)
  async function save(o, value) {
    try {
      await api('/admin/orders/' + o.id, { method: 'PATCH', body: { status: value } })
    } catch (e) {
      notify(e.message)
    } finally {
      refresh((n) => n + 1)
    }
  }
  if (!d) return <Feedback error={error} />
  return (
    <>
      <div className="chips">
        {Object.entries(STATUS)
          .filter(([k]) => !['cancelled', 'expired'].includes(k) || d.counts[k])
          .map(([k, label]) => (
            <button
              className={'chip ' + k}
              key={k}
              aria-pressed={status === k}
              onClick={() => {
                setStatus(status === k ? '' : k)
                setPage(1)
              }}
            >
              {label} · {d.counts[k] || 0}
            </button>
          ))}
      </div>
      <div className="table-wrap card flush">
        <table>
          <thead>
            <tr>
              {['№', 'Дата', 'Клиент', 'Ссылок', 'Сумма', 'Статус'].map((k) => (
                <th key={k}>{k}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {d.items.map((o) => (
              <tr key={o.id}>
                <td>
                  <Link to={'/admin/orders/' + o.id}>#{o.id}</Link>
                </td>
                <td>{fmtDate(o.created_at)}</td>
                <td>
                  <Client order={o} />
                </td>
                <td>{o.links_count}</td>
                <td>${o.total}</td>
                <td>
                  <StatusEdit order={o} save={(v) => save(o, v)} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!d.items.length && <p className="center">Заказов нет</p>}
      </div>
      <Pager page={page} setPage={setPage} total={d.total} />
    </>
  )
}
function PaymentQueue() {
  const [rev, refresh] = useState(0),
    [rows, error] = useData('/admin/review-queue', rev)
  return (
    <>
      <h2>Проверка платежей</h2>
      {!rows ? (
        <Feedback error={error} />
      ) : rows.length ? (
        rows.map((o) => (
          <section className="card" key={o.id}>
            <h3>
              <Link to={'/admin/orders/' + o.id}>Заказ #{o.id}</Link>
            </h3>
            <Client order={o} />
            <p>
              {o.pay_amount} USDT · {o.network} · Контракт {o.contract} · Адрес {o.wallet}
            </p>
            <Review order={o} update={() => refresh((n) => n + 1)} reload={() => refresh((n) => n + 1)} />
          </section>
        ))
      ) : (
        <p>Платежей, ожидающих проверки, нет.</p>
      )}
    </>
  )
}
function AdminOrder() {
  const { config } = useApp()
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
      api('/admin/orders/' + id)
        .then(setO)
        .catch((error) => notify(error.message))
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
          <dd>
            <Client order={o} />
          </dd>
          <dt>Создан</dt>
          <dd>{new Date(o.created_at + 'Z').toLocaleString('ru-RU')}</dd>
          <dt>Сумма / к оплате</dt>
          <dd>
            ${o.total} / {fmtUsdt(o.pay_amount)} USDT
          </dd>
          {o.tx_id && !config.demo && (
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
            <StatusEdit order={o} save={(status) => patch({ status })} />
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
      <Review
        order={o}
        update={setO}
        reload={() =>
          api('/admin/orders/' + id)
            .then(setO)
            .catch((e) => notify(e.message))
        }
      />
      {o.paid_at && <Distribution o={o} />}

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
                domains={domains}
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

function ItemRow({ i, onPatch, reload, domains }) {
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
        <Calendar
          aria-label="Дата размещения"
          value={i.scheduled_date || ''}
          onChange={async (e) => {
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
        <Select value={i.status} onChange={(e) => onPatch({ status: e.target.value })}>
          {Object.entries(ITEM_STATUS).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </Select>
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
          <input value={domain} onChange={(e) => setDomain(e.target.value)} placeholder="новый домен" />
          {domain && !domains.includes(domain) && domains.some((d) => d.includes(domain)) && (
            <Select aria-label="Подходящие домены" value="" onChange={(e) => setDomain(e.target.value)}>
              <option value="">Подходящие домены</option>
              {domains
                .filter((d) => d.includes(domain))
                .slice(0, 20)
                .map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
            </Select>
          )}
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
  const [search, seek] = useState(''),
    [state, filter] = useState('all'),
    [page, setPage] = useState(1),
    [rev, refresh] = useState(0),
    [editing, edit] = useState(null)
  const [all, setAll] = useState(false),
    [ids, setIds] = useState([]),
    [message, report] = useState('')
  const [data, error] = useData('/admin/catalog?' + new URLSearchParams({ search, state, page }), rev)
  function reset() {
    setPage(1)
    setAll(false)
    setIds([])
  }
  async function run(fn) {
    try {
      const result = await fn()
      report(result)
      reset()
      edit(null)
      refresh((n) => n + 1)
    } catch (e) {
      report(e.message)
    }
  }
  const selected = all ? (data?.total || 0) - ids.length : ids.length
  return (
    <>
      <h2>Сайты</h2>
      <section className="card stack">
        <p>Колонки файла: Website, DR, GEO.</p>
        <label className="btn file">
          Загрузить сайты
          <input
            type="file"
            accept=".xlsx,.txt,.csv,.tsv"
            onChange={(e) => {
              const f = e.target.files[0]
              e.target.value = ''
              if (f)
                run(async () => {
                  if (f.size > 2000000) throw new Error('Файл больше 2 МБ')
                  const payload = f.name.toLowerCase().endsWith('.xlsx')
                    ? { xlsx: await encodeFile(f) }
                    : { text: await f.text() }
                  const r = await api('/admin/sites/import', { method: 'POST', body: payload })
                  return 'Добавлено: ' + r.added + ' · Обновлено: ' + r.updated
                })
            }}
          />
        </label>
        {message && <p role="status">{message}</p>}
      </section>
      <div className="filters">
        <input
          aria-label="Поиск по домену"
          placeholder="Поиск по домену"
          value={search}
          onChange={(e) => {
            seek(e.target.value)
            reset()
          }}
        />
        <Select
          aria-label="Доступность"
          value={state}
          onChange={(e) => {
            filter(e.target.value)
            reset()
          }}
        >
          {[
            ['all', 'Все'],
            ['active', 'Активные'],
            ['inactive', 'Снятые'],
            ['missing', 'Без предложения'],
          ].map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </Select>
        <button
          className="btn danger"
          disabled={!selected}
          onClick={async () => {
            if (
              await ask('Снять с продажи выбранные сайты (' + selected + ')?', {
                ok: 'Удалить',
                danger: true,
              })
            )
              run(async () => {
                const r = await api('/admin/catalog/deactivate', {
                  method: 'POST',
                  body: { all, ids, state, search },
                })
                return 'Снято с продажи: ' + r.removed
              })
          }}
        >
          Удалить выбранные ({selected})
        </button>
      </div>
      {!data ? (
        <Feedback error={error} />
      ) : (
        <>
          <p>
            Всего {data.all} · Доступно {data.available} · Недоступно {data.all - data.available}
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>
                    <input
                      aria-label="Все по поиску"
                      type="checkbox"
                      checked={selected > 0 && selected === data.total}
                      ref={(el) => {
                        if (el) el.indeterminate = selected > 0 && selected < data.total
                      }}
                      onChange={(e) => {
                        setAll(e.target.checked)
                        setIds([])
                      }}
                    />
                  </th>
                  {['Website', 'DR', 'GEO', 'Поставщики', 'Доступность', ''].map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.items.map((s) =>
                  editing === s.id ? (
                    <SiteEditRow
                      key={s.id}
                      s={s}
                      onCancel={() => edit(null)}
                      onSave={(body) =>
                        run(async () => {
                          await api('/admin/sites/' + s.id, { method: 'PATCH', body })
                          return 'Сайт сохранён'
                        })
                      }
                    />
                  ) : (
                    <tr key={s.id}>
                      <td>
                        <input
                          aria-label={s.domain}
                          type="checkbox"
                          checked={all !== ids.includes(s.id)}
                          onChange={() =>
                            setIds(ids.includes(s.id) ? ids.filter((i) => i !== s.id) : [...ids, s.id])
                          }
                        />
                      </td>
                      <td>{s.domain}</td>
                      <td>{s.dr}</td>
                      <td>{s.country}</td>
                      <td>{s.supplier_count}</td>
                      <td>
                        {!s.is_active
                          ? 'Снят с продажи'
                          : s.available
                            ? 'Доступен'
                            : 'Нет активного предложения'}
                      </td>
                      <td>
                        <button className="btn sm" onClick={() => edit(s.id)}>
                          Изменить
                        </button>
                        {!s.is_active && (
                          <button
                            className="btn sm"
                            onClick={() =>
                              run(async () => {
                                await api('/admin/sites/' + s.id, {
                                  method: 'PATCH',
                                  body: { is_active: true },
                                })
                                return 'Сайт восстановлен'
                              })
                            }
                          >
                            Вернуть
                          </button>
                        )}
                      </td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
            {!data.total && <p>Сайтов нет</p>}
          </div>
          <Pager page={page} setPage={setPage} total={data.total} />
        </>
      )}
    </>
  )
}

const SITE_FIELDS = ['domain', 'dr', 'country']

function SiteEditRow({ s, removedCol, onSave, onCancel }) {
  const [v, setV] = useState(() => Object.fromEntries(SITE_FIELDS.map((k) => [k, s[k] ?? ''])))
  const save = () => onSave({ ...v, dr: +v.dr || 0 })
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
