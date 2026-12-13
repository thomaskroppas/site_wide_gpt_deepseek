import { useEffect, useState } from 'react'
import { api } from '../api'
import { useApp } from '../App'

export default function Login() {
  const { config, signIn } = useApp()
  const [link, setLink] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  useEffect(() => {
    if (!link) return
    let live = true,
      timer
    async function poll() {
      try {
        const result = await api('/auth/challenge/poll', { method: 'POST' })
        if (!live) return
        if (result.user) return signIn(result)
        timer = setTimeout(poll, 2000)
      } catch (e) {
        if (live) {
          setError(e.message)
          setLink('')
        }
      }
    }
    timer = setTimeout(poll, 1500)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [link])
  async function action(fn) {
    setBusy(true)
    setError('')
    try {
      await fn()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className="auth-page">
      <section className="auth-side">
        <div className="logo big">
          <span className="logo-mark">↗</span> Sitewide
        </div>
        <h1>Сквозные ссылки</h1>
        <p>Каталог сайтов, оформление заказов и прогресс размещений.</p>
      </section>
      <section className="auth-card card stack">
        <h2>Вход в личный кабинет</h2>
        {config.demo && (
          <div className="stack">
            <h3>Локальный деморежим</h3>
            {[
              ['client', 'Войти как клиент'],
              ['admin', 'Войти как администратор'],
            ].map(([role, label]) => (
              <button
                key={role}
                className="btn primary"
                disabled={busy}
                onClick={() =>
                  action(async () => signIn(await api('/demo/login/' + role, { method: 'POST' })))
                }
              >
                {label}
              </button>
            ))}
          </div>
        )}
        {!config.demo &&
          (link ? (
            <>
              <p>Откройте бота и подтвердите вход. Эта вкладка обновится автоматически.</p>
              <a className="btn primary" href={link} target="_blank" rel="noreferrer">
                Открыть Telegram
              </a>
              <button
                className="btn ghost"
                onClick={() =>
                  action(async () => {
                    await api('/auth/challenge/cancel', { method: 'POST' })
                    setLink('')
                  })
                }
              >
                Отменить вход
              </button>
            </>
          ) : (
            <>
              <button
                className="btn primary"
                disabled={!config.telegram_ready || busy}
                onClick={() =>
                  action(async () => setLink((await api('/auth/challenge', { method: 'POST' })).link))
                }
              >
                Войти через Telegram
              </button>
              {!config.telegram_ready && <p className="muted">Telegram-бот пока не настроен.</p>}
            </>
          ))}
        {!config.demo && config.dev_admin && (
          <details>
            <summary>Локальный вход администратора</summary>
            <form
              className="stack"
              onSubmit={(e) => {
                e.preventDefault()
                action(async () =>
                  signIn(await api('/auth/login', { method: 'POST', body: { email, password } })),
                )
              }}
            >
              <label>
                Email администратора
                <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
              </label>
              <label>
                Пароль
                <input
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </label>
              <button className="btn" disabled={busy}>
                Войти
              </button>
            </form>
          </details>
        )}
        {error && (
          <p className="alert error" role="alert">
            {error}
          </p>
        )}
      </section>
    </main>
  )
}
