import { useEffect, useState } from 'react'

// Замена системных alert/confirm: `if (await ask('Удалить?')) …`, `notify('Ошибка')`.
let show = () => {}
export const ask = (text, { ok = 'Да', danger = false } = {}) => new Promise(resolve => show({ text, ok, danger, cancel: true, resolve }))
export const notify = text => new Promise(resolve => show({ text, ok: 'OK', resolve }))

export default function Dialogs() {
  const [d, setD] = useState(null)
  // новый диалог поверх открытого закрывает старый как «Отмена», чтобы его await не повис навсегда
  useEffect(() => { show = next => setD(prev => { prev?.resolve(false); return next }) }, [])
  if (!d) return null
  const close = v => { setD(null); d.resolve(v) }
  return (
    <div className="modal-bg" onMouseDown={e => e.target === e.currentTarget && close(false)} onKeyDown={e => e.key === 'Escape' && close(false)}>
      <div className="modal dialog" role="alertdialog" aria-modal="true" aria-label={d.text}>
        <div className="modal-body"><p>{d.text}</p></div>
        <div className="modal-foot">
          {d.cancel && <button className="btn ghost" onClick={() => close(false)}>Отмена</button>}
          <button className={`btn ${d.danger ? 'danger' : 'primary'}`} autoFocus onClick={() => close(true)}>{d.ok}</button>
        </div>
      </div>
    </div>
  )
}
