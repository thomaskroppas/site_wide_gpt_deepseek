import { encodeFile } from '../components/ImportGroups'
import { Select, Calendar } from '../components/Controls'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtDate } from '../api'
import { Feedback, useData } from './Cabinet'
import { ask, notify } from '../components/Dialog'

const emptySupplier = { name: '', contact: '', note: '', active: true }
export function Suppliers() {
  const [rev, bump] = useState(0),
    [list, error] = useData('/admin/suppliers', rev),
    [s, edit] = useState(emptySupplier)
  const [text, setText] = useState(''),
    [price, setPrice] = useState(''),
    [remove, setRemove] = useState(false),
    [preview, setPreview] = useState(null),
    [file, setFile] = useState(null)
  const [msg, setMsg] = useState('')
  const key = useRef(crypto.randomUUID())
  function pick(v) {
    key.current = crypto.randomUUID()
    edit(v)
    setPreview(null)
    setMsg('')
    setText('')
    setFile(null)
  }
  async function save() {
    try {
      const row = await api('/admin/suppliers' + (s.id ? '/' + s.id : ''), {
        method: s.id ? 'PUT' : 'POST',
        body: {
          ...s,
          request_key: key.current,
          ...(!s.id && file
            ? {
                offers: {
                  ...(file.name.toLowerCase().endsWith('.xlsx')
                    ? { xlsx: await encodeFile(file) }
                    : { text: await file.text() }),
                  common_price: price || null,
                },
              }
            : {}),
        },
      })
      edit(row)
      bump(rev + 1)
      setMsg('Сохранено')
    } catch (e) {
      setMsg(e.message)
    }
  }
  async function prices(apply) {
    try {
      let xlsx,
        content = text
      if (file && !file.name.toLowerCase().endsWith('.xlsx')) {
        if (file.size > 2000000) throw new Error('Файл больше 2 МБ')
        content = await file.text()
      } else if (file) {
        if (file.size > 2000000) throw new Error('Файл больше 2 МБ')
        let b = ''
        for (const v of new Uint8Array(await file.arrayBuffer())) b += String.fromCharCode(v)
        xlsx = btoa(b)
      }
      const r = await api('/admin/suppliers/' + s.id + '/offers', {
        method: 'POST',
        body: { text: content, xlsx, common_price: price || null, remove_missing: remove, apply },
      })
      setPreview(apply ? null : r)
      setMsg(apply ? 'Прайс сохранён' : '')
    } catch (e) {
      setMsg(e.message)
    }
  }
  return (
    <>
      <h2>Поставщики</h2>
      {!list ? (
        <Feedback error={error} />
      ) : (
        <div className="row wrap">
          {list.map((v) => (
            <button key={v.id} className="btn sm" onClick={() => pick(v)}>
              {v.name}
            </button>
          ))}
          <button className="btn ghost sm" onClick={() => pick(emptySupplier)}>
            Новый поставщик
          </button>
        </div>
      )}
      <div className="card stack">
        {Object.entries({
          name: 'Название',
          contact: 'Контакт',
          note: 'Внутренний комментарий',
        }).map(([k, label]) => (
          <label key={k}>
            {label}
            <input type="text" value={s[k] ?? ''} onChange={(e) => edit({ ...s, [k]: e.target.value })} />
          </label>
        ))}
        <label className="check">
          <input
            type="checkbox"
            checked={s.active}
            onChange={(e) => edit({ ...s, active: e.target.checked })}
          />
          Активен
        </label>
        {!s.id && (
          <>
            <label className="btn file">
              Прикрепить список сайтов
              <input
                type="file"
                accept=".xlsx,.tsv,.csv,.txt"
                onChange={(e) => setFile(e.target.files[0])}
              />
            </label>
            {file && (
              <>
                <span>{file.name}</span>
                <label>
                  Общая цена для списка
                  <input
                    type="number"
                    min="0"
                    step=".0001"
                    value={price}
                    onChange={(e) => setPrice(e.target.value)}
                  />
                </label>
              </>
            )}
          </>
        )}
        <button className="btn" disabled={!s.name.trim()} onClick={save}>
          Сохранить поставщика
        </button>
      </div>
      {s.id && (
        <div className="card stack">
          <h3>Предложения · {s.name}</h3>
          <label>
            Website и Price
            <textarea
              value={text}
              onChange={(e) => {
                setText(e.target.value)
                setPreview(null)
              }}
            />
          </label>
          <label className="btn file">
            Загрузить или обновить прайс
            <input
              type="file"
              key={s.id}
              accept=".xlsx,.csv,.tsv,.txt"
              onChange={(e) => {
                setFile(e.target.files[0])
                setPreview(null)
              }}
            />
          </label>
          <label>
            Общая цена для списка
            <input
              type="number"
              step=".0001"
              min="0"
              value={price}
              onChange={(e) => {
                setPrice(e.target.value)
                setPreview(null)
              }}
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={remove}
              onChange={(e) => {
                setRemove(e.target.checked)
                setPreview(null)
              }}
            />
            Снять отсутствующие предложения
          </label>
          <button className="btn" onClick={() => prices(false)}>
            Предпросмотр прайса
          </button>
          {preview && (
            <>
              <p>
                Строк {preview.rows.length} · Снять {preview.removed}
              </p>
              <pre>
                {preview.errors.join('\n') ||
                  preview.rows
                    .slice(0, 100)
                    .map((v) => v.domain + ' · ' + (v.previous ?? '—') + ' → ' + v.price)
                    .join('\n')}
              </pre>
              <button
                className="btn primary"
                disabled={!preview.rows.length || !!preview.errors.length}
                onClick={() => prices(true)}
              >
                Применить прайс
              </button>
            </>
          )}
        </div>
      )}
      {msg && <p role="status">{msg}</p>}
    </>
  )
}

