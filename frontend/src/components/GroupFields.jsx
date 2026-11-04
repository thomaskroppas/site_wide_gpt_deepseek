// локальная дата: toISOString() дал бы UTC, и с 00:00 до 03:00 по Москве «завтра» было бы сегодняшним днём
const tomorrow = () => { const d = new Date(); d.setDate(d.getDate() + 1); return d.toLocaleDateString('sv-SE') }

export default function GroupFields({ group, onChange, children }) {
  const set = (k, v) => onChange({ ...group, [k]: v })
  return (
    <div className="group-fields">
      <label>Акцептор<input type="url" placeholder="https://your-site.com/page" value={group.acceptor} onChange={e => set('acceptor', e.target.value)} /></label>
      <label>Анкор<input placeholder="Текст ссылки" value={group.anchor} onChange={e => set('anchor', e.target.value)} /></label>
      {children}
      <label className="check">
        <input type="checkbox" checked={group.useDates}
          onChange={e => onChange({ ...group, useDates: e.target.checked, date_from: group.date_from || tomorrow(), date_to: group.date_to || '' })} />
        Указать дату
      </label>
      {group.useDates && (
        <div className="dates">
          <label>С<input type="date" value={group.date_from} onChange={e => set('date_from', e.target.value)} /></label>
          <label>По<input type="date" value={group.date_to} min={group.date_from} onChange={e => set('date_to', e.target.value)} /></label>
          <p className="hint">Желательно ставить первым числом завтрашний день, чтобы ссылки проставлялись в срок.</p>
        </div>
      )}
    </div>
  )
}

export function groupError(g, i) {
  if (!/^https?:\/\/[^\s/]+\.[^\s]+/.test(g.acceptor.trim())) return `Список ${i + 1}: укажите акцептор в формате https://site.com/page`
  if (!g.anchor.trim()) return `Список ${i + 1}: укажите анкор`
  if (g.useDates && (!g.date_from || !g.date_to)) return `Список ${i + 1}: укажите обе даты`
  if (g.useDates && g.date_to < g.date_from) return `Список ${i + 1}: дата окончания раньше даты начала`
  return ''
}

export const groupPayload = g => ({
  acceptor: g.acceptor.trim(), anchor: g.anchor.trim(),
  date_from: g.useDates ? g.date_from : null, date_to: g.useDates ? g.date_to : null,
  site_ids: g.siteIds, count: g.count,
})
