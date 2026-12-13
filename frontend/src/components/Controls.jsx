import { Children, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

function Popup({ label, display, children, disabled, className = '', role = 'dialog', wide = false }) {
  const trigger = useRef(null),
    panel = useRef(null)
  const [open, setOpen] = useState(false)
  const close = () => {
    setOpen(false)
    trigger.current?.focus()
  }
  useLayoutEffect(() => {
    if (!open) return
    const place = () => {
      const r = trigger.current.getBoundingClientRect(),
        el = panel.current
      if (r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) {
        setOpen(false)
        return
      }
      const w = Math.min(innerWidth - 16, Math.max(r.width, wide ? 296 : 208))
      const above = innerHeight - r.bottom < 220 && r.top > innerHeight - r.bottom
      Object.assign(el.style, {
        width: w + 'px',
        left: Math.max(8, Math.min(r.left, innerWidth - w - 8)) + 'px',
        maxHeight: Math.max(72, (above ? r.top : innerHeight - r.bottom) - 16) + 'px',
        top: above ? 'auto' : r.bottom + 4 + 'px',
        bottom: above ? innerHeight - r.top + 4 + 'px' : 'auto',
      })
    }
    place()
    const outside = (e) => {
      if (!panel.current.contains(e.target) && !trigger.current.contains(e.target)) setOpen(false)
    }
    const focus =
      panel.current.querySelector('[aria-selected="true"]:enabled, [aria-current="date"]:enabled') ||
      panel.current.querySelector('button:enabled')
    focus?.focus({ preventScroll: true })
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    document.addEventListener('pointerdown', outside, true)
    document.addEventListener('focusin', outside)
    return () => {
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
      document.removeEventListener('pointerdown', outside, true)
      document.removeEventListener('focusin', outside)
    }
  }, [open, wide])
  return (
    <>
      <button
        type="button"
        ref={trigger}
        className={'control ' + className}
        aria-label={label}
        aria-haspopup={role}
        aria-expanded={open}
        disabled={disabled}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') {
            e.preventDefault()
            setOpen(true)
          }
        }}
        onClick={() => setOpen(!open)}
      >
        {display}
        <span aria-hidden="true">⌄</span>
      </button>
      {open &&
        createPortal(
          <div
            ref={panel}
            role={role}
            aria-label={label}
            className="control-panel"
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.stopPropagation()
                close()
                return
              }
              const step = {
                ArrowDown: wide ? 7 : 1,
                ArrowUp: wide ? -7 : -1,
                ArrowRight: 1,
                ArrowLeft: -1,
              }[e.key]
              if (step) {
                e.preventDefault()
                const buttons = [...panel.current.querySelectorAll('button:enabled')]
                buttons[
                  (buttons.indexOf(document.activeElement) + step + buttons.length) % buttons.length
                ]?.focus()
              }
            }}
          >
            {children(close)}
          </div>,
          trigger.current.closest('dialog') || document.body,
        )}
    </>
  )
}

export function Select({ children, value, onChange, disabled, ...props }) {
  const options = Children.toArray(children).filter((o) => o.type === 'option')
  const current = options.find((o) => String(o.props.value) === String(value))
  return (
    <Popup
      label={props['aria-label']}
      className={props.className}
      display={current?.props.children ?? 'Выберите'}
      disabled={disabled}
      role="listbox"
    >
      {(close) =>
        options.map((o) => (
          <button
            type="button"
            key={o.key}
            role="option"
            disabled={o.props.disabled}
            aria-selected={o === current}
            onClick={() => {
              close()
              onChange({ target: { value: String(o.props.value) } })
            }}
          >
            {o.props.children}
          </button>
        ))
      }
    </Popup>
  )
}

function iso(d) {
  return [
    d.getFullYear(),
    String(d.getMonth() + 1).padStart(2, '0'),
    String(d.getDate()).padStart(2, '0'),
  ].join('-')
}
export function Calendar({ value = '', onChange, min, max, ...props }) {
  const selected = new Date((value || min || iso(new Date())) + 'T12:00:00')
  const [month, setMonth] = useState(selected)
  useEffect(() => {
    setMonth(new Date((value || min || iso(new Date())) + 'T12:00:00'))
  }, [value, min])
  const year = month.getFullYear(),
    m = month.getMonth(),
    first = new Date(year, m, 1)
  return (
    <Popup
      wide
      label={props['aria-label']}
      display={value ? selected.toLocaleDateString('ru-RU') : 'Выберите дату'}
    >
      {(close) => (
        <>
          <div className="calendar-head">
            <button
              type="button"
              aria-label="Предыдущий месяц"
              onClick={() => setMonth(new Date(year, m - 1, 1))}
            >
              ‹
            </button>
            {month.toLocaleDateString('ru-RU', { year: 'numeric', month: 'long' })}
            <button
              type="button"
              aria-label="Следующий месяц"
              onClick={() => setMonth(new Date(year, m + 1, 1))}
            >
              ›
            </button>
          </div>
          <div className="calendar-grid">
            {'Пн Вт Ср Чт Пт Сб Вс'.split(' ').map((d) => (
              <small key={d}>{d}</small>
            ))}
            {Array.from({ length: (first.getDay() + 6) % 7 }, (_, i) => (
              <i key={'s' + i} />
            ))}
            {Array.from({ length: new Date(year, m + 1, 0).getDate() }, (_, i) => {
              const d = iso(new Date(year, m, i + 1))
              return (
                <button
                  type="button"
                  aria-current={d === value ? 'date' : undefined}
                  aria-label={d}
                  key={d}
                  disabled={!!((min && d < min) || (max && d > max))}
                  onClick={() => {
                    close()
                    onChange({ target: { value: d } })
                  }}
                >
                  {i + 1}
                </button>
              )
            })}
          </div>
          {value && (
            <button
              type="button"
              onClick={() => {
                close()
                onChange({ target: { value: '' } })
              }}
            >
              Очистить дату
            </button>
          )}
        </>
      )}
    </Popup>
  )
}

export function Modal({ children, onClose, label }) {
  const ref = useRef(null)
  useEffect(() => {
    const el = ref.current
    el.showModal()
    return () => el.close()
  }, [])
  return (
    <dialog
      className="site-modal"
      ref={ref}
      aria-label={label}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose()
      }}
    >
      <div className="stack">{children}</div>
    </dialog>
  )
}

export function Hint({ text }) {
  return (
    <span className="hint" tabIndex={0} aria-label={text}>
      ⓘ<span role="tooltip">{text}</span>
    </span>
  )
}
