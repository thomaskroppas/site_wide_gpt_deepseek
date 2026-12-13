import { useEffect, useState } from 'react'
import { useApp } from '../App'
import { api } from '../api'
import { Select } from './Controls'

function Bound({ label, value, save }) {
  const [draft, setDraft] = useState(null)
  const commit = () => {
    if (draft !== null && draft !== String(value || '')) save(draft)
    setDraft(null)
  }
  return (
    <label>
      {label}
      <input
        type="number"
        min="0"
        max="100"
        value={draft ?? value ?? ''}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.target.blur()
        }}
      />
    </label>
  )
}
export function Filters({ filters, update, countries = [] }) {
  const [open, setOpen] = useState(false)
  const geos = (filters.country || '').split(',').filter(Boolean)
  const count = Number(!!filters.drMin) + Number(!!filters.drMax) + geos.length
  return (
    <div>
      <button className="btn sm" aria-expanded={open} onClick={() => setOpen(!open)}>
        Фильтры ({count})
      </button>
      {open && (
        <div className="filters">
          {[
            ['drMin', 'DR от'],
            ['drMax', 'DR до'],
          ].map(([key, label]) => (
            <Bound
              key={key}
              label={label}
              value={filters[key]}
              save={(v) => update({ ...filters, [key]: v })}
            />
          ))}
          <fieldset>
            <legend>GEO</legend>
            <div className="row">
              {countries.map((c) => (
                <label className="check" key={c}>
                  <input
                    type="checkbox"
                    checked={geos.includes(c)}
                    onChange={(e) =>
                      update({
                        ...filters,
                        country: (e.target.checked ? [...geos, c] : geos.filter((x) => x !== c)).join(','),
                      })
                    }
                  />
                  {c}
                </label>
              ))}
            </div>
          </fieldset>
          <button className="btn sm" onClick={() => update({ q: filters.q || '' })}>
            Сбросить фильтры
          </button>
        </div>
      )}
    </div>
  )
}
function Quantity({ site, save }) {
  const [draft, setDraft] = useState(null)
  return (
    <input
      className="quantity"
      inputMode="numeric"
      aria-label={'Количество ссылок ' + site.domain}
      value={draft ?? (site.quantity || '')}
      onChange={(e) => {
        if (/^\d*$/.test(e.target.value)) setDraft(e.target.value)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter') e.target.blur()
      }}
      onBlur={() => {
        if (draft !== null && Number(draft) !== site.quantity) save(Number(draft))
        setDraft(null)
      }}
    />
  )
}
export default function SitePicker({ index = 0 }) {
  const { cart, change, busy } = useApp()
  const [filters, setFilters] = useState({}),
    [page, setPage] = useState(1),
    [limit, setLimit] = useState(50)
  const [sort, setSort] = useState('dr'),
    [desc, setDesc] = useState(true),
    [data, setData] = useState(null),
    [error, setError] = useState('')
  useEffect(() => {
    let live = true
    api('/sites?' + new URLSearchParams({ ...filters, page, limit, sort, desc, index }))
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
  }, [filters, page, limit, sort, desc, index, cart.version])
  const update = (f) => {
    setPage(1)
    setFilters(f)
  }
  const select = (selected, ids, quantity) =>
    change({ op: 'selection', index, selected, ids, filters, quantity })
  const g = cart.groups[index]
  return (
    <section className="picker stack">
      <div className="row">
        <input
          aria-label="Поиск по домену"
          placeholder="Поиск по домену"
          value={filters.q || ''}
          onChange={(e) => update({ ...filters, q: e.target.value })}
        />
        <Filters filters={filters} update={update} countries={data?.countries} />
      </div>
      {cart.mode === 'groups' && (
        <label className="check">
          <input
            type="checkbox"
            checked={g.exclude}
            onChange={(e) => change({ op: 'group', index, values: { exclude: e.target.checked } })}
          />
          Исключить ранее купленные доноры
        </label>
      )}
      <div className="picker-bar">
        <span>Найдено {data?.total ?? '…'}</span>
        <div className="row">
          <button className="btn sm" disabled={busy || !data?.total} onClick={() => select(true)}>
            Выбрать все по фильтру
          </button>
          <button className="btn sm" disabled={busy || !data?.total} onClick={() => select(false)}>
            Снять выбор по фильтру
          </button>
        </div>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th></th>
              {[
                ['domain', 'Website'],
                ['dr', 'DR'],
                ['country', 'GEO'],
              ].map(([key, label]) => (
                <th key={key}>
                  <button
                    className="btn ghost sm"
                    onClick={() => {
                      setSort(key)
                      setDesc(key === sort ? !desc : false)
                      setPage(1)
                    }}
                  >
                    {label}
                    {key === sort ? (desc ? ' ↓' : ' ↑') : ''}
                  </button>
                </th>
              ))}
              <th>Количество ссылок</th>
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
                <td>{s.domain}</td>
                <td>{s.dr}</td>
                <td>{s.country}</td>
                <td>
                  <Quantity site={s} save={(n) => select(n > 0, [s.id], n)} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data?.total === 0 && <p>Доступных сайтов по этому запросу пока нет.</p>}
      <div className="row">
        <button className="btn sm" disabled={page === 1} onClick={() => setPage(page - 1)}>
          Назад
        </button>
        <span>Страница {page}</span>
        <button
          className="btn sm"
          disabled={!data || page * limit >= data.total}
          onClick={() => setPage(page + 1)}
        >
          Далее
        </button>
        <Select
          aria-label="Строк на странице"
          value={limit}
          onChange={(e) => {
            setLimit(+e.target.value)
            setPage(1)
          }}
        >
          <option value={50}>50</option>
          <option value={100}>100</option>
        </Select>
      </div>
    </section>
  )
}
