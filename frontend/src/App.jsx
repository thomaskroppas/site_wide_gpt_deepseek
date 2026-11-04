import { createContext, useContext, useEffect, useState } from 'react'
import { Navigate, NavLink, Route, Routes, useNavigate } from 'react-router-dom'
import { api, cartCount, getCart, setStorageUser } from './api'
import Login from './pages/Login'
import Home from './pages/Home'
import Sites from './pages/Sites'
import Plan from './pages/Plan'
import Cart from './pages/Cart'
import Orders from './pages/Orders'
import Order from './pages/Order'
import Admin from './pages/Admin'
import About from './pages/About'
import Dialogs from './components/Dialog'

const Ctx = createContext(null)
export const useApp = () => useContext(Ctx)

export default function App() {
  const [user, setUserState] = useState(null)
  const setUser = u => { setStorageUser(u?.id); setUserState(u) }
  const [config, setConfig] = useState(null)
  const [ready, setReady] = useState(false)
  const [fatal, setFatal] = useState('')
  const [, setTick] = useState(0)
  const refreshCart = () => setTick(t => t + 1)

  useEffect(() => {
    api('/config').then(setConfig).catch(e => setFatal(e.message))
    // другая вкладка: сменилась учётка — перечитываем всё, поменялась корзина — обновляем счётчик
    const onStorage = e => (e.key === 'token' ? window.location.reload() : setTick(t => t + 1))
    window.addEventListener('storage', onStorage)
    if (!localStorage.getItem('token')) setReady(true)
    else api('/me').then(setUser).catch(() => {}).finally(() => setReady(true))
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  const signIn = ({ token, user }) => { localStorage.setItem('token', token); setUser(user) }
  const signOut = () => { localStorage.removeItem('token'); setUser(null) }

  if (fatal) return <div className="center alert error">Не удалось загрузить приложение: {fatal}. Обновите страницу.</div>
  if (!ready || !config) return <div className="center muted">Загрузка…</div>
  return (
    <Ctx.Provider value={{ user, config, signIn, signOut, refreshCart }}>
      {user ? (
        <Shell>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/sites" element={<Sites />} />
            <Route path="/plan" element={<Plan />} />
            <Route path="/cart" element={<Cart />} />
            <Route path="/orders" element={<Orders />} />
            <Route path="/orders/:id" element={<Order />} />
            <Route path="/about" element={<About />} />
            {user.is_admin && <Route path="/admin/*" element={<Admin />} />}
            <Route path="*" element={<Navigate to="/" />} />
          </Routes>
        </Shell>
      ) : (
        <Routes><Route path="*" element={<Login />} /></Routes>
      )}
      <Dialogs />
    </Ctx.Provider>
  )
}

function Shell({ children }) {
  const { user, signOut } = useApp()
  const nav = useNavigate()
  const count = cartCount(getCart())
  return (
    <div className="shell">
      <aside className="sidebar">
        <NavLink to="/" className="logo"><span className="logo-mark">↗</span> Sitewide</NavLink>
        <nav>
          <NavLink to="/" end>Главная</NavLink>
          <NavLink to="/sites">Каталог сайтов</NavLink>
          <NavLink to="/plan">Сквозные ссылки</NavLink>
          {!user.is_admin && <NavLink to="/orders">Мои заказы</NavLink>}
          <NavLink to="/cart" aria-label={count ? `Корзина, ${count}` : 'Корзина'}>Корзина{count > 0 && <b className="count">{count}</b>}</NavLink>
          {user.is_admin && <NavLink to="/admin">Админка</NavLink>}
        </nav>
        <div className="sidebar-user">
          <span className="avatar">{(user.email || user.telegram_username || 'T')[0].toUpperCase()}</span>
          <span className="small break">{user.email || (user.telegram_username ? '@' + user.telegram_username : 'Telegram')}</span>
          <button className="btn ghost sm" onClick={() => { signOut(); nav('/') }}>Выйти</button>
        </div>
        <ThemeToggle />
        <NavLink to="/about" className="btn ghost sm">О нас</NavLink>
      </aside>
      <main className="container">
        {children}
      </main>
    </div>
  )
}

function ThemeToggle() {
  const [theme, setTheme] = useState(document.documentElement.dataset.theme)
  const toggle = () => {
    const t = theme === 'dark' ? 'light' : 'dark'
    document.documentElement.dataset.theme = t
    localStorage.setItem('theme', t)
    setTheme(t)
  }
  return <button className="btn ghost sm theme-toggle" onClick={toggle}>{theme === 'dark' ? '☀ Светлая тема' : '☾ Тёмная тема'}</button>
}
