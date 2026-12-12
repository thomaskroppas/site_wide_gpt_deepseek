import asyncio
import logging
import httpx
import os
from datetime import timedelta

from sqlalchemy import update

from db import Batch, Job, SessionLocal, audit, now
from jobs import admin_notice, dispatch

log = logging.getLogger("worker")


def tick():
    with SessionLocal() as db:
        eligible = (Job.state.in_(["queued", "running"]), Job.due <= now())
        job = db.query(Job).filter(*eligible).order_by(Job.due, Job.key).first()
        if job is None:
            return False
        key = job.key
        lease = now() + timedelta(minutes=10)
        claimed = db.execute(
            update(Job)
            .where(Job.key == key, *eligible)
            .values(state="sending" if job.kind in ("message", "reminder") else "running", due=lease)
        ).rowcount
        db.commit()
        if not claimed:
            return True
        try:
            deferred = dispatch(db, job) == "defer"
            if job.kind == "sync":
                job.state = "queued"
                job.due = now() + timedelta(seconds=int(os.getenv("SHEET_SYNC_SECONDS", "120")))
            else:
                job.state = "queued" if deferred else "done"
            job.error, job.attempts = None, 0
        except Exception as e:
            db.rollback()
            job = db.get(Job, key)
            known = {
                "google_unconfigured",
                "google_authorization",
                "google_api",
                "duplicate_google_files",
                "awaiting_reconciliation",
                "sheet_structure",
                "sheet_missing",
                "telegram_unconfigured",
                "sheet_not_ready",
            }
            code = str(e) if type(e) is RuntimeError and str(e) in known else "service_unavailable"
            if job.kind in ("message", "date") and job.error != code:
                audit(db, None, "job.delivery_error", job.key, code)
            if job.kind in ("sheet", "sync"):
                batch = db.get(Batch, job.payload["batch"])
                if job.error != code:
                    admin_notice(db, f"Google: заказ #{batch.order_id}, состояние {code}.")
                batch.sheet_state = code
            job.attempts += 1
            ambiguous = isinstance(
                e, (httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError)
            ) and job.kind in ("reminder", "message")
            job.state, job.error = ("uncertain" if ambiguous else "queued"), code
            job.due = now() + timedelta(seconds=min(3600, 15 * 2 ** min(8, job.attempts)))
        db.commit()
        return True


async def run():
    next_expiration = now()
    while True:
        try:
            if now() >= next_expiration:
                await asyncio.to_thread(expire_invoices)
                next_expiration = now() + timedelta(minutes=1)
            busy = await asyncio.to_thread(tick)
        except Exception:
            log.warning("Очередь временно недоступна")
            busy = False
        await asyncio.sleep(0.2 if busy else 3)


def expire_invoices():
    from db import Order
    from main import ORDER_TTL

    with SessionLocal.begin() as db:
        db.query(Order).filter(
            Order.status == "awaiting_payment", Order.paid_at.is_(None), Order.created_at < now() - ORDER_TTL
        ).update({"status": "expired"})
