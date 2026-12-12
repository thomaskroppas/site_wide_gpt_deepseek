import { useState } from 'react'
import { api } from '../api'
import { useApp } from '../App'

export default function ImportGroups() {
  const { cart, change } = useApp()
  const [text, setText] = useState(''),
    [file, setFile] = useState(null),
    [preview, setPreview] = useState(null),
    [error, setError] = useState('')
  async function prepare() {
    setError('')
    setPreview(null)
    try {
      let xlsx
      if (file) {
        if (file.size > 2000000) throw new Error('Файл больше 2 МБ')
        const bytes = new Uint8Array(await file.arrayBuffer())
        let b = ''
        for (const v of bytes) b += String.fromCharCode(v)
        xlsx = btoa(b)
      }
      setPreview(await api('/cart/import-preview', { method: 'POST', body: { text, xlsx, mode: cart.mode } }))
    } catch (e) {
      setError(e.message)
    }
  }
  return (
    <details className="card">
      <summary>Импорт XLSX или TSV</summary>
      <div className="stack">
        <label>
          Анкор, URL и количество для автоподбора
          <textarea
            value={text}
            onChange={(e) => {
              setText(e.target.value)
              setPreview(null)
            }}
          />
        </label>
        <input
          type="file"
          accept=".xlsx"
          onChange={(e) => {
            setFile(e.target.files[0])
            setPreview(null)
          }}
        />
        <button className="btn" onClick={prepare}>
          Предпросмотр
        </button>
        {error && <p className="alert error">{error}</p>}
        {preview && (
          <>
            <pre>
              {preview.errors.join('\n') || preview.rows.map((r) => r.anchor + ' · ' + r.acceptor).join('\n')}
            </pre>
            <button
              className="btn"
              disabled={!!preview.errors.length || !preview.rows.length}
              onClick={async () => {
                if (await change({ op: 'import', rows: preview.rows })) {
                  setPreview(null)
                  setText('')
                }
              }}
            >
              Добавить группы
            </button>
          </>
        )}
      </div>
    </details>
  )
}