const results = {
  verified: 'Проверка успешна',
  not_configured: 'Проверка не настроена',
  unconfirmed: 'Нет подтверждённой транзакции',
  wrong_token: 'Неверный контракт',
  wrong_recipient: 'Другой получатель',
  wrong_amount: 'Сумма отличается',
  too_early: 'До создания счёта',
  ambiguous: 'Несколько событий перевода',
  unavailable: 'TronGrid недоступен',
  failed: 'Транзакция завершилась ошибкой',
}
function PaymentChecks({ claim: c }) {
  const unknown = 'Нет результата',
    ok = 'Подтверждено',
    r = c.result
  const receipt = [
    'verified',
    'wrong_amount',
    'wrong_recipient',
    'wrong_token',
    'ambiguous',
    'too_early',
    'failed',
  ].includes(r)
  const timed = ['verified', 'wrong_amount', 'wrong_recipient', 'wrong_token', 'ambiguous'].includes(r)
  const token = ['verified', 'wrong_amount', 'wrong_recipient'].includes(r)
  const rows = [
    ['Подтверждение сети TRON', receipt ? ok : r === 'unconfirmed' ? 'Ожидается' : unknown],
    ['Время операции', timed ? ok : r === 'too_early' ? 'Ранее создания заказа' : unknown],
    [
      'Сеть и контракт USDT TRC20',
      token ? ok : r === 'wrong_token' ? 'Событие USDT не прошло проверку' : unknown,
    ],
    [
      'Адрес получателя',
      ['verified', 'wrong_amount'].includes(r) ? ok : r === 'wrong_recipient' ? 'Не совпадает' : unknown,
    ],
    ['Сумма', r === 'verified' ? ok : r === 'wrong_amount' ? 'Не совпадает' : unknown],
    ['Зачёт хэша', c.credited ? 'Уже зачтён' : 'Свободен'],
    ['Конфликт заявок', c.conflict ? 'Есть' : 'Нет'],
  ]
  return (
    <dl className="payment-checks">
      {rows.map(([key, v]) => (
        <div key={key}>
          <dt>{key}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  )
}
export function Review({ order: o, update, reload }) {
  const [wallet, setWallet] = useState(''),
    [reason, setReason] = useState(''),
    [busy, setBusy] = useState(false)
  const call = async (fn) => {
    setBusy(true)
    try {
      await fn()
    } catch (e) {
      notify(e.message)
      reload?.()
    } finally {
      setBusy(false)
    }
  }
  const review = (action, hash) =>
    call(async () =>
      update(
        await api(`/admin/orders/${o.id}/payment/${action}`, { method: 'POST', body: { tx_hash: hash } }),
      ),
    )
  return (
    <>
      {!o.network && !o.paid_at && (
        <div className="card stack">
          <h3>Реквизиты исторического счёта</h3>
          <label>
            Исходный кошелёк
            <input value={wallet} onChange={(e) => setWallet(e.target.value)} />
          </label>
          <label>
            Основание подтверждения
            <input value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
          <button
            className="btn"
            onClick={() =>
              call(async () => {
                await api(`/admin/orders/${o.id}/legacy-wallet`, {
                  method: 'PUT',
                  body: { wallet, reason },
                })
                update(await api('/admin/orders/' + o.id))
              })
            }
          >
            Зафиксировать адрес
          </button>
        </div>
      )}
      {!!o.submissions?.length && (
        <div className="card">
          <h3>Проверка оплаты</h3>
          {o.submissions.map((c) => (
            <div key={c.hash}>
              <code className="break">{c.hash}</code>
              <PaymentChecks claim={c} />
              <p>
                {results[c.result] || c.result}
                {c.conflict ? ' · Конфликт заявок' : ''}
              </p>
              {o.status === 'payment_review' && c.active && (
                <div className="row">
                  <button className="btn sm" disabled={busy} onClick={() => review('verify', c.hash)}>
                    Перепроверить
                  </button>
                  <button
                    className="btn primary sm"
                    disabled={busy || c.result !== 'verified' || c.conflict}
                    onClick={() => review('confirm', c.hash)}
                  >
                    Подтвердить оплату
                  </button>
                  <button className="btn ghost sm" disabled={busy} onClick={() => review('reject', c.hash)}>
                    Отклонить заявку
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </>
  )
}

export function Distribution({ o }) {
  const [rev, bump] = useState(0),
    [data, setData] = useState(null),
    [error, setError] = useState(''),
    [algorithm, setAlgorithm] = useState('A')
  const [batches, be] = useData('/admin/batches?oid=' + o.id, rev)
  useEffect(() => {
    setData(null)
    setError('')
    if (batches && !batches.length)
      api('/admin/orders/' + o.id + '/plans')
        .then(setData)
        .catch((e) => setError(e.message))
  }, [o.id, batches])
  const action = async (path, body) => {
    try {
      await api('/admin/orders/' + o.id + '/' + path, { method: 'POST', body })
      bump(rev + 1)
    } catch (e) {
      setError(e.message)
    }
  }
  if (!batches) return <Feedback error={be} />
  if (batches.length)
    return (
      <section className="card">
        <h3>Пакеты заказа</h3>
        {batches.map((b) => (
          <BatchCard key={b.id} b={b} refresh={() => bump(rev + 1)} />
        ))}
      </section>
    )
  return (
    <section className="card">
      <h3>Распределение заказа</h3>
      {!data ? (
        <Feedback error={error} />
      ) : (
        <>
          {o.mode === 'auto' && (
            <label className="check">
              <input
                type="checkbox"
                checked={data.whole}
                onChange={(e) => action('auto', { whole: e.target.checked })}
              />
              Выбор по всей базе
            </label>
          )}
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  {[
                    'План',
                    'По поставщикам · ссылки / стоимость',
                    'Стоимость',
                    'Валовая прибыль',
                    'Маржа',
                    'Недобор до 10',
                  ].map((t) => (
                    <th key={t}>{t}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {Object.entries(data.plans).map(([k, v]) => (
                  <tr key={k}>
                    <td>
                      <label>
                        <input
                          type="radio"
                          name="plan"
                          checked={algorithm === k}
                          onChange={() => setAlgorithm(k)}
                        />
                        {k === 'A' ? 'A · Максимальная прибыль' : 'B · Минимум 10 каждому'}
                      </label>
                    </td>
                    <td>
                      {Object.entries(v.suppliers).map(([s, r]) => (
                        <p key={s}>
                          {r.name} · {r.count} / {r.cost}
                        </p>
                      ))}
                    </td>
                    <td>{v.cost}</td>
                    <td>{v.profit}</td>
                    <td>{Number(v.margin).toFixed(2)}%</td>
                    <td>{v.shortfall}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.price_changes > 0 && (
            <p className="alert">
              С оформления изменилась закупочная цена для {data.price_changes} позиций.
            </p>
          )}
          <details>
            <summary>Позиции выбранного плана</summary>
            <ul>
              {data.plans[algorithm].positions.slice(0, 100).map((row) => (
                <li key={row.item_id}>
                  Позиция #{row.item_id} · поставщик #{row.supplier_id} · {row.cost} USDT
                </li>
              ))}
            </ul>
            {data.plans[algorithm].positions.length > 100 && <p>Показаны первые 100 позиций.</p>}
          </details>
          <p>
            Разница стоимости B − A: {(Number(data.plans.B.cost) - Number(data.plans.A.cost)).toFixed(4)}{' '}
            USDT
          </p>
          {!!data.missing.length && (
            <p className="alert error">Без предложения {data.missing.length} позиций</p>
          )}
          <button
            className="btn primary"
            disabled={!!data.missing.length}
            onClick={async () => {
              if (await ask('Утвердить назначения и подготовить файлы?'))
                action('allocate', { algorithm, digest: data.plans[algorithm].digest })
            }}
          >
            Утвердить план
          </button>
          {error && <p className="alert error">{error}</p>}
        </>
      )}
    </section>
  )
}

function BatchCard({ b, refresh }) {
  const [edit, setEdit] = useState(false),
    [hash, setHash] = useState(b.payout_hash || ''),
    [amount, setAmount] = useState(b.payout_amount ?? b.cost),
    [note, setNote] = useState(b.payout_comment || ''),
    [msg, setMsg] = useState('')
  const act = async (path, method, body) => {
    try {
      const r = await api(path, { method, body })
      setEdit(false)
      setMsg(
        r.related?.length
          ? 'Связанные пакеты: ' + r.related.join(', ') + ' · учтено ' + r.accounted
          : 'Сохранено',
      )
      refresh()
    } catch (e) {
      setMsg(e.message)
    }
  }
  return (
    <article className="card stack">
      <h3>{b.title}</h3>
      <span>
        Заказ <Link to={'/admin/orders/' + b.order_id}>#{b.order_id}</Link> · Поставщик #{b.supplier_id} ·{' '}
        {b.cost} USDT
      </span>
      <p>
        {b.url ? (
          <a href={b.url} target="_blank" rel="noreferrer">
            Открыть таблицу
          </a>
        ) : b.state === 'google_unconfigured' ? (
          'Google не подключён'
        ) : (
          'Подготовка таблицы'
        )}{' '}
        · {b.state} · {fmtDate(b.synced_at) || 'Синхронизации ещё не было'}
      </p>
      {b.url?.startsWith('/api/admin/demo/sheets/') && (
        <button className="btn sm" onClick={() => act(b.url.slice(4) + '/done', 'POST')}>
          Отметить Done в демотаблице
        </button>
      )}
      {b.state === 'awaiting_reconciliation' && (
        <button
          className="btn"
          onClick={async () => {
            if (
              await ask(
                'Вы проверили папку Drive и отсутствие дубликатов? Разрешить повторное создание при отсутствии файла?',
              )
            )
              act('/admin/google/batches/' + b.id + '/reconcile', 'POST')
          }}
        >
          Сверить результат создания
        </button>
      )}
      <div className="row">
        <button
          className="btn sm"
          onClick={() => act('/admin/google/batches/' + b.id + '/refresh', 'POST')}
        >
          Обновить прогресс
        </button>
        <button
          className="btn sm"
          onClick={() => act('/admin/batches/' + b.id + '/handoff', 'PATCH', { handed: !b.handed_at })}
        >
          {b.handed_at ? 'Снять отметку передачи' : 'Передано поставщику'}
        </button>
      </div>
      <div className="row">
        <label>
          Хэш транзакции
          <input
            value={edit ? hash : b.payout_hash || ''}
            readOnly={!edit}
            onChange={(e) => setHash(e.target.value)}
          />
        </label>
        <button
          className="btn sm"
          aria-label="Изменить"
          onClick={() => {
            setHash(b.payout_hash || '')
            setAmount(b.payout_amount ?? b.cost)
            setEdit(true)
          }}
        >
          ✎
        </button>
        <button
          className="btn sm"
          aria-label="Сохранить"
          disabled={
            !edit ||
            !/^[a-f0-9]{64}$/i.test(hash.trim()) ||
            (hash.trim().toLowerCase() === b.payout_hash &&
              Number(amount) === Number(b.payout_amount) &&
              note === (b.payout_comment || ''))
          }
          onClick={() =>
            act('/admin/batches/' + b.id + '/payout', 'PUT', {
              tx_hash: hash.trim(),
              amount,
              comment: note,
            })
          }
        >
          💾
        </button>
      </div>
      {edit && (
        <div className="row">
          <label>
            Сумма этого пакета
            <input
              type="number"
              min="0"
              step=".0001"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>
          <label>
            Комментарий
            <input value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <button className="btn ghost sm" onClick={() => setEdit(false)}>
            Отмена
          </button>
        </div>
      )}
      {msg && <p>{msg}</p>}
    </article>
  )
}
export function Batches() {
  const [rev, bump] = useState(0),
    [batches, e] = useData('/admin/batches', rev),
    [g, ge] = useData('/admin/google/status', rev)
  async function google() {
    try {
      const r = await api('/admin/google/' + (g.connected ? 'disconnect' : 'connect'), { method: 'POST' })
      if (r.url) window.location.assign(r.url)
      else bump(rev + 1)
    } catch (e) {
      notify(e.message)
    }
  }
  return (
    <>
      <h2>Пакеты и Google</h2>
      {!g ? (
        <Feedback error={ge} />
      ) : (
        <div className="card">
          <p>{g.connected ? 'Google подключён' : 'Google не подключён'}</p>
          <button className="btn" disabled={!g.configured} onClick={google}>
            {g.connected ? 'Отключить Google' : 'Подключить Google'}
          </button>
        </div>
      )}
      {!batches ? (
        <Feedback error={e} />
      ) : (
        batches.map((b) => <BatchCard key={b.id} b={b} refresh={() => bump(rev + 1)} />)
      )}
    </>
  )
}
export function Finance() {
  const [start, setStart] = useState(''),
    [end, setEnd] = useState('')
  const [supplier, setSupplier] = useState(''),
    [suppliers] = useData('/admin/suppliers')
  const params = new URLSearchParams()
  if (supplier) params.set('supplier_id', supplier)
  if (start) params.set('start', start)
  if (end) params.set('end', end)
  const [d, e] = useData('/admin/finance?' + params)
  return (
    <>
      <h2>Финансы</h2>
      <div className="filters">
        <Select aria-label="Поставщик" value={supplier} onChange={(e) => setSupplier(e.target.value)}>
          <option value="">Все поставщики</option>
          {suppliers?.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </Select>
        <label>
          С
          <Calendar
            aria-label="Начало периода"
            max={end}
            value={start}
            onChange={(e) => setStart(e.target.value)}
          />
        </label>
        <label>
          По
          <Calendar
            aria-label="Конец периода"
            min={start}
            value={end}
            onChange={(e) => setEnd(e.target.value)}
          />
        </label>
      </div>
      {!d ? (
        <Feedback error={e} />
      ) : (
        <div className="card">
          <dl className="kv">
            {Object.entries({
              revenue: 'Подтверждённая выручка',
              plan_cost: 'Плановая себестоимость',
              cost: 'Себестоимость с корректировками',
              unallocated: 'Выручка без утверждённой себестоимости',
              profit: 'Валовая прибыль по распределённым заказам',
              margin: 'Маржа, %',
              orders: 'Оплаченных заказов',
            }).map(([k, l]) => (
              <div key={k}>
                <dt>{l}</dt>
                <dd>{Number(d[k]).toLocaleString('ru-RU')}</dd>
              </div>
            ))}
          </dl>
          <div className="table-wrap">
            {' '}
            <table>
              <thead>
                <tr>
                  {['Поставщик', 'Ссылок', 'Начислено', 'Оплачено', 'Остаток'].map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {Object.entries(d.suppliers).map(([s, r]) => (
                  <tr key={s}>
                    <td>#{s}</td>
                    <td>{r.links}</td>
                    <td>{r.cost}</td>
                    <td>{r.paid}</td>
                    <td>{r.balance}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </>
  )
}
export function Journal() {
  const [offset, setOffset] = useState(0),
    [d, e] = useData('/admin/audit?offset=' + offset)
  const [revision, setRevision] = useState(0)
  const [jobs, jerr] = useData('/admin/jobs', revision)
  const retry = async (key) => {
    if (!(await ask('Вы сверили результат предыдущей попытки? Повторить задание?'))) return
    try {
      await api('/admin/jobs/' + encodeURIComponent(key) + '/retry', { method: 'POST' })
      setRevision(revision + 1)
    } catch (e) {
      notify(e.message)
    }
  }
  return (
    <>
      <h2>Журнал действий</h2>
      {jerr && <Feedback error={jerr} />}
      {jobs?.length > 0 && (
        <div className="card">
          <h3>Задания, требующие внимания</h3>
          {jobs.map((job) => (
            <p key={job.key}>
              {job.kind} · {job.key} · {job.error || job.state} · попыток {job.attempts}{' '}
              <button className="btn sm" onClick={() => retry(job.key)}>
                Повторить после сверки
              </button>
            </p>
          ))}
        </div>
      )}
      {!d ? (
        <Feedback error={e} />
      ) : (
        <>
          <div className="card table-wrap">
            <table>
              <thead>
                <tr>
                  {['UTC', 'Кто', 'Действие', 'Объект', 'Изменения'].map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {d.map((v, i) => (
                  <tr key={i}>
                    <td>{v.at}</td>
                    <td>{v.actor || 'Система'}</td>
                    <td>{v.action}</td>
                    <td>{v.target}</td>
                    <td className="break">{v.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <button className="btn sm" disabled={!offset} onClick={() => setOffset(offset - 100)}>
            Назад
          </button>
          <button className="btn sm" disabled={d.length < 100} onClick={() => setOffset(offset + 100)}>
            Далее
          </button>
        </>
      )}
    </>
  )
}

export function AssignmentControls({ item, done }) {
  const [domain, setDomain] = useState(''),
    [choice, setChoice] = useState(null),
    [sid, setSid] = useState(''),
    [reason, setReason] = useState(''),
    [incurred, setIncurred] = useState('0'),
    [cost, setCost] = useState(String(item.cost ?? 0))
  const options = async () => {
    try {
      const c = await api('/admin/items/' + item.id + '/alternatives?' + new URLSearchParams({ domain }))
      setChoice(c)
      setSid(String(c.options[0]?.supplier_id || ''))
    } catch (e) {
      notify(e.message)
    }
  }
  const move = async () => {
    const v = choice.options.find((r) => String(r.supplier_id) === sid)
    if (
      !v ||
      !(await ask(
        'Подготовить новый пакет? Прежнему поставщику потребуется вручную сообщить об отмене строки.',
      ))
    )
      return
    try {
      await api('/admin/items/' + item.id + '/reassign', {
        method: 'POST',
        body: { ...v, expected_key: choice.key, reason, incurred },
      })
      setChoice(null)
      done()
    } catch (e) {
      notify(e.message)
    }
  }
  return (
    <details>
      <summary>Назначение и себестоимость</summary>
      <div className="stack">
        {item.disputed && <p className="alert">Расхождение строки · {JSON.stringify(item.observed)}</p>}
        <label>
          Уточнённая себестоимость
          <input
            type="number"
            step=".0001"
            min="0"
            value={cost}
            onChange={(e) => setCost(e.target.value)}
          />
        </label>
        <button
          className="btn sm"
          onClick={async () => {
            try {
              await api('/admin/items/' + item.id, { method: 'PATCH', body: { cost } })
              done()
            } catch (e) {
              notify(e.message)
            }
          }}
        >
          Сохранить стоимость
        </button>
        <label>
          Донор для замены
          <input
            placeholder={item.domain}
            value={domain}
            onChange={(e) => {
              setDomain(e.target.value)
              setChoice(null)
            }}
          />
        </label>
        <button className="btn sm" onClick={options}>
          Найти предложения
        </button>
        {choice &&
          (!choice.options.length ? (
            <p>Предложений нет</p>
          ) : (
            <>
              <Select
                aria-label="Альтернативный поставщик"
                value={sid}
                onChange={(e) => setSid(e.target.value)}
              >
                {choice.options.map((o) => (
                  <option key={o.supplier_id} value={o.supplier_id}>
                    #{o.supplier_id} · {o.price} USDT
                  </option>
                ))}
              </Select>
              <label>
                Причина замены
                <input value={reason} onChange={(e) => setReason(e.target.value)} />
              </label>
              <label>
                Расход по прежнему назначению
                <input
                  type="number"
                  min="0"
                  step=".0001"
                  value={incurred}
                  onChange={(e) => setIncurred(e.target.value)}
                />
              </label>
              <button className="btn sm" disabled={reason.trim().length < 3} onClick={move}>
                Переназначить
              </button>
            </>
          ))}
      </div>
    </details>
  )
}
