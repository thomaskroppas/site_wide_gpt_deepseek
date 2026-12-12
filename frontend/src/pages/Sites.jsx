import { Link } from 'react-router-dom'
import { useApp } from '../App'
import SitePicker from '../components/SitePicker'

export function Mode({ mode, children, label }) {
  const { cart, startMode, busy } = useApp()
  if (cart.mode !== mode)
    return (
      <div className="card">
        <button className="btn primary" disabled={busy} onClick={() => startMode(mode)}>
          {label}
        </button>
      </div>
    )
  return children
}
export default function Sites() {
  const { cart } = useApp()
  return (
    <>
      <div className="page-head">
        <h1>Каталог сайтов</h1>
      </div>
      <Mode mode="sites" label="Выбрать сайты для заказа">
        <SitePicker />
        <div className="sticky-bar">
          <span>Выбрано {cart.count}</span>
          <Link className="btn primary" to="/cart">
            В корзину
          </Link>
        </div>
      </Mode>
    </>
  )
}
