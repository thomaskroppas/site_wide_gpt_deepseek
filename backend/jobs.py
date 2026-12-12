import os
import uuid
from datetime import timedelta

from sqlalchemy.exc import IntegrityError

from db import Cart, Job, User, now


def enqueue(db, key, kind, payload, due=None):
    if db.get(Job, key):
        return
    try:
        with db.begin_nested():
            db.add(Job(key=key, kind=kind, payload=payload, due=due or now()))
            db.flush()
    except IntegrityError:
        pass


def message(db, chat, text, key=None, **options):
    if chat:
        enqueue(db, key or str(uuid.uuid4()), "message", dict(chat_id=chat, text=text, **options))


def admin_notice(db, text, key=None):
    message(db, os.getenv("ADMIN_TG_USER_ID"), text, key)


def order_notice(db, order, text):
    url = os.getenv("SITE_URL", "").rstrip("/")
    message(
        db,
        order.user.telegram_id,
        text,
        f"order:{order.id}:{order.status}",
        reply_markup={"inline_keyboard": [[{"text": "Открыть заказ", "url": f"{url}/orders/{order.id}"}]]},
    )


def reminder(db, cart, user):
    if cart.content and user.reminders and user.telegram_id:
        delay = timedelta(minutes=int(os.getenv("REMINDER_MINUTES", "60")))
        enqueue(
            db,
            f"reminder:{user.id}:{cart.version}",
            "reminder",
            {"uid": user.id, "version": cart.version},
            now() + delay,
        )


def dispatch(db, job):
    import tg

    if job.kind == "message":
        if not tg.token():
            raise RuntimeError("telegram_unconfigured")
        tg.call("sendMessage", job.payload)
    elif job.kind == "reminder":
        uid = job.payload["uid"]
        # SQLite has no SELECT FOR UPDATE. The no-op write serializes this final
        # consent/version check with checkout, edits and opt-out on both databases.
        db.query(Cart).filter_by(user_id=uid).update({"version": Cart.version})
        db.query(User).filter_by(id=uid).update({"reminders": User.reminders})
        cart = db.get(Cart, uid)
        user = db.get(User, uid)
        if (
            not user
            or not user.reminders
            or not cart
            or cart.version != job.payload["version"]
            or not cart.content
        ):
            return
        from shopping import snapshot

        if not snapshot(cart)["count"]:
            return
        due = (cart.last_interaction or cart.updated_at) + timedelta(
            minutes=int(os.getenv("REMINDER_MINUTES", "60"))
        )
        if due > now():
            job.due = due
            return "defer"
        if not tg.token():
            raise RuntimeError("telegram_unconfigured")
        tg.call(
            "sendMessage",
            {
                "chat_id": user.telegram_id,
                "text": "Вы начали оформлять заказ, но не завершили его. Возможно, вам нужна помощь?",
                "reply_markup": {
                    "inline_keyboard": [
                        [{"text": "Продолжить оформление", "url": os.getenv("SITE_URL", "") + "/cart"}],
                        [
                            {
                                "text": "Связаться с поддержкой",
                                "url": "https://t.me/"
                                + os.getenv("TELEGRAM_BOT_NAME", "")
                                + "?start=support",
                            }
                        ],
                        [{"text": "Отказаться от таких уведомлений", "callback_data": "reminders:off"}],
                    ]
                },
            },
        )
    elif job.kind == "avatar":
        tg.cache_avatar(db, job.payload["uid"])
    elif job.kind == "sheet":
        import sheets

        sheets.prepare(db, job.payload["batch"])
    elif job.kind == "date":
        import sheets

        sheets.apply_date(db, job.payload)
    elif job.kind == "sync":
        import sheets

        sheets.sync(db, job.payload["batch"])
