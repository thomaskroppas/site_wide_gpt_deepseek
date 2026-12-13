import { Calendar } from './Controls'
import { useState } from 'react'

export function EditField({ label, value, onSave, type = 'text', ...props }) {
  const [draft, setDraft] = useState(null)
  const [commit, setCommit] = useState(null)
  const save = () => {
    if (draft !== null && String(value ?? '') !== draft)
      (commit || onSave)(type === 'number' ? Number(draft) : draft)
    setDraft(null)
    setCommit(null)
  }
  if (type === 'date')
    return (
      <label>
        {label}
        <Calendar
          aria-label={label}
          value={value}
          min={props.min}
          onChange={(e) => onSave(e.target.value)}
        />
      </label>
    )
  return (
    <label>
      {label}
      <input
        type={type}
        {...props}
        value={draft ?? value ?? ''}
        onFocus={() => setCommit(() => onSave)}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.target.blur()
        }}
        onBlur={save}
      />
    </label>
  )
}

export default function GroupFields({ group: g, edit, auto }) {
  return (
    <div className="group-fields">
      <EditField
        label="Акцептор"
        value={g.acceptor}
        placeholder="https://example.com/page"
        onSave={(acceptor) => edit({ acceptor })}
      />
      <EditField label="Анкор" value={g.anchor} onSave={(anchor) => edit({ anchor })} />
      {auto && (
        <EditField
          label="Количество ссылок"
          type="number"
          min="1"
          max="100000"
          value={g.count || ''}
          onSave={(count) => edit({ count })}
        />
      )}
      {auto && (
        <label className="check">
          <input
            type="checkbox"
            checked={g.exclude}
            onChange={(e) => edit({ exclude: e.target.checked })}
          />
          Исключить ранее купленные доноры
        </label>
      )}
      <label className="check">
        <input
          type="checkbox"
          checked={g.useDates}
          onChange={(e) => edit({ useDates: e.target.checked })}
        />
        Указать дату
      </label>
      {g.useDates && (
        <div className="dates">
          <EditField
            label="С"
            value={g.date_from}
            type="date"
            onSave={(date_from) => edit({ date_from })}
          />
          <EditField
            label="По"
            value={g.date_to}
            type="date"
            min={g.date_from}
            onSave={(date_to) => edit({ date_to })}
          />
        </div>
      )}
    </div>
  )
}
