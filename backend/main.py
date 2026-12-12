import asyncio
import csv
import io
import logging
import os
import random
import re
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import bcrypt
import jwt
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from typing import Annotated

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, insert, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, object_session

import tg
import tron
from db import Base, Order, OrderItem, SessionLocal, Site, User, engine, get_db, now

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("app")
# httpx пишет URL запросов в INFO, а в URL Telegram API лежит токен бота
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

SECRET_KEY = os.getenv("SECRET_KEY", "")
if len(SECRET_KEY) < 16 or "change-me" in SECRET_KEY:
    raise RuntimeError("Задайте SECRET_KEY в .env (случайная строка от 16 символов)")
PRICE = Decimal(os.getenv("PRICE_PER_LINK", "15"))  # выбор сайтов вручную
PRICE_AUTO = Decimal(os.getenv("PRICE_AUTO", "10"))  # авто-подбор доноров
MIN_LINKS = int(os.getenv("MIN_ORDER_LINKS", "1"))
MIN_TOTAL = Decimal(os.getenv("MIN_ORDER_USD", "300"))  # для любого способа заказа
WALLET = os.getenv("USDT_TRC20_WALLET", "")
ORDER_TTL = timedelta(hours=72)
STATUSES = ["awaiting_payment", "paid", "in_progress", "done", "cancelled", "expired"]
ITEM_STATUSES = ["pending", "placed", "unavailable"]
SiteId = Annotated[int, Field(ge=1, le=2**31 - 1)]  # без границ огромное число роняет SQLite с 500
DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
MAX_OPEN_ORDERS = 5
MAX_ITEMS = 500_000
ITEMS_SHOWN = 1000  # больше браузер не отрисует; полный список — в CSV
# shortcut: блокировки и лимитер в памяти процесса — верно при одном воркере uvicorn; при нескольких — Redis/advisory lock
ORDER_LOCK = threading.Lock()  # выбор уникальной суммы + запись заказа
PAYMENT_LOCK = threading.Lock()  # проверка оплат из фонового цикла и из /check
_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(key: str, limit: int, per: int) -> None:
    t = time.monotonic()
    if len(_hits) > 10_000:  # ключи по IP/email иначе копятся вечно
        for k in [k for k, v in _hits.items() if not v or t - v[-1] > 3600]:
            del _hits[k]
    q = _hits[key]
    while q and t - q[0] > per:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Слишком много попыток, подождите минуту")
    q.append(t)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


# ── Auth ──────────────────────────────────────────────────────────────────────

def make_token(user: User) -> dict:
    tok = jwt.encode({"sub": str(user.id), "exp": now() + timedelta(days=7)}, SECRET_KEY, algorithm="HS256")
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


def hash_pw(pwd: str) -> str:
    return bcrypt.hashpw(pwd.encode(), bcrypt.gensalt()).decode()


def norm_email(v):
    if v is None:
        return v
    v = v.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
        raise ValueError("Некорректный email")
    return v


