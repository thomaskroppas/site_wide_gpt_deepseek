import { useEffect, useState } from 'react'
import { api, fmtNum } from '../api'
import { useApp } from '../App'

const labels = {
  q: 'Поиск по домену',
  drMin: 'DR от',
  drMax: 'DR до',
  trafficMin: 'Трафик от',
  country: 'Страна',
  language: 'Язык',
  category: 'Тематика',
}
const columns = {
  domain: 'Сайт',
  dr: 'DR',
  traffic: 'Трафик',
  country: 'Страна',
  language: 'Язык',
  category: 'Тематика',
}

export default function SitePicker({ index = 0 }) {
  const { cart, change, busy } = useApp()
  const [f, setF] = useState({})
  const [page, setPage] = useState(1)
  const [sort, setSort] = useState('dr')
  const [desc, setDesc] = useState(true)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    const params = new URLSearchParams({ ...f, page, sort, desc, index })
    setData(null)
    api('/sites?' + params)
      .then((x) => {
        if (live) {
          setData(x)
          setError('')
        }
      })
      .catch((e) => live && setError(e.message))
    return () => {
      live = false
    }
  }, [f, page, sort, desc, cart.version, index])
  const select = (selected, ids) => change({ op: 'selection', index, selected, ids, filters: f })
  return (
    <section className="picker">
      <div className="filters">
        {Object.entries(labels).map(([k, label]) => (
          <input
            key={k}
            aria-label={label}
            placeholder={label}
            value={f[k] || ''}
            type={['drMin', 'drMax', 'trafficMin'].includes(k) ? 'number' : 'text'}
            onChange={(e) => {
              setF({ ...f, [k]: e.target.value })
              setPage(1)
            }}
          />
        ))}
        <button
          className="btn ghost sm"
          onClick={() => {
            setF({})
            setPage(1)
          }}
        >
          Сбросить фильтры
        </button>
      </div>
      {error && <p className="alert error">{error}</p>}
      <div className="picker-bar">
        <span>Найдено {data?.total ?? '…'}</span>
        <div className="row">
          <button className="btn sm" disabled={busy || !data?.total} onClick={() => select(true)}>
            Выбрать все по фильтру
          </button>
          <button className="btn ghost sm" disabled={busy || !data?.total} onClick={() => select(false)}>
            Снять выбор по фильтру
          </button>
        </div>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th></th>
              {Object.entries(columns).map(([k, label]) => (
                <th key={k}>
                  <button
                    className="btn ghost sm"
                    onClick={() => {
                      setSort(k)
                      setDesc(k === sort ? !desc : false)
                      setPage(1)
                    }}
                  >
                    {label}
                    {k === sort ? (desc ? ' ↓' : ' ↑') : ''}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data?.items.map((s) => (
              <tr key={s.id}>
                <td>
                  <input
                    aria-label={s.domain}
                    type="checkbox"
                    checked={s.selected}
                    disabled={busy}
                    onChange={(e) => select(e.target.checked, [s.id])}
                  />
                </td>
                {Object.keys(columns).map((k) => (
                  <td key={k}>{k === 'traffic' ? fmtNum(s[k]) : s[k]}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="row">
        <button className="btn sm" disabled={page === 1} onClick={() => setPage(page - 1)}>
          Назад
        </button>
        <span>Страница {page}</span>
        <button
          className="btn sm"
          disabled={!data || page * 50 >= data.total}
          onClick={() => setPage(page + 1)}
        >
          Далее
        </button>
      </div>
    </section>
  )
}
