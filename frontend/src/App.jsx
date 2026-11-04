import { createContext, useContext, useEffect, useState } from 'react'
import { Navigate, NavLink, Route, Routes, useNavigate } from 'react-router-dom'
import { api, getCart } from './api'
import Login from './pages/Login'
import Home from './pages/Home'
import Sites from './pages/Sites'
import Plan from './pages/Plan'
import Cart from './pages/Cart'
import Orders from './pages/Orders'
import Order from './pages/Order'
import Admin from './pages/Admin'

const Ctx = createContext(null)
export const useApp = () => useContext(Ctx)

export default function App() {
  const [user, setUser] = useState(null)
  const [config, setConfig] = useState(null)
  const [ready, setReady] = useState(false)
  const [, setTick] = useState(0)
  const refreshCart = () => setTick(t => t + 1)

  useEffect(() => {
    api('/config').then(setConfig)
    if (!localStorage.getItem('token')) return setReady(true)
    api('/me').then(setUser).catch(() => {}).finally(() => setReady(true))
  }, [])

  const signIn = ({ token, user }) => { localStorage.setItem('token', token); setUser(user) }
  const signOut = () => { localStorage.removeItem('token'); setUser(null) }

  if (!ready || !config) return <div className="center muted">Загрузка…</div>
  return (
    <Ctx.Provider value={{ user, config, signIn, signOut, refreshCart }}>
      {user ? (
        <Shell>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/sites" element={<Sites />} />
            <Route path="/articles" element={<Sites articles />} />
            <Route path="/plan" element={<Plan />} />
            <Route path="/cart" element={<Cart />} />
            <Route path="/orders" element={<Orders />} />
            <Route path="/orders/:id" element={<Order />} />
            {user.is_admin && <Route path="/admin/*" element={<Admin />} />}
            <Route path="*" element={<Navigate to="/" />} />
          </Routes>
        </Shell>
      ) : (
        <Routes><Route path="*" element={<Login />} /></Routes>
      )}
    </Ctx.Provider>
  )
}

function Shell({ children }) {
  const { user, signOut } = useApp()
  const nav = useNavigate()
  const cart = getCart()
  const count = cart ? (cart.mode === 'sites' ? cart.siteIds.length : cart.groups.reduce((s, g) => s + g.siteIds.length, 0)) : 0
  return (
    <>
      <header className="topbar">
        <NavLink to="/" className="logo"><span className="logo-mark">↗</span> Sitewide</NavLink>
        <nav>
          <NavLink to="/" end>Главная</NavLink>
          <NavLink to="/sites">Сквозные ссылки</NavLink>
          <NavLink to="/articles">Статьи <span className="tag">скоро</span></NavLink>
          <NavLink to="/plan">Сначала акцепторы</NavLink>
          <NavLink to="/orders">Мои заказы</NavLink>
          {user.is_admin && <NavLink to="/admin">Админка</NavLink>}
        </nav>
        <div className="topbar-right">
          <NavLink to="/cart" className="cart-link">Корзина{count > 0 && <b>{count}</b>}</NavLink>
          <span className="muted small">{user.email || (user.telegram_username ? '@' + user.telegram_username : 'Telegram')}</span>
          <button className="btn ghost sm" onClick={() => { signOut(); nav('/') }}>Выйти</button>
        </div>
      </header>
      <main className="container">{children}</main>
    </>
  )
}
