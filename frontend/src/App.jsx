import { lazy, Suspense, createContext, useContext, useEffect, useRef, useState } from 'react'
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { api } from './api'
import Login from './pages/Login'
import Home from './pages/Home'
import Sites from './pages/Sites'
import Plan from './pages/Plan'
import Cart from './pages/Cart'
import Orders from './pages/Orders'
import Order from './pages/Order'
const Admin = lazy(() => import('./pages/Admin'))
import { Overview, LinksTable, Projects, Payments } from './pages/Cabinet'
import About from './pages/About'
import Dialogs, { ask, notify } from './components/Dialog'

const Ctx = createContext(null)
export const useApp = () => useContext(Ctx)

export default function App() {
  const [user, setUserState] = useState(null)
  const setUser = (u) => {
    document.documentElement.dataset.theme = u?.theme || 'light'
    setUserState(u)
  }
  const [config, setConfig] = useState(null)
  const [ready, setReady] = useState(false)
  const [syncError, setSyncError] = useState('')
  const [fatal, setFatal] = useState('')
  const [cart, setCart] = useState(null)
  const [busy, setBusy] = useState(false)
  const queue = useRef(Promise.resolve())
  const pending = useRef(0)
  const localEdits = useRef(new Map())
  const updateCart = (value) => setCart((old) => (!old || value.version >= old.version ? value : old))
  const reloadCart = () => api('/cart').then(updateCart)
  const change = (patch) => {
    const baseVersion = cart.version
    pending.current++
    setBusy(true)
    const save = async () => {
      let version = baseVersion
      // Only a field edit acknowledged in this tab can advance another local edit.
      while (localEdits.current.has(version)) version = localEdits.current.get(version)
      try {
        const updated = await api('/cart', { method: 'PATCH', body: { ...patch, version } })
        if (updated.version > version) localEdits.current.set(version, updated.version)
        if (localEdits.current.size > 100) localEdits.current.delete(localEdits.current.keys().next().value)
        updateCart(updated)
        return true
      } catch (e) {
        if (e.detail?.cart) updateCart(e.detail.cart)
        notify(e.detail?.message || e.message)
        return false
      } finally {
        if (--pending.current === 0) setBusy(false)
      }
    }
    queue.current = queue.current.then(save, save)
    return queue.current
  }
  const startMode = async (mode) => {
    if (cart.mode === mode) return true
    const occupied =
      cart.mode === 'auto'
        ? cart.groups.some(
            (g) => g.count > 0 && (g.count_requested || g.acceptor || g.anchor || g.count !== 1),
          )
        : cart.count > 0
    if (occupied && !(await ask('Заменить текущую корзину?'))) return false
    return change({ op: 'mode', mode })
  }
  useEffect(() => {
    if (!user) return
    let live = true,
      fallback,
      stream
    const refresh = () =>
      api('/cart')
        .then((x) => {
          if (live) {
            updateCart(x)
            setSyncError('')
          }
        })
        .catch((e) => live && setSyncError(e.message))
    const poll = () => {
      if (!fallback) fallback = setInterval(refresh, 5000)
    }
    refresh()
    if (window.EventSource) {
      stream = new EventSource('/api/cart/events')
      stream.onmessage = refresh
      stream.onopen = () => {
        clearInterval(fallback)
        fallback = null
        refresh()
      }
      stream.onerror = poll
    } else poll()
    window.addEventListener('focus', refresh)
    return () => {
      live = false
      stream?.close()
      clearInterval(fallback)
      window.removeEventListener('focus', refresh)
    }
  }, [user?.id])

  useEffect(() => {
    api('/config')
      .then(setConfig)
      .catch((e) => setFatal(e.message))
    api('/me')
      .then(setUser)
      .catch((e) => {
        if (e.status !== 401) setFatal(e.message)
      })
      .finally(() => setReady(true))
    const channel = new BroadcastChannel('sitewide-auth')
    channel.onmessage = () => window.location.reload()
    return () => channel.close()
  }, [])

  const announce = () => {
    const ch = new BroadcastChannel('sitewide-auth')
    ch.postMessage('changed')
    ch.close()
  }
  const signIn = ({ user }) => {
    setUser(user)
    announce()
  }
  const signOut = async () => {
    try {
      await api('/auth/logout', { method: 'POST' })
    } catch (e) {
      notify(e.message)
      return
    }
    announce()
    window.location.replace('/')
  }

  if (fatal)
    return (
      <div className="center alert error">Не удалось загрузить приложение: {fatal}. Обновите страницу.</div>
    )
  if (!ready || !config || (user && !cart))
    return <div className="center muted">{syncError || 'Загрузка…'}</div>
  return (
    <Ctx.Provider value={{ user, config, signIn, signOut, cart, change, startMode, busy, reloadCart }}>
      {user ? (
        <Shell>
          {syncError && (
            <p className="alert" role="status">
              Обновление корзины задерживается. Повторяем запрос.
            </p>
          )}
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/overview" element={<Overview />} />
            <Route path="/links" element={<LinksTable />} />
            <Route path="/projects" element={<Projects />} />
            <Route path="/payments" element={<Payments />} />
            <Route path="/sites" element={<Sites />} />
            <Route path="/auto" element={<Plan auto />} />
            <Route path="/plan" element={<Plan />} />
            <Route path="/cart" element={<Cart />} />
            <Route path="/orders" element={<Orders />} />
            <Route path="/orders/:id" element={<Order />} />
            <Route path="/about" element={<About />} />
            {user.is_admin && (
              <Route
                path="/admin/*"
                element={
                  <Suspense fallback={<p>Загрузка…</p>}>
                    <Admin />
                  </Suspense>
                }
              />
            )}
            <Route path="*" element={<Navigate to="/" />} />
          </Routes>
        </Shell>
      ) : (
        <Routes>
          <Route path="*" element={<Login />} />
        </Routes>
      )}
      <Dialogs />
    </Ctx.Provider>
  )
}

