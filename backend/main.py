import asyncio
import csv
import io
import logging
import os
import random
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import bcrypt
import jwt
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.orm import Session

import tg
import tron
from db import Base, Order, OrderItem, SessionLocal, Site, User, engine, get_db, now

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("app")

SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-change-me")
PRICE = Decimal(os.getenv("PRICE_PER_LINK", "10"))
MIN_LINKS = int(os.getenv("MIN_ORDER_LINKS", "1"))
WALLET = os.getenv("USDT_TRC20_WALLET", "")
ORDER_TTL = timedelta(hours=72)
STATUSES = ["awaiting_payment", "paid", "in_progress", "done", "cancelled", "expired"]
ITEM_STATUSES = ["pending", "placed", "unavailable"]
DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


# ── Auth ──────────────────────────────────────────────────────────────────────

def make_token(user: User) -> dict:
    tok = jwt.encode({"sub": str(user.id), "exp": now() + timedelta(days=30)}, SECRET_KEY, algorithm="HS256")
    return {"token": tok, "user": user_out(user)}


def user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "telegram_username": u.telegram_username, "is_admin": u.is_admin}


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
                 db: Session = Depends(get_db)) -> User:
    try:
        uid = int(jwt.decode(cred.credentials, SECRET_KEY, algorithms=["HS256"])["sub"])
    except Exception:
        raise HTTPException(401, "Не авторизован")
    user = db.get(User, uid)
    if not user:
        raise HTTPException(401, "Не авторизован")
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Только для администратора")
    return user


