import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useApp } from '../App'

export default function Login() {
  const { signIn, config } = useApp()
  const [mode, setMode] = useState('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const tgRef = useRef(null)

  useEffect(() => {
    if (!config.telegram_bot || !tgRef.current) return
    window.onTelegramAuth = data => api('/auth/telegram', { method: 'POST', body: data }).then(signIn).catch(e => setError(e.message))
    const s = document.createElement('script')
    s.src = 'https://telegram.org/js/telegram-widget.js?22'
    s.async = true
    Object.entries({ 'data-telegram-login': config.telegram_bot, 'data-size': 'large', 'data-radius': '10', 'data-onauth': 'onTelegramAuth(user)', 'data-request-access': 'write' })
      .forEach(([k, v]) => s.setAttribute(k, v))
    tgRef.current.replaceChildren(s)
  }, [config.telegram_bot]) // eslint-disable-line react-hooks/exhaustive-deps

  const submit = async e => {
    e.preventDefault()
    setError(''); setBusy(true)
    try { signIn(await api(`/auth/${mode}`, { method: 'POST', body: { email, password } })) }
    catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }

  return (
    <div className="auth-page">
      <div className="auth-side">
        <div className="logo big"><span className="logo-mark">↗</span> Sitewide</div>
        <h1>Сквозные ссылки без лишних шагов</h1>
        <ul className="checks">
          <li>Каталог проверенных сайтов-доноров с фильтрами</li>
          <li>Анкоры и акцепторы — прямо в корзине</li>
          <li>Оплата USDT TRC20, подтверждение автоматически</li>
          <li>Отчёт о размещении в личном кабинете</li>
        </ul>
        <p className="muted small">Для работы нужен только email или Telegram — никаких лишних данных.</p>
      </div>
      <div className="auth-card card">
        <div className="tabs">
          <button className={mode === 'login' ? 'active' : ''} onClick={() => setMode('login')}>Вход</button>
          <button className={mode === 'register' ? 'active' : ''} onClick={() => setMode('register')}>Регистрация</button>
        </div>
        <form onSubmit={submit} className="stack">
          <label>Email<input type="email" required value={email} onChange={e => setEmail(e.target.value)} autoComplete="email" /></label>
          <label>Пароль<input type="password" required minLength={8} value={password} onChange={e => setPassword(e.target.value)}
            autoComplete={mode === 'login' ? 'current-password' : 'new-password'} placeholder={mode === 'register' ? 'Минимум 8 символов' : ''} /></label>
          {error && <div className="alert error">{error}</div>}
          <button className="btn primary" disabled={busy}>{mode === 'login' ? 'Войти' : 'Зарегистрироваться'}</button>
        </form>
        {config.telegram_bot && (
          <>
            <div className="divider"><span>или</span></div>
            <div ref={tgRef} className="tg-widget" />
          </>
        )}
      </div>
    </div>
  )
}
