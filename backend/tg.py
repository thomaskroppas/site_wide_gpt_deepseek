import fcntl
import logging
import os
import re
import threading
import socket
import ssl
from lifecycle import stopping

import httpx

from authentication import bind_challenge

log = logging.getLogger("tg")
_worker = None


def token():
    return os.getenv("TELEGRAM_BOT_TOKEN", "")


def call(method, payload, timeout=10):
    r = httpx.post(f"https://api.telegram.org/bot{token()}/{method}", json=payload, timeout=timeout)
    try:
        data = r.json()
    except ValueError:
        raise TelegramError("http" if r.status_code >= 400 else "decode", r.status_code) from None
    if not isinstance(data, dict):
        raise TelegramError("decode", r.status_code)
    if r.status_code != 200 or not data.get("ok"):
        retry = (data.get("parameters") or {}).get("retry_after", 0)
        code = data.get("error_code", r.status_code)
        kind = "api"
        if code == 409:
            detail = str(data.get("description", "")).lower()
            kind = (
                "webhook_conflict"
                if "webhook" in detail
                else "poller_conflict" if "getupdates" in detail else "conflict"
            )
        raise TelegramError(
            kind, code if type(code) is int else r.status_code, retry if type(retry) is int else 0
        )
    if "result" not in data:
        raise TelegramError("decode", r.status_code)
    return data["result"]


class TelegramError(RuntimeError):
    def __init__(self, kind, status, retry=0):
        self.kind, self.status, self.retry = kind, status, retry
        super().__init__(kind)


def diagnosis(error):
    if isinstance(error, TelegramError):
        return error.kind, error.status, error.retry
    cause = error
    while cause:
        if isinstance(cause, (ssl.SSLError, socket.gaierror)):
            return ("tls" if isinstance(cause, ssl.SSLError) else "dns"), 0, 0
        cause = cause.__cause__ or cause.__context__
    return (
        (
            "timeout"
            if isinstance(error, httpx.TimeoutException)
            else "connection" if isinstance(error, httpx.NetworkError) else "processing"
        ),
        0,
        0,
    )


def support_url():
    value = os.getenv("SUPPORT_CONTACT", "").strip()
    match = re.fullmatch(r"(?:@|https://t[.]me/)?([A-Za-z][A-Za-z0-9_]{3,31})/?", value)
    return "https://t.me/" + match[1] if match else None


def send(chat_id, text, **options):
    if not token() or not chat_id:
        return
    try:
        call("sendMessage", {"chat_id": chat_id, "text": text, "disable_web_page_preview": True, **options})
    except (httpx.HTTPError, RuntimeError, ValueError) as error:
        kind, status, retry = diagnosis(error)
        log.warning(
            "Telegram method=sendMessage category=%s status=%d retry_seconds=%d", kind, status, retry
        )
        raise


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
        send(
            uid, "Напоминания включены" if enabled else "Напоминания отключены. Включить снова: /reminders"
        )
        return
    if cb:
        data = cb.get("data", "")
        ok = data.startswith("login:") and bind_challenge(data[6:], sender, confirm=True)
        call("answerCallbackQuery", {"callback_query_id": cb["id"]})
        send(
            uid,
            (
                "Теперь можете вернуться на сайт"
                if ok
                else "Запрос входа недействителен. Начните вход на сайте ещё раз."
            ),
        )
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
            send(uid, "Запрос входа недействителен. Начните вход на сайте ещё раз.")
        return
    if cmd == "/start" and arg and arg != "support":
        send(uid, "Начните вход на сайте ещё раз.")
        return
    support = support_url()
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
            log.warning("Telegram method=getUpdates category=local_poller_exists")
            return
        from db import Job, SessionLocal, now
        from datetime import timedelta

        cursor_key = "tg-cursor:" + digest(token())[:16]
        with SessionLocal() as db:
            cursor = db.get(Job, cursor_key)
            offset = cursor.payload["offset"] if cursor and cursor.due > now() - timedelta(days=6) else 0
        attempts = 0
        while not stopping.is_set():
            try:
                updates = call("getUpdates", {"offset": offset, "timeout": 2}, 5)
                if not isinstance(updates, list):
                    raise TelegramError("decode", 200)
                before = offset
                for upd in updates:
                    if stopping.is_set():
                        break
                    update_id = upd.get("update_id") if isinstance(upd, dict) else None
                    if type(update_id) is not int:
                        log.warning("Telegram method=getUpdates category=invalid_update")
                        continue
                    process_update(upd)
                    offset = update_id + 1
                if before != offset:
                    with SessionLocal.begin() as db:
                        db.merge(
                            Job(
                                key=cursor_key,
                                kind="telegram_cursor",
                                state="done",
                                payload={"offset": offset},
                                due=now(),
                            )
                        )
                attempts = 0
            except Exception as error:
                attempts += 1
                kind, code, retry = diagnosis(error)
                delay = max(min(120, 2 ** min(attempts, 7)), retry)
                log.warning(
                    "Telegram method=getUpdates category=%s status=%d retry_seconds=%d attempt=%d",
                    kind,
                    code,
                    delay,
                    attempts,
                )
                stopping.wait(delay)


def process_update(update):
    from db import Job, SessionLocal, now
    from authentication import digest
    from sqlalchemy.exc import IntegrityError

    key = f"tg:{digest(token())[:16]}:{update['update_id']}"
    try:
        with SessionLocal.begin() as db:
            db.add(Job(key=key, kind="telegram_update", payload={}, state="received", due=now()))
    except IntegrityError:
        return
    try:
        handle(update)
        state = "done"
    except Exception as error:
        kind, code, _ = diagnosis(error)
        log.warning("Telegram method=handleUpdate category=%s status=%d", kind, code)
        state = "uncertain"
    with SessionLocal.begin() as db:
        db.get(Job, key).state = state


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
