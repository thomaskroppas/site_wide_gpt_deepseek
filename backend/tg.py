import fcntl
import logging
import os
import re
import threading
import time

import httpx

from authentication import bind_challenge

log = logging.getLogger("tg")
_worker = None


def token():
    return os.getenv("TELEGRAM_BOT_TOKEN", "")


def call(method, payload, timeout=10):
    r = httpx.post(f"https://api.telegram.org/bot{token()}/{method}", json=payload, timeout=timeout)
    if r.status_code != 200 or not r.json().get("ok"):
        raise RuntimeError("Telegram API unavailable")
    return r.json()["result"]


def send(chat_id, text, **options):
    if not token() or not chat_id:
        return
    try:
        call("sendMessage", {"chat_id": chat_id, "text": text, "disable_web_page_preview": True, **options})
    except (httpx.HTTPError, RuntimeError, ValueError):
        log.warning("Telegram: сообщение не доставлено")


def notify_admin(text):
    send(os.getenv("ADMIN_TG_USER_ID"), text)


def handle(update):
    cb = update.get("callback_query", {})
    msg = cb.get("message") or update.get("message") or {}
    chat = msg.get("chat", {})
    sender = cb.get("from") or msg.get("from") or {}
    if chat.get("type") != "private" or not sender.get("id") or chat.get("id") != sender["id"]:
        return
    uid = sender["id"]
    if msg.get("text") == "/reminders" or cb.get("data") == "reminders:off":
        from db import SessionLocal, User, Cart
        from jobs import reminder

        enabled = not cb
        with SessionLocal.begin() as db:
            user = db.query(User).filter_by(telegram_id=str(uid)).first()
            if user:
                user.reminders = enabled
                cart = db.get(Cart, user.id)
                if enabled and cart:
                    reminder(db, cart, user)
        if cb:
            call("answerCallbackQuery", {"callback_query_id": cb["id"]})
        send(uid, "Напоминания включены" if enabled else "Напоминания отключены. Включить снова: /reminders")
        return
    if cb:
        data = cb.get("data", "")
        ok = data.startswith("login:") and bind_challenge(data[6:], sender, confirm=True)
        call("answerCallbackQuery", {"callback_query_id": cb["id"]})
        send(uid, "Теперь можете вернуться на сайт" if ok else "Запрос входа недействителен")
        return
    cmd, _, arg = msg.get("text", "").strip().partition(" ")
    cmd = cmd.split("@")[0]
    if cmd == "/start" and re.fullmatch(r"[a-zA-Z0-9_-]{32}", arg):
        if bind_challenge(arg, sender):
            send(
                uid,
                "Подтвердите вход, если вы открыли сайт на своём устройстве.",
                reply_markup={
                    "inline_keyboard": [[{"text": "Подтвердить вход", "callback_data": "login:" + arg}]]
                },
            )
        else:
            send(uid, "Запрос входа недействителен")
        return
    support = os.getenv("SUPPORT_CONTACT", "")
    answers = {
        "/price": f"Выбор сайтов — ${os.getenv('PRICE_PER_LINK','15')}, автоподбор — ${os.getenv('PRICE_AUTO','10')}.",
        "/pay": "Переведите USDT TRC20 и отправьте хэш в заказе. Оплату подтвердит администратор.",
        "/site": f"Каталог доступен после входа через Telegram. {os.getenv('SITE_URL','')}",
        "/services": "Сквозные ссылки из каталога или с автоподбором.",
        "/support": "Связаться с поддержкой: " + (support or "контакт пока не настроен"),
    }
    send(
        uid,
        answers.get(
            "/support" if cmd == "/start" and arg == "support" else cmd,
            "Каталог /site · Цены /price · Услуги /services · Оплата /pay · Поддержка /support",
        ),
    )


def run_bot():
    import tempfile
    from authentication import digest
    from pathlib import Path

    with (Path(tempfile.gettempdir()) / ("sitewide-" + digest(token())[:16] + ".lock")).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        offset = 0
        while True:
            try:
                for upd in call("getUpdates", {"offset": offset, "timeout": 45}, 55):
                    handle(upd)
                    offset = upd["update_id"] + 1
            except Exception:
                log.warning("Telegram polling unavailable")
                time.sleep(5)


def start_bot_thread():
    global _worker
    if token() and os.getenv("TELEGRAM_POLLING") == "1" and not (_worker and _worker.is_alive()):
        _worker = threading.Thread(target=run_bot, daemon=True)
        _worker.start()


def cache_avatar(db, uid):
    import base64
    from db import User, now

    user = db.get(User, uid)
    if not token() or not user or not user.telegram_id:
        return
    photos = call("getUserProfilePhotos", {"user_id": user.telegram_id, "limit": 1}).get("photos", [])
    data = None
    if photos and photos[0]:
        info = call("getFile", {"file_id": photos[0][0]["file_id"]})
        if info.get("file_size", 0) > 512000:
            return
        r = httpx.get(f"https://api.telegram.org/file/bot{token()}/{info['file_path']}", timeout=10)
        if r.status_code != 200:
            raise RuntimeError("avatar_download")
        if len(r.content) <= 512000 and r.content.startswith(b"\xff\xd8\xff"):
            data = base64.b64encode(r.content).decode()
    user.avatar_data, user.avatar_updated = data, now()
