import { Link } from 'react-router-dom'
import { useState } from 'react'
import { useApp } from '../App'
import { Mode } from './Sites'
import GroupFields from '../components/GroupFields'
import SitePicker from '../components/SitePicker'
import ImportGroups from '../components/ImportGroups'

export function Groups({ pick = false }) {
  const { cart, change, busy } = useApp()
  const [open, setOpen] = useState(null)
  return (
    <>
      <ImportGroups />
      {cart.groups.map((g, i) => (
        <div className="card group" key={i}>
          <div className="group-head">
            <h3>Список {i + 1}</h3>
            {cart.groups.length > 1 && (
              <button
                className="btn ghost sm"
                disabled={busy}
                onClick={() => change({ op: 'remove', index: i })}
              >
                Удалить
              </button>
            )}
          </div>
          <GroupFields
            group={g}
            auto={cart.mode === 'auto'}
            edit={(values) => change({ op: 'group', index: i, values })}
          />
          {cart.mode === 'auto' && (
            <details>
              <summary>Фильтры доноров</summary>
              <div className="filters">
                {Object.entries({
                  country: 'Страна',
                  language: 'Язык',
                  category: 'Тематика',
                  drMin: 'DR от',
                  trafficMin: 'Трафик от',
                }).map(([k, label]) => (
                  <label key={k}>
                    {label}
                    <input
                      defaultValue={g.filters[k] || ''}
                      key={g.filters[k] || ''}
                      onBlur={(e) =>
                        change({
                          op: 'group',
                          index: i,
                          values: { filters: { ...g.filters, [k]: e.target.value } },
                        })
                      }
                    />
                  </label>
                ))}
              </div>
            </details>
          )}
          {pick && (
            <>
              <div className="row">
                <span>Доноров {g.selected}</span>
                <button className="btn sm" onClick={() => setOpen(open === i ? null : i)}>
                  {open === i ? 'Готово' : 'Выбрать сайты'}
                </button>
                {i > 0 && (
                  <select
                    aria-label="Скопировать доноров"
                    value=""
                    onChange={(e) => change({ op: 'copy', index: i, source: Number(e.target.value) })}
                  >
                    <option value="">Скопировать доноров из списка</option>
                    {cart.groups.slice(0, i).map((_, j) => (
                      <option key={j} value={j}>
                        {j + 1}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              {open === i && <SitePicker index={i} />}
            </>
          )}
        </div>
      ))}
      <button className="btn ghost wide" disabled={busy} onClick={() => change({ op: 'append' })}>
        + Добавить акцептор
      </button>
    </>
  )
}
export default function Plan() {
  return (
    <>
      <div className="page-head">
        <h1>Сквозные ссылки</h1>
      </div>
      <Mode mode="groups" label="Создать список размещений">
        <Groups pick />
        <div className="sticky-bar">
          <Link className="btn primary" to="/cart">
            В корзину
          </Link>
        </div>
      </Mode>
    </>
  )
}
