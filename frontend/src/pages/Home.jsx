import { Link, useNavigate } from 'react-router-dom'
import { useApp } from '../App'
import { ask } from '../components/Dialog'

export default function Home() {
  const { config, startMode } = useApp()
  const nav = useNavigate()
  const startAuto = async () => {
    if (!(await startMode('auto'))) return
    nav('/cart')
  }
  return (
    <>
      <section className="hero">
        <h1>Как заказать сквозные ссылки</h1>
      </section>
      <div className="grid3">
        <div className="card way">
          <div className="way-body">
            <WayNum n="1" />
            <span className="way-tag">Вариант №1</span>
            <h2>Каталог сайтов</h2>
            <ol>
              <li>Откройте каталог и отметьте нужные сайты (можно «Выбрать все» по фильтру).</li>
              <li>Нажмите «Заказать».</li>
              <li>
                В корзине укажите акцепторы и анкоры — доноры распределятся по ним <b>равномерно</b>.
              </li>
              <li>Проверьте корзину и оплатите.</li>
            </ol>
            <WayPrice price={config.price_per_link} min={config.min_total} />
          </div>
          <Link to="/sites" className="btn primary">
            Перейти к сайтам
          </Link>
        </div>
        <div className="card way">
          <div className="way-body">
            <WayNum n="2" />
            <span className="way-tag">Вариант №2</span>
            <h2>Сквозные ссылки</h2>
            <ol>
              <li>Укажите акцептор, анкор и при желании период размещения.</li>
              <li>Нажмите «Выбрать» и отметьте сайты для этого акцептора.</li>
              <li>Добавьте ещё акцепторы — доноров можно скопировать из предыдущего списка.</li>
              <li>Проверьте корзину и оплатите.</li>
            </ol>
            <WayPrice price={config.price_per_link} min={config.min_total} />
          </div>
          <Link to="/plan" className="btn primary">
            Указать акцепторы
          </Link>
        </div>
        <div className="card way">
          <div className="way-body">
            <WayNum n="3" />
            <span className="way-tag">Вариант №3</span>
            <h2>Автоматический подбор</h2>
            <ol>
              <li>Укажите только акцептор и анкор — сайты-доноры подберём сами.</li>
              <li>Задайте количество ссылок для каждого акцептора.</li>
              <li>Добавьте ещё акцепторы при необходимости.</li>
              <li>Проверьте корзину и оплатите.</li>
            </ol>
            <WayPrice price={config.price_auto} min={config.min_total} />
          </div>
          <button className="btn primary" onClick={startAuto}>
            Авто-подбор
          </button>
        </div>
      </div>
      <div className="card steps">
        <h2>Что происходит после оплаты</h2>
        <div className="timeline">
          <div>
            <b>Ожидает оплаты</b>
            <span>
              Переведите точную сумму на кошелёк из заказа — затем отправьте хэш транзакции на ручную
              проверку.
            </span>
          </div>
          <div>
            <b>Оплачен</b>
            <span>Мы получили платёж и передаём заказ в работу.</span>
          </div>
          <div>
            <b>В работе</b>
            <span>Ссылки размещаются, статус каждой видно в заказе.</span>
          </div>
          <div>
            <b>Выполнен</b>
            <span>В заказе появится отчёт со ссылками на страницы размещения.</span>
          </div>
        </div>
      </div>
    </>
  )
}

const WayPrice = ({ price, min }) => (
  <p className="way-price">
    Цена: <b>${price}</b> за ссылку<span>Минимальный заказ — ${min}</span>
  </p>
)

const WayNum = ({ n }) => (
  <span className="way-num" aria-hidden="true">
    {n}
  </span>
)