class Creds(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    _email = field_validator("email")(norm_email)


# ── Orders ────────────────────────────────────────────────────────────────────

class Group(BaseModel):
    acceptor: str = Field(max_length=2048)
    anchor: str = Field(min_length=1, max_length=512)
    date_from: date | None = None
    date_to: date | None = None
    site_ids: list[SiteId] = Field([], max_length=20_000)
    count: int = Field(1, ge=1, le=100_000)  # только для авто-подбора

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
    mode: str = Field(pattern="^(sites|groups|auto)$")
    groups: list[Group] = Field(min_length=1, max_length=200)
    site_ids: list[SiteId] = Field([], max_length=20_000)

    @model_validator(mode="after")
    def cap(self):  # до build_items: авто-подбор 200 × 100k иначе успел бы набрать 20 млн позиций
        n = len(self.site_ids) if self.mode == "sites" else sum(g.count if self.mode == "auto" else len(g.site_ids) for g in self.groups)
        if n > MAX_ITEMS:
            raise ValueError(f"Не больше {MAX_ITEMS} ссылок в одном заказе")
        return self


def build_items(data: OrderIn, db: Session) -> list[tuple[int, Group, int]]:
    """(номер группы, группа, site_id). В режиме sites доноры распределяются по акцепторам по кругу,
    в режиме auto для каждого акцептора берётся count случайных разных активных сайтов."""
    if data.mode == "auto":
        pool = [sid for (sid,) in db.query(Site.id).filter(Site.is_active == True)]
        if max(g.count for g in data.groups) > len(pool):
            raise HTTPException(400, f"В каталоге {len(pool)} сайтов — на один акцептор можно не больше {len(pool)} ссылок")
        return [(n, g, sid) for n, g in enumerate(data.groups) for sid in random.sample(pool, g.count)]
    if data.mode == "sites":
        ids = list(dict.fromkeys(data.site_ids))
        if len(data.groups) > len(ids):
            raise HTTPException(400, "Акцепторов больше, чем выбранных сайтов — часть останется без ссылок")
        return [(i % len(data.groups), data.groups[i % len(data.groups)], sid) for i, sid in enumerate(ids)]
    return [(n, g, sid) for n, g in enumerate(data.groups) for sid in dict.fromkeys(g.site_ids)]


def unique_amount(db: Session, total: Decimal) -> Decimal:
    """Сумма к оплате = итог + уникальные тысячные, по ним платёж сопоставляется с заказом.
    Суммы держим занятыми двойной срок жизни заказа при любом статусе: опоздавший платёж по отменённому
    или истёкшему заказу не должен засчитаться чужому новому заказу с той же суммой."""
    taken = {a for (a,) in db.query(Order.pay_amount).filter(Order.created_at > now() - 2 * ORDER_TTL)}
    free = [total + Decimal(n) / 1000 for n in range(1, 1000) if total + Decimal(n) / 1000 not in taken]
    if not free:
        raise HTTPException(503, "Слишком много неоплаченных заказов, попробуйте позже")
    return random.choice(free)


def order_out(o: Order, full=True) -> dict:
    d = {"id": o.id, "status": o.status, "mode": o.mode, "links_count": o.links_count,
         "price_per_link": o.price_per_link, "total": float(o.total), "pay_amount": f"{o.pay_amount:.3f}",
         "tx_id": o.tx_id, "paid_at": o.paid_at, "created_at": o.created_at,
         "expires_at": o.created_at + ORDER_TTL, "wallet": WALLET}
    if full:
        db = object_session(o)
        q = db.query(OrderItem).filter(OrderItem.order_id == o.id)
        d["placed"] = q.filter(OrderItem.status == "placed").count()
        d["items"] = [{"id": i.id, "group_no": i.group_no, "domain": i.site.domain, "acceptor": i.acceptor,
                       "anchor": i.anchor, "date_from": i.date_from, "date_to": i.date_to,
                       "status": i.status, "placed_url": i.placed_url}
                      for i in q.options(joinedload(OrderItem.site)).order_by(OrderItem.id).limit(ITEMS_SHOWN)]
    return d


def admin_order_out(o: Order, full=True) -> dict:
    contact = o.user.email or (f"@{o.user.telegram_username}" if o.user.telegram_username else f"tg:{o.user.telegram_id}")
    return {**order_out(o, full), "user": contact, "admin_note": o.admin_note}


def check_payments(db: Session, only: Order | None = None) -> None:
    with PAYMENT_LOCK:
        db.expire_all()  # статусы могли смениться в другой сессии, пока ждали блокировку
        _check_payments(db, only)


def _check_payments(db: Session, only: Order | None) -> None:
    """Вызывать только под PAYMENT_LOCK. Сначала ищем оплаты, потом истекаем: заказ, оплаченный в последний момент,
    но ещё не замеченный (TronGrid лежал), не должен стать «истёкшим»."""
    if only:
        pending = [only] if only.status == "awaiting_payment" else []
    else:
        pending = db.query(Order).filter(Order.status == "awaiting_payment").all()
    if not pending:
        return
    paid = []
    if WALLET:
        to_ms = lambda dt: int((dt - datetime(1970, 1, 1)).total_seconds() * 1000)
        try:
            transfers = tron.fetch_incoming(WALLET, min(to_ms(o.created_at) for o in pending))
        except Exception as e:
            log.warning("trongrid failed: %s", e)
            return  # без данных о платежах ничего не истекаем
        used = {t for (t,) in db.query(Order.tx_id).filter(Order.tx_id.isnot(None))}
        for o in pending:
            if tx := tron.find_payment(transfers, WALLET, o.pay_amount, to_ms(o.created_at), used):
                o.status, o.tx_id, o.paid_at = "paid", tx, now()
                used.add(tx)
                paid.append(o)
    for o in pending:
        if o.status == "awaiting_payment" and now() - o.created_at > ORDER_TTL:
            o.status = "expired"
    db.commit()
    for o in paid:  # уведомляем только после фиксации, иначе при сбое коммита сообщение уже ушло
        tg.notify_admin(f"💰 Оплачен заказ #{o.id}: {o.links_count} ссылок, {o.pay_amount} USDT")
        if o.user.telegram_id:
            tg.send(o.user.telegram_id, f"Оплата заказа #{o.id} получена. Заказ передан в работу.")


# ── App ───────────────────────────────────────────────────────────────────────

DEMO = [("techpulse", "Technology"), ("cryptowave", "Crypto"), ("healthbeat", "Health"), ("travelnest", "Travel"),
        ("financehub", "Finance"), ("autodrive", "Auto"), ("homecraft", "Home"), ("gamezone", "Gaming"),
        ("sportarena", "Sport"), ("fashionist", "Fashion"), ("foodiehub", "Food"), ("edulearn", "Education")]


def bootstrap():
    Base.metadata.create_all(bind=engine)
    # create_all не добавляет колонки в существующие таблицы
    if "removed_at" not in {c["name"] for c in inspect(engine).get_columns("sites")}:
        with engine.begin() as c:
            c.execute(text("ALTER TABLE sites ADD COLUMN removed_at TIMESTAMP"))
    with SessionLocal() as db:
        if (email := os.getenv("ADMIN_EMAIL")) and (pwd := os.getenv("ADMIN_PASSWORD")):
            # только создаём: повышать уже зарегистрированного пользователя опасно — email никто не подтверждал
            if not db.query(User).filter(User.email == email.lower()).first():
                db.add(User(email=email.lower(), password_hash=hash_pw(pwd), is_admin=True))
        if os.getenv("SEED_DEMO") == "1" and not db.query(Site).first():
            rnd = random.Random(1)
            for i in range(60):
                name, cat = DEMO[i % len(DEMO)]
                db.add(Site(domain=f"{name}{i + 1}.com", dr=rnd.randint(5, 80), traffic=rnd.randint(100, 90000),
                            country=rnd.choice(["US", "DE", "UK", "FR", "ES", "IT", "PL", "NL"]),
                            language=rnd.choice(["en", "de", "fr", "es", "it"]), category=cat))
        db.commit()


def payment_tick():
    with SessionLocal() as db:
        check_payments(db)


async def payment_loop():
    while True:
        await asyncio.sleep(60)
        try:
            await asyncio.to_thread(payment_tick)
        except Exception as e:
            log.warning("payment loop: %s", e)


@asynccontextmanager
async def lifespan(_):
    bootstrap()
    if not WALLET:
        log.warning("USDT_TRC20_WALLET не задан — заказы нельзя будет оплатить")
    tg.start_bot_thread()
    task = asyncio.create_task(payment_loop())
    yield
    task.cancel()


app = FastAPI(title="Sitewide", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def private_api_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.middleware("http")
async def security_headers(request: Request, call_next):
    r = await call_next(request)
    r.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin"})
    return r


@app.get("/api/config")
def config():
    return {"price_per_link": float(PRICE), "price_auto": float(PRICE_AUTO), "min_links": MIN_LINKS, "min_total": float(MIN_TOTAL), "telegram_bot": os.getenv("TELEGRAM_BOT_NAME", ""),
            "wallet": WALLET}


@app.post("/api/auth/register")
def register(c: Creds, request: Request, db: Session = Depends(get_db)):
    rate_limit(f"reg:{client_ip(request)}", 5, 3600)
    if db.query(User).filter(User.email == c.email).first():
        raise HTTPException(400, "Этот email уже зарегистрирован")
    u = User(email=c.email, password_hash=hash_pw(c.password))
    db.add(u)
    try:
        db.commit()
    except IntegrityError:  # параллельная регистрация того же email
        raise HTTPException(400, "Этот email уже зарегистрирован")
    return make_token(u)


@app.post("/api/auth/login")
def login(c: Creds, request: Request, db: Session = Depends(get_db)):
    rate_limit(f"login:{client_ip(request)}", 10, 60)
    rate_limit(f"login:{c.email}", 10, 300)
    u = db.query(User).filter(User.email == c.email).first()
    if not u or not u.password_hash or not bcrypt.checkpw(c.password.encode(), u.password_hash.encode()):
        raise HTTPException(400, "Неверный email или пароль")
    return make_token(u)


@app.post("/api/auth/telegram")
def telegram_login(data: dict, request: Request, db: Session = Depends(get_db)):
    rate_limit(f"tg:{client_ip(request)}", 10, 60)
    if not tg.verify_login(data):
        raise HTTPException(400, "Не удалось подтвердить вход через Telegram")
    u = db.query(User).filter(User.telegram_id == str(data["id"])).first()
    if not u:
        u = User(telegram_id=str(data["id"]))
        db.add(u)
    u.telegram_username = data.get("username")
    try:
        db.commit()
    except IntegrityError:  # первый вход с двух вкладок одновременно
        db.rollback()
        u = db.query(User).filter(User.telegram_id == str(data["id"])).one()
    return make_token(u)


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return user_out(user)


def site_out(s: Site) -> dict:
    return {"id": s.id, "domain": s.domain, "dr": s.dr, "traffic": s.traffic, "country": s.country,
            "language": s.language, "category": s.category, "is_active": s.is_active,
            "removed_at": s.removed_at}


@app.get("/api/sites")
def sites(user: User = Depends(current_user), db: Session = Depends(get_db)):
    # shortcut: отдаём весь каталог, фильтрация на клиенте; при >20k сайтов перейти на серверную пагинацию
    return [site_out(s) for s in db.query(Site).filter(Site.is_active == True).order_by(Site.dr.desc())]


@app.post("/api/orders")
def create_order(data: OrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    items = build_items(data, db)
    if len(items) < MIN_LINKS:
        raise HTTPException(400, f"Минимальный заказ — {MIN_LINKS} ссылок")
    ids = {sid for _, _, sid in items}
    # весь список активных id: IN (...) на десятки тысяч id упирается в лимит параметров SQLite
    active = {sid for (sid,) in db.query(Site.id).filter(Site.is_active == True)}
    if ids - active:
        raise HTTPException(400, "Часть выбранных сайтов больше недоступна, обновите список")
    price = PRICE_AUTO if data.mode == "auto" else PRICE
    total = price * len(items)
    if total < MIN_TOTAL:
        raise HTTPException(400, f"Минимальная сумма заказа — ${MIN_TOTAL}")
    with ORDER_LOCK:
        if db.query(Order).filter(Order.user_id == user.id, Order.status == "awaiting_payment").count() >= MAX_OPEN_ORDERS:
            raise HTTPException(429, f"У вас уже {MAX_OPEN_ORDERS} неоплаченных заказов — оплатите или отмените их")
        o = Order(user_id=user.id, mode=data.mode, links_count=len(items), price_per_link=float(price),
                  total=total, pay_amount=unique_amount(db, total))
        db.add(o)
        db.flush()
        # executemany вместо ORM-объектов: на 500k позиций ORM тратит ~30 с и ~2 ГБ памяти
        db.execute(insert(OrderItem), [{"order_id": o.id, "group_no": n + 1, "site_id": sid, "acceptor": g.acceptor,
                                        "anchor": g.anchor, "date_from": g.date_from, "date_to": g.date_to}
                                       for n, g, sid in items])
        db.commit()
    tg.notify_admin(f"🆕 Новый заказ #{o.id}: {o.links_count} ссылок на ${total}, ждёт оплаты")
    return order_out(o)


def own_order(oid: int, user: User, db: Session) -> Order:
    o = db.query(Order).filter_by(id=oid, user_id=user.id).one_or_none()
    if not o:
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
        rate_limit(f"check:{user.id}", 6, 60)  # каждый вызов — запрос к TronGrid с общей квотой
        check_payments(db, o)
    return order_out(o)


@app.post("/api/orders/{oid}/cancel")
def cancel_order(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o = own_order(oid, user, db)
    with PAYMENT_LOCK:  # иначе отмена может перезаписать только что проставленное «оплачен»
        db.refresh(o)
        _check_payments(db, o)  # клиент мог уже заплатить, а фоновая проверка ещё не дошла
        if o.status != "awaiting_payment":
            raise HTTPException(400, "Отменить можно только неоплаченный заказ")
        o.status = "cancelled"
        db.commit()
    return order_out(o)


# ── Admin ─────────────────────────────────────────────────────────────────────

def require_admin_order(oid: int, db: Session) -> Order:
    order = db.get(Order, oid)
    if order is None:
        raise HTTPException(404, "Заказ не найден")
    return order


@app.get("/api/admin/orders/{oid}")
def admin_get_order(oid: int, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    return admin_order_out(require_admin_order(oid, db))


@app.get("/api/admin/orders")
def admin_orders(status: str = "", _: User = Depends(admin_user), db: Session = Depends(get_db)):
    q = db.query(Order).options(joinedload(Order.user)).order_by(Order.id.desc())
    if status:
        q = q.filter(Order.status == status)
    return [admin_order_out(o, False) for o in q.limit(500)]


class OrderPatch(BaseModel):
    status: str | None = None
    admin_note: str | None = None


@app.patch("/api/admin/orders/{oid}")
def admin_patch_order(oid: int, p: OrderPatch, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    o = require_admin_order(oid, db)
    notify = None
    with PAYMENT_LOCK:
        db.refresh(o)
        if p.status and p.status != o.status:
            if p.status not in STATUSES:
                raise HTTPException(400, "Неизвестный статус")
            # возврат в «ожидает оплаты» оживил бы старую сумму, которая уже может принадлежать другому заказу
            if p.status == "awaiting_payment":
                raise HTTPException(400, "Вернуть заказ в «Ожидает оплаты» нельзя — клиенту нужно оформить новый")
            if p.status == "paid" and not o.paid_at:
                o.paid_at = now()
            if o.user.telegram_id and p.status in ("in_progress", "done"):
                notify = f"Заказ #{o.id}: " + ("в работе" if p.status == "in_progress" else "выполнен, отчёт в личном кабинете")
            o.status = p.status
        if p.admin_note is not None:
            o.admin_note = p.admin_note
        db.commit()
    if notify:
        tg.send(o.user.telegram_id, notify)
    return admin_order_out(o)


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
        url = p.placed_url.strip()
        if url and not re.match(r"^https?://", url, re.I):  # ссылка уходит клиенту в href — javascript: не пускаем
            raise HTTPException(400, "Ссылка должна начинаться с http:// или https://")
        i.placed_url = url
    if p.domain:
        s = db.query(Site).filter(Site.domain == clean_domain(p.domain)).first()
        if not s:
            raise HTTPException(400, "Такого сайта нет в базе")
        i.site_id, i.status = s.id, "pending"
    db.commit()
    db.refresh(i)
    return admin_order_out(db.get(Order, i.order_id))


@app.get("/api/admin/orders/{oid}/csv")
def admin_order_csv(oid: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    o = require_admin_order(oid, db)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Донор", "Акцептор", "Анкор", "Дата с", "Дата по"])
    rows = (db.query(Site.domain, OrderItem.acceptor, OrderItem.anchor, OrderItem.date_from, OrderItem.date_to)
            .join(Site, Site.id == OrderItem.site_id)
            .filter(OrderItem.order_id == o.id, OrderItem.status != "unavailable").order_by(OrderItem.id))
    for row in rows:
        w.writerow([csv_safe(v or "") for v in row])
    return Response("﻿" + buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=order-{o.id}.csv"})


def csv_safe(v):
    """Анкор задаёт клиент: '=...' в Excel выполнится как формула, поэтому экранируем апострофом."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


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
    # весь каталог, а не IN (...): SQLite не принимает больше 32766 параметров, а список поставщика бывает больше
    existing = {s.domain: s for s in db.query(Site)}
    added = updated = 0
    for r in rows:
        s = existing.get(r["domain"])
        if not s:
            s = Site(domain=r["domain"])
            db.add(s)
            added += 1
        else:
            updated += 1
        s.is_active, s.removed_at = True, None
        for k in ("dr", "traffic", "country", "language", "category"):
            if r[k] is not None:
                setattr(s, k, r[k])
    db.commit()
    return {"added": added, "updated": updated}


@app.post("/api/admin/sites/remove")
def admin_remove(t: TextIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    domains = {r["domain"] for r in parse_sites(t.text)}
    # мягкое удаление: сайт пропадает из каталога, но остаётся в старых заказах; без IN (...) — см. admin_import
    n = 0
    for s in db.query(Site).filter(Site.is_active == True):
        if s.domain in domains:
            s.is_active, s.removed_at, n = False, now(), n + 1
    db.commit()
    return {"removed": n}


class SitePatch(BaseModel):
    is_active: bool | None = None
    domain: str | None = Field(None, max_length=255)
    dr: int | None = Field(None, ge=0, le=100)
    traffic: int | None = Field(None, ge=0)
    country: str | None = Field(None, max_length=64)
    language: str | None = Field(None, max_length=64)
    category: str | None = Field(None, max_length=128)


@app.patch("/api/admin/sites/{sid}")
def admin_patch_site(sid: int, p: SitePatch, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    s = db.get(Site, sid)
    if not s:
        raise HTTPException(404, "Сайт не найден")
    data = p.model_dump(exclude_none=True)
    if "domain" in data:
        d = clean_domain(data["domain"])
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", d):
            raise HTTPException(400, "Некорректный домен")
        if d != s.domain and db.query(Site).filter(Site.domain == d).first():
            raise HTTPException(400, "Такой домен уже есть в базе")
        data["domain"] = d
    if "is_active" in data:
        s.removed_at = None if data["is_active"] else (s.removed_at if not s.is_active else now())
    for k, v in data.items():
        setattr(s, k, v.strip() if isinstance(v, str) else v)
    db.commit()
    return site_out(s)


@app.get("/api/admin/users")
def admin_users(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    counts = dict(db.query(Order.user_id, func.count()).group_by(Order.user_id))
    return [{**user_out(u), "telegram_id": u.telegram_id, "created_at": u.created_at, "orders": counts.get(u.id, 0)}
            for u in db.query(User).order_by(User.id.desc())]


class UserIn(Creds):
    is_admin: bool = False


class UserPatch(BaseModel):
    email: str | None = Field(None, max_length=255)
    password: str | None = Field(None, min_length=8, max_length=128)
    is_admin: bool | None = None
    _email = field_validator("email")(norm_email)


@app.post("/api/admin/users")
def admin_create_user(p: UserIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == p.email).first():
        raise HTTPException(400, "Этот email уже зарегистрирован")
    u = User(email=p.email, password_hash=hash_pw(p.password), is_admin=p.is_admin)
    db.add(u)
    db.commit()
    return user_out(u)


@app.patch("/api/admin/users/{uid}")
def admin_patch_user(uid: int, p: UserPatch, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "Пользователь не найден")
    if p.email and p.email != u.email:
        if db.query(User).filter(User.email == p.email).first():
            raise HTTPException(400, "Этот email уже зарегистрирован")
        u.email = p.email
    if p.password:
        u.password_hash = hash_pw(p.password)
    if p.is_admin is not None:
        if u.id == admin.id and not p.is_admin:
            raise HTTPException(400, "Нельзя снять права администратора с себя")
        u.is_admin = p.is_admin
    db.commit()
    return user_out(u)


@app.delete("/api/admin/users/{uid}")
def admin_delete_user(uid: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "Пользователь не найден")
    if u.id == admin.id:
        raise HTTPException(400, "Нельзя удалить свою учётку")
    # заказы — финансовая история, поэтому не удаляем их вместе с учёткой
    if db.query(Order).filter(Order.user_id == u.id).first():
        raise HTTPException(400, "У пользователя есть заказы — удалить нельзя")
    db.delete(u)
    db.commit()
    return {"ok": True}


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
