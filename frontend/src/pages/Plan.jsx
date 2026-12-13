import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useApp } from '../App'
import { Mode } from './Sites'
import { api, linkPrice } from '../api'
import GroupFields from '../components/GroupFields'
import SitePicker, { Filters } from '../components/SitePicker'
import ImportGroups from '../components/ImportGroups'
import { Modal, Select } from '../components/Controls'

export function ReviewButton() {
  const { cart, config, busy } = useApp(),
    nav = useNavigate()
  return (
    <div className="sticky-bar">
      <span>
        {cart.mode !== 'auto' && 'Доноров ' + cart.unique + ' · '}Ссылок {cart.count} · $
        {cart.count * linkPrice(config, cart.mode)}
      </span>
      <button
        className="btn primary"
        disabled={busy || !cart.ready || !cart.count}
        onClick={() => nav('/cart')}
      >
        В корзину
      </button>
    </div>
  )
}
export function Groups({ pick = false }) {
  const { cart, change, busy, config } = useApp(),
    [open, setOpen] = useState(null),
    [countries, setCountries] = useState([])
  useEffect(() => {
    if (cart.mode === 'auto')
      api('/sites?limit=1')
        .then((d) => setCountries(d.countries))
        .catch(() => {})
  }, [cart.mode])
  return (
    <>
      <ImportGroups />
      {cart.groups.map((g, i) => (
        <section className="card stack" key={i}>
          <div className="group-head">
            <h3>Список {i + 1}</h3>
            {cart.groups.length > 1 && (
              <button className="btn sm" onClick={() => change({ op: 'remove', index: i })}>
                Удалить
              </button>
            )}
          </div>
          <GroupFields
            group={g}
            auto={cart.mode === 'auto'}
            edit={(values) => change({ op: 'group', index: i, values })}
          />
          {cart.mode === 'sites' && (
            <label className="check">
              <input
                type="checkbox"
                checked={g.exclude}
                onChange={(e) => change({ op: 'group', index: i, values: { exclude: e.target.checked } })}
              />
              Исключить ранее купленные доноры
            </label>
          )}
          {cart.mode === 'auto' && (
            <Filters
              filters={g.filters}
              countries={countries}
              update={(filters) => change({ op: 'group', index: i, values: { filters } })}
            />
          )}
          {pick && (
            <div className="row">
              <button className="btn primary" onClick={() => setOpen(i)}>
                Выбрать сайты
              </button>
              <span>
                Доноров {g.selected} · Ссылок {g.placements}
              </span>
              {i > 0 && (
                <Select
                  aria-label="Скопировать доноров"
                  value=""
                  onChange={(e) => {
                    if (e.target.value !== '') change({ op: 'copy', index: i, source: +e.target.value })
                  }}
                >
                  <option value="">Скопировать из списка</option>
                  {cart.groups.slice(0, i).map((_, j) => (
                    <option key={j} value={j}>
                      {j + 1}
                    </option>
                  ))}
                </Select>
              )}
            </div>
          )}
          {open === i && (
            <Modal label="Выбрать сайты" onClose={() => setOpen(null)}>
              <h2>Выбрать сайты</h2>
              <SitePicker index={i} />
              <div className="row">
                <span>
                  Доноров {g.selected} · Ссылок {g.placements} · ${g.placements * config.price_per_link}
                </span>
                <button className="btn primary" disabled={busy} onClick={() => setOpen(null)}>
                  Подтвердить выбор
                </button>
              </div>
            </Modal>
          )}
        </section>
      ))}
      <button className="btn ghost wide" disabled={busy} onClick={() => change({ op: 'append' })}>
        + Добавить акцептор
      </button>
    </>
  )
}
export default function Plan({ auto = false }) {
  return (
    <>
      <div className="page-head">
        <h1>{auto ? 'Автоматический подбор' : 'Сквозные ссылки'}</h1>
      </div>
      <Mode mode={auto ? 'auto' : 'groups'} label="Создать список размещений">
        <Groups pick={!auto} />
        <ReviewButton />
      </Mode>
    </>
  )
}