function Shell({ children }) {
  const { user, signOut, cart, config } = useApp()
  const nav = useNavigate()
  const [menu, setMenu] = useState(false)
  const location = useLocation()
  useEffect(() => setMenu(false), [location.pathname])
  const count = cart.count
  useEffect(() => {
    if (!count) return
    let last = 0
    const active = () => {
      if (Date.now() - last > 60000) {
        last = Date.now()
        api('/cart/activity', { method: 'POST' }).catch(() => {})
      }
    }
    window.addEventListener('keydown', active)
    window.addEventListener('pointerdown', active)
    return () => {
      window.removeEventListener('keydown', active)
      window.removeEventListener('pointerdown', active)
    }
  }, [!!count])
  return (
    <div className="shell">
      <aside className={'sidebar' + (menu ? ' expanded' : '')}>
        <div className="sidebar-head">
          <NavLink to="/" className="logo">
            <span className="logo-mark">↗</span> {config.demo ? 'Sitewide · Демо' : 'Sitewide'}
          </NavLink>
          <button
            className="btn sm menu-toggle"
            aria-expanded={menu}
            aria-controls="site-nav"
            onClick={() => setMenu(!menu)}
          >
            Меню
          </button>
        </div>
        <nav id="site-nav">
          <NavLink to="/" end>
            Главная
          </NavLink>
          <NavLink to="/sites">Каталог сайтов</NavLink>
          <NavLink to="/plan">Сквозные ссылки</NavLink>
          {!user.is_admin && <NavLink to="/orders">Мои заказы</NavLink>}
          {!user.is_admin && (
            <>
              <NavLink to="/overview">Обзор</NavLink>
              <NavLink to="/links">Мои ссылки</NavLink>
              <NavLink to="/projects">Мои проекты</NavLink>
              <NavLink to="/payments">Платежи</NavLink>
            </>
          )}
          {config.support_url && (
            <a href={config.support_url} target="_blank" rel="noreferrer">
              Поддержка
            </a>
          )}
          <NavLink to="/cart" aria-label={count ? `Корзина, ${count}` : 'Корзина'}>
            Корзина{count > 0 && <b className="count">{count}</b>}
          </NavLink>
          {user.is_admin && <NavLink to="/admin">Админка</NavLink>}
        </nav>
        <div className="sidebar-user">
          {user.avatar ? (
            <img className="avatar" alt="" src="/api/me/avatar" />
          ) : (
            <span className="avatar">
              {(user.display_name || user.email || user.telegram_username || 'T')[0].toUpperCase()}
            </span>
          )}
          <span className="small break">
            {user.display_name ||
              user.email ||
              (user.telegram_username ? '@' + user.telegram_username : 'Telegram')}
          </span>
          <button
            className="btn ghost sm"
            onClick={() => {
              signOut()
              nav('/')
            }}
          >
            Выйти
          </button>
        </div>
        <ThemeToggle />
        <NavLink to="/about" className="btn ghost sm">
          О нас
        </NavLink>
      </aside>
      <main className="container">{children}</main>
    </div>
  )
}

function ThemeToggle() {
  const [theme, setTheme] = useState(document.documentElement.dataset.theme)
  const toggle = async () => {
    const t = theme === 'dark' ? 'light' : 'dark'
    try {
      await api('/me/theme', { method: 'PATCH', body: { theme: t } })
    } catch (e) {
      notify(e.message)
      return
    }
    document.documentElement.dataset.theme = t
    setTheme(t)
  }
  return (
    <button className="btn ghost sm theme-toggle" onClick={toggle}>
      {theme === 'dark' ? '☀ Светлая тема' : '☾ Тёмная тема'}
    </button>
  )
}
