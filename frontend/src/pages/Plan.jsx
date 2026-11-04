import { ask } from '../components/Dialog'
import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { TTL, cartCount, drop, emptyGroup, getCart, load, save, setCart, validGroups } from '../api'
import { useApp } from '../App'
import GroupFields, { groupError } from '../components/GroupFields'
import SitePicker, { useSites } from '../components/SitePicker'


export default function Plan() {
  const { config, refreshCart } = useApp()
  const nav = useNavigate()
  // «Изменить списки» из корзины открывает её содержимое; обычный заход — свой черновик, который потом добавится к корзине
  const editing = useLocation().state?.edit && getCart()?.mode === 'groups'
  const sites = useSites()
  const [groups, setGroups] = useState(() => (editing ? getCart().groups : load('planDraft', validGroups)) || [emptyGroup()])
  const [picking, setPicking] = useState(null)
  const [error, setError] = useState('')
  const byId = Object.fromEntries((sites || []).map(s => [s.id, s]))
  const total = groups.reduce((s, g) => s + g.siteIds.length, 0)

  useEffect(() => { if (!editing) save('planDraft', groups, TTL.draft) }, [groups, editing])

  const update = (i, g) => setGroups(groups.map((x, j) => (j === i ? g : x)))
  const remove = i => setGroups(groups.filter((_, j) => j !== i))

  const toCart = async () => {
    const err = groups.map(groupError).find(Boolean) || (groups.some(g => !g.siteIds.length) ? 'В каждом списке выберите хотя бы один сайт' : '')
      || (total < config.min_links ? `Минимальный заказ — ${config.min_links} ссылок` : '')
    if (err) return setError(err)
    const cart = getCart()
    if (cart && cart.mode !== 'groups' && cartCount(cart) && !(await ask('В корзине уже есть другой заказ. Заменить его?'))) return
    setCart({ mode: 'groups', groups: editing || cart?.mode !== 'groups' ? groups : [...cart.groups, ...groups] })
    if (!editing) drop('planDraft')
    refreshCart()
    nav('/cart')
  }

  return (
    <>
      <div className="page-head">
        <h1>Сквозные ссылки</h1>
        <p className="muted">Укажите акцептор и анкор, затем подберите под них сайты.</p>
      </div>
      {groups.map((g, i) => (
        <div className="card group" key={i}>
          <div className="group-head">
            <h3>Список {i + 1}</h3>
            {groups.length > 1 && <button className="btn ghost sm" onClick={() => remove(i)}>Удалить</button>}
          </div>
          <GroupFields group={g} onChange={v => update(i, v)} />
          <div className="donors">
            <div className="donors-head">
              <span>Доноры: <b>{g.siteIds.length}</b>{g.siteIds.length > 0 && <span className="muted"> · ${g.siteIds.length * config.price_per_link}</span>}</span>
              <span className="row">
                {i > 0 && <CopyDonors index={i} groups={groups} onCopy={ids => update(i, { ...g, siteIds: [...ids] })} />}
                <button className="btn sm" onClick={() => setPicking(i)}>Выбрать</button>
              </span>
            </div>
            {g.siteIds.length > 0 && (
              <div className="chips">
                {g.siteIds.map(id => (
                  <span className="chip" key={id}>{byId[id]?.domain || `#${id}`}
                    <button aria-label="Убрать" onClick={() => update(i, { ...g, siteIds: g.siteIds.filter(x => x !== id) })}>×</button>
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      ))}
      <button className="btn ghost wide" onClick={() => setGroups([...groups, emptyGroup()])}>+ Добавить ещё данные</button>
      {error && <div className="alert error">{error}</div>}
      <div className="sticky-bar">
        <span>Списков: <b>{groups.length}</b> · Ссылок: <b>{total}</b> · ${total * config.price_per_link}</span>
        <button className="btn primary" onClick={toCart}>В корзину</button>
      </div>
      {picking !== null && sites && (
        <PickerModal sites={sites} initial={groups[picking].siteIds} title={`Список ${picking + 1}: выбор сайтов`}
          onClose={() => setPicking(null)} onSave={ids => { update(picking, { ...groups[picking], siteIds: ids }); setPicking(null) }} />
      )}
    </>
  )
}

function CopyDonors({ index, groups, onCopy }) {
  const [from, setFrom] = useState(0)
  if (index === 1) return <button className="btn ghost sm" onClick={() => onCopy(groups[0].siteIds)}>Скопировать доноров</button>
  return (
    <span className="copy-from">
      <button className="btn ghost sm" onClick={() => onCopy(groups[from].siteIds)}>Скопировать доноров из списка</button>
      <select value={from} onChange={e => setFrom(+e.target.value)} aria-label="Номер списка">
        {groups.slice(0, index).map((_, j) => <option key={j} value={j}>{j + 1}</option>)}
      </select>
    </span>
  )
}

function PickerModal({ sites, initial, title, onClose, onSave }) {
  const [sel, setSel] = useState(initial)
  useEffect(() => {
    const esc = e => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [onClose])
  return (
    <div className="modal-bg" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head"><h2>{title}</h2><button className="btn ghost sm" onClick={onClose} aria-label="Закрыть">✕</button></div>
        <div className="modal-body"><SitePicker sites={sites} selected={sel} onChange={setSel} /></div>
        <div className="modal-foot">
          <span className="muted">Выбрано: <b>{sel.length}</b></span>
          <span className="row"><button className="btn ghost" onClick={onClose}>Отмена</button><button className="btn primary" onClick={() => onSave(sel)}>Готово</button></span>
        </div>
      </div>
    </div>
  )
}
