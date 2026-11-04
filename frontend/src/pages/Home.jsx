import { Link } from 'react-router-dom'
import { useApp } from '../App'

export default function Home() {
  const { config } = useApp()
  return (
    <>
      <section className="hero">
        <h1>Как заказать сквозные ссылки</h1>
        <p className="muted">Сквозная ссылка — ${config.price_per_link} за сайт. Выберите удобный способ: от сайтов к анкорам или от анкоров к сайтам.</p>
      </section>
      <div className="grid2">
        <div className="card way">
          <div className="way-num">1</div>
          <h2>Сначала сайты</h2>
          <ol>
            <li>Откройте каталог и отметьте нужные сайты (можно «Выбрать все» по фильтру).</li>
            <li>Нажмите «Заказать».</li>
            <li>В корзине укажите акцепторы и анкоры — доноры распределятся по ним <b>равномерно</b>.</li>
            <li>Оплатите заказ в USDT TRC20.</li>
          </ol>
          <Link to="/sites" className="btn primary">Перейти к сайтам</Link>
        </div>
        <div className="card way">
          <div className="way-num">2</div>
          <h2>Сначала акцепторы</h2>
          <ol>
            <li>Укажите акцептор, анкор и при желании период размещения.</li>
            <li>Нажмите «Выбрать» и отметьте сайты для этого акцептора.</li>
            <li>Добавьте ещё акцепторы — доноров можно скопировать из предыдущего списка.</li>
            <li>Проверьте корзину и оплатите.</li>
          </ol>
          <Link to="/plan" className="btn primary">Указать акцепторы</Link>
        </div>
      </div>
      <div className="card steps">
        <h2>Что происходит после оплаты</h2>
        <div className="timeline">
          <div><b>Ожидает оплаты</b><span>Переведите точную сумму на кошелёк из заказа — оплата определяется автоматически.</span></div>
          <div><b>Оплачен</b><span>Мы получили платёж и передаём заказ в работу.</span></div>
          <div><b>В работе</b><span>Ссылки размещаются, статус каждой видно в заказе.</span></div>
          <div><b>Выполнен</b><span>В заказе появится отчёт со ссылками на страницы размещения.</span></div>
        </div>
      </div>
    </>
  )
}
