import { useEffect, useMemo, useState } from 'react'
import { api, fmtNum } from '../api'
import { notify } from './Dialog'

let cache = null
export function useSites() {
  const [sites, setSites] = useState(cache)
  useEffect(() => {
    api('/sites').then(s => { cache = s; setSites(s) }).catch(e => notify(`Не удалось загрузить сайты: ${e.message}`))
  }, [])
  return sites
}

const empty = { q: '', drMin: '', drMax: '', trafficMin: '', country: '', language: '', category: '' }
const PAGE = 200

export default function SitePicker({ sites, selected, onChange }) {
  const [f, setF] = useState(empty)
  const [sort, setSort] = useState({ key: 'dr', dir: -1 })
  const [limit, setLimit] = useState(PAGE)
  const sel = useMemo(() => new Set(selected), [selected])
  const options = key => [...new Set(sites.map(s => s[key]).filter(Boolean))].sort()

  const filtered = useMemo(() => {
    const q = f.q.trim().toLowerCase()
    return sites.filter(s =>
      (!q || s.domain.includes(q)) &&
      (f.drMin === '' || s.dr >= +f.drMin) && (f.drMax === '' || s.dr <= +f.drMax) &&
      (f.trafficMin === '' || s.traffic >= +f.trafficMin) &&
      (!f.country || s.country === f.country) && (!f.language || s.language === f.language) &&
      (!f.category || s.category === f.category)
    ).sort((a, b) => (a[sort.key] > b[sort.key] ? 1 : a[sort.key] < b[sort.key] ? -1 : 0) * sort.dir)
  }, [sites, f, sort])

  const set = (k, v) => { setF({ ...f, [k]: v }); setLimit(PAGE) }
  const allChecked = filtered.length > 0 && filtered.every(s => sel.has(s.id))
  const toggle = id => onChange(sel.has(id) ? selected.filter(x => x !== id) : [...selected, id])
  const selectAll = () => onChange([...new Set([...selected, ...filtered.map(s => s.id)])])
  const unselectFiltered = () => { const ids = new Set(filtered.map(s => s.id)); onChange(selected.filter(x => !ids.has(x))) }
  const th = (key, label) => (
    <th className="sortable" onClick={() => setSort({ key, dir: sort.key === key ? -sort.dir : key === 'domain' ? 1 : -1 })}>
      {label}{sort.key === key ? (sort.dir > 0 ? ' ↑' : ' ↓') : ''}
    </th>
  )

  return (
    <div className="picker">
      <div className="filters">
        <input aria-label="Поиск по домену" placeholder="Поиск по домену" value={f.q} onChange={e => set('q', e.target.value)} />
        <input type="number" aria-label="DR от" placeholder="DR от" value={f.drMin} onChange={e => set('drMin', e.target.value)} />
        <input type="number" aria-label="DR до" placeholder="DR до" value={f.drMax} onChange={e => set('drMax', e.target.value)} />
        <input type="number" aria-label="Трафик от" placeholder="Трафик от" value={f.trafficMin} onChange={e => set('trafficMin', e.target.value)} />
        {[['country', 'Страна'], ['language', 'Язык'], ['category', 'Тематика']].map(([k, label]) => (
          <select key={k} aria-label={label} value={f[k]} onChange={e => set(k, e.target.value)}>
            <option value="">{label}: все</option>
            {options(k).map(o => <option key={o}>{o}</option>)}
          </select>
        ))}
        <button className="btn ghost sm" onClick={() => { setF(empty); setLimit(PAGE) }}>Сбросить фильтры</button>
      </div>
      <div className="picker-bar">
        <span className="muted">Найдено: <b>{filtered.length}</b> · Выбрано: <b>{selected.length}</b></span>
        <span className="row">
          <button className="btn sm" onClick={selectAll} disabled={!filtered.length}>Выбрать все{filtered.length !== sites.length ? ' отфильтрованные' : ''} ({filtered.length})</button>
          {selected.length > 0 && <button className="btn ghost sm" onClick={unselectFiltered}>Снять выбор</button>}
        </span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th className="w1"><input type="checkbox" checked={allChecked} onChange={() => (allChecked ? unselectFiltered() : selectAll())} aria-label="Выбрать все" /></th>
              {th('domain', 'Сайт')}{th('dr', 'DR')}{th('traffic', 'Трафик')}{th('country', 'Страна')}{th('language', 'Язык')}{th('category', 'Тематика')}
            </tr>
          </thead>
          <tbody>
            {filtered.slice(0, limit).map(s => (
              <tr key={s.id} className={sel.has(s.id) ? 'selected' : ''} onClick={() => toggle(s.id)}>
                <td><input type="checkbox" checked={sel.has(s.id)} readOnly aria-label={s.domain} /></td>
                <td className="domain">{s.domain}</td><td>{s.dr}</td><td>{fmtNum(s.traffic)}</td>
                <td>{s.country}</td><td>{s.language}</td><td>{s.category}</td>
              </tr>
            ))}
            {!filtered.length && <tr><td colSpan="7" className="center muted">Ничего не найдено</td></tr>}
          </tbody>
        </table>
      </div>
      {filtered.length > limit && <button className="btn ghost wide" onClick={() => setLimit(limit + PAGE)}>Показать ещё ({filtered.length - limit})</button>}
    </div>
  )
}
