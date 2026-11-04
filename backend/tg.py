import hashlib
import hmac
import logging
import os
import threading
import time

import httpx

log = logging.getLogger("tg")


def token():
    return os.getenv("TELEGRAM_BOT_TOKEN", "")


def verify_login(data: dict) -> bool:
    """Проверка подписи Telegram Login Widget: https://core.telegram.org/widgets/login#checking-authorization"""
    if not token() or "hash" not in data:
        return False
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data) if k != "hash" and data[k] is not None)
    secret = hashlib.sha256(token().encode()).digest()
    good = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    try:
        fresh = time.time() - int(data.get("auth_date", 0)) < 86400
    except (TypeError, ValueError):
        return False
    return fresh and hmac.compare_digest(good, str(data["hash"]))


def send(chat_id, text):
    if not token() or not chat_id:
        return
    try:
        httpx.post(f"https://api.telegram.org/bot{token()}/sendMessage",
                   json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True}, timeout=10)
    except httpx.HTTPError as e:
        log.warning("telegram send failed: %s", e)


def notify_admin(text):
    send(os.getenv("ADMIN_TG_CHAT_ID"), text)


def answers():
    price, auto = os.getenv("PRICE_PER_LINK", "15"), os.getenv("PRICE_AUTO", "10")
    site = os.getenv("SITE_URL", "http://localhost:8710")
    return {
        "/start": f"Привет! Мы размещаем сквозные (sitewide) ссылки.\n\n/price — стоимость\n/services — услуги\n/site — каталог сайтов\n/pay — оплата",
        "/price": f"Сквозная ссылка: ${price} за сайт при выборе сайтов, ${auto} при авто-подборе. Без скрытых платежей.",
        "/services": "• Сквозные ссылки (sitewide) на сайтах из каталога\n• Статьи — скоро\n\nВы выбираете сайты, указываете анкоры и акцепторы, оплачиваете — мы размещаем и присылаем отчёт.",
        "/site": f"Каталог сайтов и оформление заказа: {site}\nВход по почте или через Telegram.",
        "/pay": "Оплата в USDT (сеть TRC20). Оплата определяется автоматически, после неё заказ уходит в работу.",
    }


def run_bot():
    """Long polling. Отвечает на базовые вопросы, остальное — подсказка со списком команд."""
    offset = 0
    while True:
        try:
            r = httpx.get(f"https://api.telegram.org/bot{token()}/getUpdates",
                          params={"offset": offset, "timeout": 50}, timeout=60)
            body = r.json()
            if not body.get("ok"):  # неверный токен / 409 — без паузы цикл долбил бы API
                log.warning("bot polling: %s", body.get("description"))
                time.sleep(30)
                continue
            for upd in body.get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message") or {}
                text = (msg.get("text") or "").split("@")[0].strip().lower()
                if msg.get("chat"):
                    a = answers()
                    send(msg["chat"]["id"], a.get(text, a["/start"]))
        except Exception as e:
            log.warning("bot polling error: %s", e)
            time.sleep(5)


def start_bot_thread():
    if token():
        threading.Thread(target=run_bot, daemon=True).start()
