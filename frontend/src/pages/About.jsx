import { useApp } from '../App'
export default function About() {
  const { config } = useApp()
  return (
    <section className="card">
      <h1>О нас</h1>
      <p>Сервис заказа сквозных ссылок.</p>
      {config.support_url && (
        <a className="btn" href={config.support_url} target="_blank" rel="noreferrer">
          Написать в поддержку
        </a>
      )}
    </section>
  )
}
