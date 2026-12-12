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
          value={g.count}
          onSave={(count) => edit({ count })}
        />
      )}
      <label className="check">
        <input type="checkbox" checked={g.exclude} onChange={(e) => edit({ exclude: e.target.checked })} />
        Исключить ранее купленные доноры
      </label>
      <label className="check">
        <input type="checkbox" checked={g.useDates} onChange={(e) => edit({ useDates: e.target.checked })} />
        Указать дату
      </label>
      {g.useDates && (
        <div className="dates">
          <EditField label="С" value={g.date_from} type="date" onSave={(date_from) => edit({ date_from })} />
          <EditField
            label="По"
            value={g.date_to}
            type="date"
            min={g.date_from}
            onSave={(date_to) => edit({ date_to })}
          />
          {g.date_to > g.date_from && (
            <label
              className="check"
              title="При включении количество размещений в разные дни может отличаться: например, завтра — 10, послезавтра — 42 и далее до конца выбранного периода. Общее количество ссылок не меняется"
            >
              <input
                type="checkbox"
                checked={g.randomDates}
                onChange={(e) => edit({ randomDates: e.target.checked })}
              />
              Распределить рандомно по датам
            </label>
          )}
        </div>
      )}
    </div>
  )
}
