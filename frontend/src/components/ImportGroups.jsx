import { useState } from 'react'
import { download } from '../api'
import { useApp } from '../App'

export async function encodeFile(file) {
  if (file.size > 2000000) throw new Error('Файл больше 2 МБ')
  let bytes = ''
  for (const n of new Uint8Array(await file.arrayBuffer())) bytes += String.fromCharCode(n)
  return btoa(bytes)
}
export default function ImportGroups() {
  const { cart, change, busy } = useApp()
  const [message, setMessage] = useState('')
  async function load(file) {
    if (!file) return
    try {
      if (await change({ op: 'import_file', xlsx: await encodeFile(file) }))
        setMessage('Группы из файла добавлены')
    } catch (e) {
      setMessage(e.message)
    }
  }
  return (
    <section className="card">
      <div className="row">
        <button
          className="btn sm"
          onClick={() =>
            download('/cart/template?mode=' + cart.mode, 'анкоры.xlsx').catch((e) => setMessage(e.message))
          }
        >
          Скачать шаблон
        </button>
        <label className="btn sm file">
          Загрузить XLSX
          <input
            type="file"
            accept=".xlsx"
            disabled={busy}
            onChange={(e) => {
              load(e.target.files[0])
              e.target.value = ''
            }}
          />
        </label>
      </div>
      {message && (
        <p role="status" style={{ whiteSpace: 'pre-line' }}>
          {message}
        </p>
      )}
    </section>
  )
}