class Creds(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def norm_email(cls, v):
        v = v.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("Некорректный email")
        return v


# ── Orders ────────────────────────────────────────────────────────────────────

class Group(BaseModel):
    acceptor: str = Field(max_length=2048)
    anchor: str = Field(min_length=1, max_length=512)
    date_from: date | None = None
    date_to: date | None = None
    site_ids: list[int] = []

    @field_validator("acceptor")
    @classmethod
    def url(cls, v):
        v = v.strip()
        if not re.match(r"^https?://[^\s/]+\.[^\s]+", v):
            raise ValueError("Акцептор должен быть ссылкой вида https://site.com/page")
        return v

    @field_validator("anchor")
    @classmethod
    def anchor_strip(cls, v):
        if not v.strip():
            raise ValueError("Укажите анкор")
        return v.strip()

    @model_validator(mode="after")
    def dates(self):
        if bool(self.date_from) != bool(self.date_to):
            raise ValueError("Укажите обе даты размещения")
        if self.date_from and self.date_to < self.date_from:
            raise ValueError("Дата окончания раньше даты начала")
        return self


class OrderIn(BaseModel):
    mode: str = Field(pattern="^(sites|groups)$")
    groups: list[Group] = Field(min_length=1, max_length=200)
    site_ids: list[int] = []


def build_items(data: OrderIn) -> list[tuple[int, Group, int]]:
    """(номер группы, группа, site_id). В режиме sites доноры распределяются по акцепторам по кругу."""
    if data.mode == "sites":
        ids = list(dict.fromkeys(data.site_ids))
        return [(i % len(data.groups), data.groups[i % len(data.groups)], sid) for i, sid in enumerate(ids)]
    return [(n, g, sid) for n, g in enumerate(data.groups) for sid in dict.fromkeys(g.site_ids)]


def unique_amount(db: Session, total: Decimal) -> Decimal:
    """Сумма к оплате = итог + уникальные тысячные, по ним платёж сопоставляется с заказом."""
    taken = {o.pay_amount for o in db.query(Order).filter(Order.status == "awaiting_payment")}
    free = [total + Decimal(n) / 1000 for n in range(1, 1000) if total + Decimal(n) / 1000 not in taken]
    if not free:
        raise HTTPException(503, "Слишком много неоплаченных заказов, попробуйте позже")
    return random.choice(free)


def order_out(o: Order, full=True) -> dict:
    d = {"id": o.id, "status": o.status, "mode": o.mode, "links_count": o.links_count,
         "price_per_link": o.price_per_link, "total": float(o.total), "pay_amount": f"{o.pay_amount:.3f}",
         "tx_id": o.tx_id, "paid_at": o.paid_at, "created_at": o.created_at, "admin_note": o.admin_note,
         "expires_at": o.created_at + ORDER_TTL, "wallet": WALLET,
         "user": o.user.email or (f"@{o.user.telegram_username}" if o.user.telegram_username else f"tg:{o.user.telegram_id}")}
    if full:
        d["items"] = [{"id": i.id, "group_no": i.group_no, "domain": i.site.domain, "acceptor": i.acceptor,
                       "anchor": i.anchor, "date_from": i.date_from, "date_to": i.date_to,
                       "status": i.status, "placed_url": i.placed_url} for i in o.items]
    return d


def check_payments(db: Session, only: Order | None = None) -> None:
    pending = [only] if only else db.query(Order).filter(Order.status == "awaiting_payment").all()
    for o in [o for o in pending if now() - o.created_at > ORDER_TTL]:
        o.status = "expired"
    pending = [o for o in pending if o.status == "awaiting_payment"]
    if not pending or not WALLET:
        db.commit()
        return
    to_ms = lambda dt: int((dt - datetime(1970, 1, 1)).total_seconds() * 1000)
    min_ts = min(to_ms(o.created_at) for o in pending)
    try:
        transfers = tron.fetch_incoming(WALLET, min_ts)
    except Exception as e:
        log.warning("trongrid failed: %s", e)
        db.commit()
        return
    used = {t for (t,) in db.query(Order.tx_id).filter(Order.tx_id.isnot(None))}
    for o in pending:
        if tx := tron.find_payment(transfers, WALLET, o.pay_amount, to_ms(o.created_at), used):
            o.status, o.tx_id, o.paid_at = "paid", tx, now()
            used.add(tx)
            tg.notify_admin(f"💰 Оплачен заказ #{o.id}: {o.links_count} ссылок, {o.pay_amount} USDT")
            if o.user.telegram_id:
                tg.send(o.user.telegram_id, f"Оплата заказа #{o.id} получена. Заказ передан в работу.")
    db.commit()


# ── App ───────────────────────────────────────────────────────────────────────

DEMO = [("techpulse", "Technology"), ("cryptowave", "Crypto"), ("healthbeat", "Health"), ("travelnest", "Travel"),
        ("financehub", "Finance"), ("autodrive", "Auto"), ("homecraft", "Home"), ("gamezone", "Gaming"),
        ("sportarena", "Sport"), ("fashionist", "Fashion"), ("foodiehub", "Food"), ("edulearn", "Education")]


def bootstrap():
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if (email := os.getenv("ADMIN_EMAIL")) and (pwd := os.getenv("ADMIN_PASSWORD")):
            u = db.query(User).filter(User.email == email.lower()).first()
            if not u:
                db.add(User(email=email.lower(), password_hash=bcrypt.hashpw(pwd.encode(), bcrypt.gensalt()).decode(), is_admin=True))
            else:
                u.is_admin = True
        if os.getenv("SEED_DEMO") == "1" and not db.query(Site).first():
            rnd = random.Random(1)
            for i in range(60):
                name, cat = DEMO[i % len(DEMO)]
                db.add(Site(domain=f"{name}{i + 1}.com", dr=rnd.randint(5, 80), traffic=rnd.randint(100, 90000),
                            country=rnd.choice(["US", "DE", "UK", "FR", "ES", "IT", "PL", "NL"]),
                            language=rnd.choice(["en", "de", "fr", "es", "it"]), category=cat))
        db.commit()


async def payment_loop():
    while True:
        await asyncio.sleep(60)
        try:
            await asyncio.to_thread(lambda: check_payments(SessionLocal()))
        except Exception as e:
            log.warning("payment loop: %s", e)


@asynccontextmanager
async def lifespan(_):
    bootstrap()
    tg.start_bot_thread()
    task = asyncio.create_task(payment_loop())
    yield
    task.cancel()


app = FastAPI(title="Sitewide", lifespan=lifespan)


@app.get("/api/config")
def config():
    return {"price_per_link": float(PRICE), "min_links": MIN_LINKS, "telegram_bot": os.getenv("TELEGRAM_BOT_NAME", ""),
            "wallet": WALLET}


@app.post("/api/auth/register")
def register(c: Creds, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == c.email).first():
        raise HTTPException(400, "Этот email уже зарегистрирован")
    u = User(email=c.email, password_hash=bcrypt.hashpw(c.password.encode(), bcrypt.gensalt()).decode())
    db.add(u)
    db.commit()
    return make_token(u)


@app.post("/api/auth/login")
def login(c: Creds, db: Session = Depends(get_db)):
    u = db.query(User).filter(User.email == c.email).first()
    if not u or not u.password_hash or not bcrypt.checkpw(c.password.encode(), u.password_hash.encode()):
        raise HTTPException(400, "Неверный email или пароль")
    return make_token(u)


@app.post("/api/auth/telegram")
def telegram_login(data: dict, db: Session = Depends(get_db)):
    if not tg.verify_login(data):
        raise HTTPException(400, "Не удалось подтвердить вход через Telegram")
    u = db.query(User).filter(User.telegram_id == str(data["id"])).first()
    if not u:
        u = User(telegram_id=str(data["id"]))
        db.add(u)
    u.telegram_username = data.get("username")
    db.commit()
    return make_token(u)


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return user_out(user)


def site_out(s: Site) -> dict:
    return {"id": s.id, "domain": s.domain, "dr": s.dr, "traffic": s.traffic, "country": s.country,
            "language": s.language, "category": s.category, "is_active": s.is_active}


@app.get("/api/sites")
def sites(user: User = Depends(current_user), db: Session = Depends(get_db)):
    # shortcut: отдаём весь каталог, фильтрация на клиенте; при >20k сайтов перейти на серверную пагинацию
    return [site_out(s) for s in db.query(Site).filter(Site.is_active == True).order_by(Site.dr.desc())]


@app.post("/api/orders")
def create_order(data: OrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    items = build_items(data)
    if len(items) < MIN_LINKS:
        raise HTTPException(400, f"Минимальный заказ — {MIN_LINKS} ссылок")
    ids = {sid for _, _, sid in items}
    active = {s.id for s in db.query(Site.id).filter(Site.id.in_(ids), Site.is_active == True)}
    if ids - active:
        raise HTTPException(400, "Часть выбранных сайтов больше недоступна, обновите список")
    total = PRICE * len(items)
    o = Order(user_id=user.id, mode=data.mode, links_count=len(items), price_per_link=float(PRICE),
              total=total, pay_amount=unique_amount(db, total))
    o.items = [OrderItem(group_no=n + 1, site_id=sid, acceptor=g.acceptor, anchor=g.anchor,
                         date_from=g.date_from, date_to=g.date_to) for n, g, sid in items]
    db.add(o)
    db.commit()
    tg.notify_admin(f"🆕 Новый заказ #{o.id}: {o.links_count} ссылок на ${total}, ждёт оплаты")
    return order_out(o)


def own_order(oid: int, user: User, db: Session) -> Order:
    o = db.get(Order, oid)
    if not o or (o.user_id != user.id and not user.is_admin):
        raise HTTPException(404, "Заказ не найден")
    return o


@app.get("/api/orders")
def my_orders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [order_out(o, False) for o in db.query(Order).filter(Order.user_id == user.id).order_by(Order.id.desc())]


@app.get("/api/orders/{oid}")
def get_order(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return order_out(own_order(oid, user, db))


@app.post("/api/orders/{oid}/check")
def check_order(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o = own_order(oid, user, db)
    if o.status == "awaiting_payment":
        check_payments(db, o)
    return order_out(o)


@app.post("/api/orders/{oid}/cancel")
def cancel_order(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o = own_order(oid, user, db)
    if o.status != "awaiting_payment":
        raise HTTPException(400, "Отменить можно только неоплаченный заказ")
    o.status = "cancelled"
    db.commit()
    return order_out(o)


# ── Admin ─────────────────────────────────────────────────────────────────────

@app.get("/api/admin/orders")
def admin_orders(status: str = "", _: User = Depends(admin_user), db: Session = Depends(get_db)):
    q = db.query(Order).order_by(Order.id.desc())
    if status:
        q = q.filter(Order.status == status)
    return [order_out(o, False) for o in q.limit(500)]


class OrderPatch(BaseModel):
    status: str | None = None
    admin_note: str | None = None


@app.patch("/api/admin/orders/{oid}")
def admin_patch_order(oid: int, p: OrderPatch, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    o = own_order(oid, admin, db)
    if p.status:
        if p.status not in STATUSES:
            raise HTTPException(400, "Неизвестный статус")
        if p.status == "paid" and not o.paid_at:
            o.paid_at = now()
        if p.status != o.status and o.user.telegram_id and p.status in ("in_progress", "done"):
            tg.send(o.user.telegram_id, f"Заказ #{o.id}: " + ("в работе" if p.status == "in_progress" else "выполнен, отчёт в личном кабинете"))
        o.status = p.status
    if p.admin_note is not None:
        o.admin_note = p.admin_note
    db.commit()
    return order_out(o)


class ItemPatch(BaseModel):
    status: str | None = None
    placed_url: str | None = None
    domain: str | None = None


@app.patch("/api/admin/items/{iid}")
def admin_patch_item(iid: int, p: ItemPatch, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    i = db.get(OrderItem, iid)
    if not i:
        raise HTTPException(404, "Позиция не найдена")
    if p.status:
        if p.status not in ITEM_STATUSES:
            raise HTTPException(400, "Неизвестный статус")
        i.status = p.status
    if p.placed_url is not None:
        i.placed_url = p.placed_url.strip()
    if p.domain:
        s = db.query(Site).filter(Site.domain == clean_domain(p.domain)).first()
        if not s:
            raise HTTPException(400, "Такого сайта нет в базе")
        i.site_id, i.status = s.id, "pending"
    db.commit()
    db.refresh(i)
    return order_out(db.get(Order, i.order_id))


@app.get("/api/admin/orders/{oid}/csv")
def admin_order_csv(oid: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    o = own_order(oid, admin, db)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Донор", "Акцептор", "Анкор", "Дата с", "Дата по"])
    for i in o.items:
        if i.status != "unavailable":
            w.writerow([i.site.domain, i.acceptor, i.anchor, i.date_from or "", i.date_to or ""])
    return Response("﻿" + buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=order-{o.id}.csv"})


def clean_domain(v: str) -> str:
    v = re.sub(r"^https?://", "", v.strip().lower()).split("/")[0]
    return v.removeprefix("www.")


def parse_sites(text: str) -> list[dict]:
    """Строки: домен[;DR;трафик;страна;язык;категория]. Разделитель — таб, ; или , (вставка из Excel/Google Sheets)."""
    out = {}
    for line in text.splitlines():
        parts = [p.strip() for p in re.split(r"[\t;,]", line)]
        d = clean_domain(parts[0]) if parts else ""
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", d):
            continue
        num = lambda k: int(re.sub(r"\D", "", parts[k]) or 0) if len(parts) > k else None
        txt = lambda k: parts[k] if len(parts) > k else None
        out[d] = {"domain": d, "dr": num(1), "traffic": num(2), "country": txt(3), "language": txt(4), "category": txt(5)}
    return list(out.values())


class TextIn(BaseModel):
    text: str = Field(max_length=5_000_000)


@app.get("/api/admin/sites")
def admin_sites(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    return [site_out(s) for s in db.query(Site).order_by(Site.domain)]


@app.post("/api/admin/sites/import")
def admin_import(t: TextIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    rows = parse_sites(t.text)
    existing = {s.domain: s for s in db.query(Site).filter(Site.domain.in_([r["domain"] for r in rows]))}
    added = updated = 0
    for r in rows:
        s = existing.get(r["domain"])
        if not s:
            s = Site(domain=r["domain"])
            db.add(s)
            added += 1
        else:
            updated += 1
        s.is_active = True
        for k in ("dr", "traffic", "country", "language", "category"):
            if r[k] is not None:
                setattr(s, k, r[k])
    db.commit()
    return {"added": added, "updated": updated}


@app.post("/api/admin/sites/remove")
def admin_remove(t: TextIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    domains = [r["domain"] for r in parse_sites(t.text)]
    # мягкое удаление: сайт пропадает из каталога, но остаётся в старых заказах
    n = db.query(Site).filter(Site.domain.in_(domains), Site.is_active == True).update({"is_active": False})
    db.commit()
    return {"removed": n}


class SitePatch(BaseModel):
    is_active: bool


@app.patch("/api/admin/sites/{sid}")
def admin_patch_site(sid: int, p: SitePatch, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    s = db.get(Site, sid)
    if not s:
        raise HTTPException(404, "Сайт не найден")
    s.is_active = p.is_active
    db.commit()
    return site_out(s)


@app.get("/api/admin/users")
def admin_users(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    return [{**user_out(u), "telegram_id": u.telegram_id, "created_at": u.created_at,
             "orders": db.query(Order).filter(Order.user_id == u.id).count()}
            for u in db.query(User).order_by(User.id.desc())]


# ── SPA ───────────────────────────────────────────────────────────────────────

@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404)
    f = (DIST / path).resolve()
    if path and f.is_file() and DIST in f.parents:
        return FileResponse(f)
    if not (DIST / "index.html").exists():
        return Response("Фронтенд не собран: cd frontend && npm install && npm run build", media_type="text/plain")
    return FileResponse(DIST / "index.html")
