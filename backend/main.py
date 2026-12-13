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
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import bcrypt
import secrets
import authentication as auth
from authentication import current_user, admin_user, user_out
from migrate import migrate
from fastapi import Query, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from typing import Annotated

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, insert, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, object_session

import planning
import shopping
import cabinet
import fulfillment
import sheets
import worker
from jobs import admin_notice, order_notice, enqueue
from db import Cart, Offer, Supplier
import tg
import tron
from db import (
    IncomingReceipt,
    Submission,
    audit,
    Challenge,
    Order,
    OrderItem,
    SessionLocal,
    Site,
    User,
    engine,
    get_db,
    now,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("app")
# httpx пишет URL запросов в INFO, а в URL Telegram API лежит токен бота
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

SECRET_KEY = os.getenv("SECRET_KEY", "")
if len(SECRET_KEY) < 16 or "change-me" in SECRET_KEY:
    raise RuntimeError("Задайте SECRET_KEY в .env (случайная строка от 16 символов)")
DEMO_LOCAL = False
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
ORDER_LOCK = threading.Lock()  # оформление локального заказа
PAYMENT_LOCK = threading.Lock()  # заявки и решения в конфигурации с одним воркером
_hits: dict[str, deque] = defaultdict(deque)


_rate_lock = threading.Lock()


def rate_limit(key: str, limit: int, per: int) -> None:
    with _rate_lock:
        _consume_limit(key, limit, per)


def _consume_limit(key, limit, per):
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
    exclude: bool = False
    filters: dict = {}
    quantities: dict[str, Annotated[int, Field(strict=True, ge=1, le=MAX_ITEMS)]] = {}
    site_ids: list[SiteId] = Field([], max_length=20_000)
    count: int = Field(1, ge=1, le=100_000)  # только для авто-подбора

    @field_validator("acceptor")
    @classmethod
    def url(cls, v):
        return planning.normalize_url(v)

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
    quantities: dict[str, Annotated[int, Field(strict=True, ge=1, le=MAX_ITEMS)]] = {}
    site_ids: list[SiteId] = Field([], max_length=20_000)

    @model_validator(mode="after")
    def cap(self):  # до build_items: авто-подбор 200 × 100k иначе успел бы набрать 20 млн позиций
        n = (
            sum(self.quantities.get(str(sid), 1) for sid in self.site_ids)
            if self.mode == "sites"
            else sum(
                g.count if self.mode == "auto" else sum(g.quantities.get(str(sid), 1) for sid in g.site_ids)
                for g in self.groups
            )
        )
        if n > MAX_ITEMS:
            raise ValueError(f"Не больше {MAX_ITEMS} ссылок в одном заказе")
        return self


def build_items(
    data: OrderIn, db: Session, uid: int, seed: int, distribution=None
) -> list[tuple[int, Group, int]]:
    """(номер группы, группа, site_id). В режиме sites доноры распределяются по акцепторам по кругу,
    в режиме auto для каждого акцептора берётся count случайных разных активных сайтов."""
    if data.mode == "auto":
        return planning.auto_sites(db, data.groups, uid, PRICE_AUTO, seed)
    from selections import placements

    content = {
        "mode": data.mode,
        "siteIds": data.site_ids,
        "quantities": data.quantities,
        "distribution": distribution or {},
        "groups": [{"siteIds": g.site_ids, "quantities": g.quantities} for g in data.groups],
    }
    result = [(i, data.groups[i], sid) for i, sid in placements(content)]
    if len({i for i, _, _ in result}) < len(data.groups):
        raise HTTPException(400, "Выберите хотя бы одно размещение для каждой группы")
    return result


def order_out(o: Order, full=True) -> dict:
    d = {
        "id": o.id,
        "status": o.status,
        "mode": o.mode,
        "links_count": o.links_count,
        "price_per_link": str(o.unit_price if o.unit_price is not None else o.price_per_link),
        "total": str(o.total),
        "pay_amount": f"{o.pay_amount:.3f}",
        "tx_id": o.tx_id,
        "paid_at": o.paid_at,
        "created_at": o.created_at,
        "expires_at": o.created_at + ORDER_TTL,
        "wallet": o.wallet,
        "network": o.network,
        "client_comment": o.client_comment,
    }
    if full:
        db = object_session(o)
        q = db.query(OrderItem).filter(OrderItem.order_id == o.id)
        if o.status == "payment_review":
            claim = db.query(Submission).filter_by(order_id=o.id, active=True).one_or_none()
            if claim:
                if claim.result in ("not_configured", "unavailable", "unconfirmed"):
                    hint = "Хэш получен. Ожидается техническая проверка."
                elif claim.result == "verified":
                    hint = "Хэш получен. Заявка ожидает ручного подтверждения."
                else:
                    hint = "Проверьте хэш, сумму и реквизиты. Можно отправить исправленный хэш или обратиться в поддержку."
                d["payment_message"] = hint
        batches = (
            db.query(fulfillment.Batch.synced_at, fulfillment.Batch.sheet_state)
            .filter_by(order_id=o.id)
            .all()
        )
        d["progress_updated"] = max((ts for ts, _ in batches if ts), default=None)
        d["progress_delayed"] = any(state not in {"queued", "ready"} for _, state in batches)
        d["placed"] = q.filter(OrderItem.status == "placed").count()
        d["items"] = [
            {
                "id": i.id,
                "group_no": i.group_no,
                "domain": i.client_domain or i.site.domain,
                "acceptor": i.acceptor,
                "anchor": i.anchor,
                "date_from": i.date_from,
                "date_to": i.date_to,
                "original_domain": i.original_domain,
                "replaced_at": i.replaced_at,
                "scheduled_date": i.scheduled_date,
                "status": i.status,
                "placed_url": i.placed_url,
            }
            for i in q.options(joinedload(OrderItem.site)).order_by(OrderItem.id).limit(ITEMS_SHOWN)
        ]
    return d


def admin_order_out(o: Order, full=True) -> dict:
    username = o.user.telegram_username or ""
    valid = re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{3,31}", username)
    contact = (
        "@" + username
        if valid
        else (
            f"{o.user.display_name or 'Telegram'} · {o.user.telegram_id}"
            if o.user.telegram_id
            else f"Клиент #{o.user_id}"
        )
    )
    data = {
        **order_out(o, full),
        "user": contact,
        "user_url": "https://t.me/" + username if valid else None,
        "admin_note": o.admin_note,
    }
    if full:
        db = object_session(o)
        from db import Assignment

        assignments = {
            a.item_id: a
            for a in db.query(Assignment).join(OrderItem).filter(OrderItem.order_id == o.id).all()
        }
        for item in data["items"]:
            a = assignments.get(item["id"])
            if a:
                item.update(assigned=True, cost=a.cost, disputed=a.disputed, observed=a.observed)
        data["submissions"] = [
            {
                "hash": c.tx_hash,
                "result": c.result,
                "active": c.active,
                "credited": bool(db.get(IncomingReceipt, c.tx_hash)),
                "conflict": has_conflict(db, c),
            }
            for c in db.query(Submission).filter_by(order_id=o.id)
        ]
    return data


def has_conflict(db, claim):
    return (
        db.query(Submission)
        .filter(
            Submission.tx_hash == claim.tx_hash,
            Submission.order_id != claim.order_id,
            Submission.active.is_(True),
        )
        .first()
        is not None
    )


# ── App ───────────────────────────────────────────────────────────────────────

DEMO = [
    ("techpulse", "Technology"),
    ("cryptowave", "Crypto"),
    ("healthbeat", "Health"),
    ("travelnest", "Travel"),
    ("financehub", "Finance"),
    ("autodrive", "Auto"),
    ("homecraft", "Home"),
    ("gamezone", "Gaming"),
    ("sportarena", "Sport"),
    ("fashionist", "Fashion"),
    ("foodiehub", "Food"),
    ("edulearn", "Education"),
]


def bootstrap():
    auth.validate_config()
    for amount in (PRICE, PRICE_AUTO, MIN_TOTAL):
        if not amount.is_finite() or amount < 0 or amount != amount.quantize(Decimal(".01")):
            raise RuntimeError("Укажите неотрицательные тарифы в USD с точностью до цента")
    migrate(engine)
    with SessionLocal() as db:
        if (
            auth.LOCAL
            and os.getenv("DEV_ADMIN_LOGIN") == "1"
            and (email := os.getenv("ADMIN_EMAIL"))
            and (pwd := os.getenv("ADMIN_PASSWORD"))
        ):
            # только создаём: повышать уже зарегистрированного пользователя опасно — email никто не подтверждал
            if not db.query(User).filter(User.email == email.lower()).first():
                db.add(User(email=email.lower(), password_hash=hash_pw(pwd), is_admin=True))
        if os.getenv("SEED_DEMO") == "1" and not db.query(Site).first():
            fixture = Supplier(name="Демо-поставщик")
            db.add(fixture)
            db.flush()
            rnd = random.Random(1)
            for i in range(60):
                name, cat = DEMO[i % len(DEMO)]
                site = Site(
                    domain=f"{name}{i + 1}.com",
                    dr=rnd.randint(5, 80),
                    traffic=rnd.randint(100, 90000),
                    country=rnd.choice(["US", "DE", "UK", "FR", "ES", "IT", "PL", "NL"]),
                    language=rnd.choice(["en", "de", "fr", "es", "it"]),
                    category=cat,
                )
                db.add(site)
                db.flush()
                db.add(Offer(site_id=site.id, supplier_id=fixture.id, price=Decimal("5")))
        db.commit()


@asynccontextmanager
async def lifespan(_):
    bootstrap()
    if not WALLET:
        log.warning("USDT_TRC20_WALLET не задан — заказы нельзя будет оплатить")
    tg.stopping.clear()
    tg.start_bot_thread()
    task = asyncio.create_task(worker.run())
    try:
        yield
    finally:
        tg.stopping.set()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        if tg._worker:
            await asyncio.to_thread(tg._worker.join, 8)


app = FastAPI(title="Sitewide", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def private_api_responses(request: Request, call_next):
    if (
        request.url.path.startswith("/api/")
        and request.method not in {"GET", "HEAD", "OPTIONS"}
        and not auth.csrf_valid(request)
    ):
        return JSONResponse(
            {"detail": "Обновите страницу для подтверждения запроса"},
            status_code=403,
            headers={"Cache-Control": "no-store"},
        )
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.middleware("http")
async def security_headers(request: Request, call_next):
    r = await call_next(request)
    r.headers.update(
        {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin"}
    )
    return r


@app.get("/api/config")
def config(request: Request, response: Response):
    return {
        "price_per_link": float(PRICE),
        "price_auto": float(PRICE_AUTO),
        "min_links": MIN_LINKS,
        "min_total": float(MIN_TOTAL),
        "demo": DEMO_LOCAL,
        "support_url": tg.support_url(),
        "telegram_bot": os.getenv("TELEGRAM_BOT_NAME", ""),
        "csrf": auth.browser_token(request, response),
        "telegram_ready": bool(tg.token() and os.getenv("TELEGRAM_BOT_NAME")),
        "dev_admin": auth.LOCAL and os.getenv("DEV_ADMIN_LOGIN") == "1",
    }


@app.post("/api/auth/register")
def register(c: Creds, request: Request, response: Response, db: Session = Depends(get_db)):
    if not auth.LOCAL or os.getenv("ENABLE_EMAIL_LOGIN") != "1":
        raise HTTPException(404)
    rate_limit(f"reg:{client_ip(request)}", 5, 3600)
    if db.query(User).filter(User.email == c.email).first():
        raise HTTPException(400, "Этот email уже зарегистрирован")
    u = User(email=c.email, password_hash=hash_pw(c.password))
    db.add(u)
    try:
        db.commit()
    except IntegrityError:  # параллельная регистрация того же email
        raise HTTPException(400, "Этот email уже зарегистрирован")
    return auth.issue(db, u, request, response)


@app.post("/api/auth/login")
def login(c: Creds, request: Request, response: Response, db: Session = Depends(get_db)):
    dev_admin = (
        auth.LOCAL
        and os.getenv("DEV_ADMIN_LOGIN") == "1"
        and c.email == os.getenv("ADMIN_EMAIL", "").lower()
    )
    if not auth.LOCAL or (not dev_admin and os.getenv("ENABLE_EMAIL_LOGIN") != "1"):
        raise HTTPException(404)
    rate_limit(f"login:{client_ip(request)}", 10, 60)
    rate_limit(f"login:{c.email}", 10, 300)
    u = db.query(User).filter(User.email == c.email).first()
    if (
        not u
        or u.telegram_id
        or (dev_admin and not auth.is_admin(u))
        or not u.password_hash
        or not bcrypt.checkpw(c.password.encode(), u.password_hash.encode())
    ):
        raise HTTPException(400, "Неверный email или пароль")
    return auth.issue(db, u, request, response)


@app.post("/api/auth/challenge")
def start_challenge(request: Request, response: Response, db: Session = Depends(get_db)):
    name = os.getenv("TELEGRAM_BOT_NAME")
    if not name or not tg.token():
        raise HTTPException(503, "Telegram-бот не настроен")
    rate_limit(f"challenge:{client_ip(request)}", 10, 300)
    old = auth.digest(request.cookies.get(auth.BROWSER, ""))
    db.query(Challenge).filter((Challenge.browser_hash == old) | (Challenge.expires_at <= now())).delete()
    token, browser = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
    db.add(
        Challenge(
            token_hash=auth.digest(token),
            browser_hash=auth.digest(browser),
            expires_at=now() + timedelta(minutes=5),
            state="new",
        )
    )
    auth.revoke(db, request)
    db.commit()
    response.delete_cookie(auth.SESSION)
    auth.cookie(response, auth.BROWSER, browser, 600)
    return {"link": f"https://t.me/{name}?start={token}", "csrf": auth.csrf(browser)}


@app.post("/api/auth/challenge/poll")
def poll_challenge(request: Request, response: Response, db: Session = Depends(get_db)):
    key = auth.digest(request.cookies.get(auth.BROWSER, ""))
    rate_limit(f"poll:{client_ip(request)}", 180, 60)
    challenge = db.query(Challenge).filter_by(browser_hash=key).one_or_none()
    if not challenge or challenge.expires_at <= now() or challenge.state == "used":
        raise HTTPException(410, "Запрос входа истёк")
    if challenge.state != "confirmed":
        return {"state": "waiting"}
    changed = db.execute(
        update(Challenge)
        .where(Challenge.browser_hash == key, Challenge.state == "confirmed", Challenge.expires_at > now())
        .values(state="used")
    ).rowcount
    if not changed:
        raise HTTPException(410, "Запрос входа уже использован")
    uid = challenge.telegram_id
    user = db.query(User).filter_by(telegram_id=uid).first()
    if not user:
        try:
            with db.begin_nested():
                user = User(telegram_id=uid)
                db.add(user)
                db.flush()
        except IntegrityError:
            user = db.query(User).filter_by(telegram_id=uid).one()
    user.telegram_username, user.display_name = challenge.username, challenge.display_name
    user.is_admin = uid == os.getenv("ADMIN_TG_USER_ID")
    enqueue(db, f"avatar:{user.id}:{now().date()}", "avatar", {"uid": user.id})
    return auth.issue(db, user, request, response)


@app.post("/api/auth/challenge/cancel")
def cancel_challenge(request: Request, db: Session = Depends(get_db)):
    db.query(Challenge).filter_by(browser_hash=auth.digest(request.cookies.get(auth.BROWSER, ""))).delete()
    db.commit()
    return {"ok": True}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    auth.revoke(db, request)
    db.commit()
    response.delete_cookie(auth.SESSION)
    response.delete_cookie(auth.BROWSER)
    return {"ok": True}


class Theme(BaseModel):
    theme: str = Field(pattern="^(dark|light)$")


@app.patch("/api/me/theme")
def theme(p: Theme, user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.theme = p.theme
    db.commit()
    return user_out(user)


@app.get("/api/me/avatar")
def avatar(user: User = Depends(current_user)):
    import base64

    if not user.avatar_data:
        raise HTTPException(404)
    return Response(base64.b64decode(user.avatar_data), media_type="image/jpeg")


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return user_out(user)


def site_out(s: Site) -> dict:
    return {
        "id": s.id,
        "domain": s.domain,
        "dr": s.dr,
        "traffic": s.traffic,
        "country": s.country,
        "language": s.language,
        "category": s.category,
        "is_active": s.is_active,
        "removed_at": s.removed_at,
    }


app.include_router(shopping.router)
app.include_router(cabinet.router)
app.include_router(fulfillment.router)
app.include_router(sheets.router)


class Checkout(BaseModel):
    version: int = Field(ge=0)


@app.post("/api/orders")
def checkout(p: Checkout, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rate_limit(f"checkout:{user.id}", 60, 60)
    with ORDER_LOCK:
        existing = db.query(Order).filter_by(user_id=user.id, cart_version=p.version).first()
        if existing:
            return order_out(existing)
        cart = shopping.ensure_cart(db, user.id)
        if cart.version != p.version:
            shopping.conflict(cart)
        data = cart.content
        if not data:
            raise HTTPException(400, "Корзина пуста")
        from pydantic import ValidationError

        try:
            order = OrderIn(
                mode=data["mode"],
                site_ids=data["siteIds"],
                quantities=data.get("quantities", {}),
                groups=[
                    Group(
                        **{k: g[k] for k in ("acceptor", "anchor", "exclude", "filters")},
                        count=g["count"] if data["mode"] == "auto" else 1,
                        site_ids=g["siteIds"],
                        quantities=g.get("quantities", {}),
                        date_from=g["date_from"] if g["useDates"] else None,
                        date_to=(g["date_to"] or g["date_from"]) if g["useDates"] else None,
                    )
                    for g in data["groups"]
                ],
            )
        except ValidationError as e:
            raise HTTPException(422, e.errors()[0]["msg"])
        changed = db.execute(
            update(Cart)
            .where(Cart.user_id == user.id, Cart.version == p.version)
            .values(content={}, version=p.version + 1, updated_at=now())
        ).rowcount
        if not changed:
            db.rollback()
            shopping.conflict(db.get(Cart, user.id))
        return create_order(order, user, db, p.version, data["groups"], data.get("distribution"))


def create_order(data, user, db, version, groups, distribution=None):
    seed = secrets.randbits(48)
    items = build_items(data, db, user.id, seed, distribution)
    excluded = {
        i: planning.exclude_ids(db, user.id, g.acceptor) for i, g in enumerate(data.groups) if g.exclude
    }
    if any(sid in excluded.get(i, ()) for i, _, sid in items):
        raise HTTPException(400, "Для акцептора выбран ранее купленный донор")
    if len(items) < MIN_LINKS:
        raise HTTPException(400, f"Минимальный заказ — {MIN_LINKS} ссылок")
    ids = {sid for _, _, sid in items}
    # весь список активных id: IN (...) на десятки тысяч id упирается в лимит параметров SQLite
    active = {sid for sid, in planning.catalog(db, {}).with_entities(Site.id)}
    if ids - active:
        raise HTTPException(400, "Часть выбранных сайтов больше недоступна, обновите список")
    price = PRICE_AUTO if data.mode == "auto" else PRICE
    total = price * len(items)
    if total < MIN_TOTAL:
        raise HTTPException(400, f"Минимальная сумма заказа — ${MIN_TOTAL}")
    db.query(Order).filter(
        Order.user_id == user.id, Order.status == "awaiting_payment", Order.created_at < now() - ORDER_TTL
    ).update({"status": "expired"})
    if (
        db.query(Order).filter(Order.user_id == user.id, Order.status == "awaiting_payment").count()
        >= MAX_OPEN_ORDERS
    ):
        raise HTTPException(
            429,
            f"У вас уже {MAX_OPEN_ORDERS} открытых счетов. Оплатите счёт или дождитесь истечения его срока",
        )
    o = Order(
        user_id=user.id,
        mode=data.mode,
        links_count=len(items),
        unit_price=price,
        price_per_link=price,
        auto_seed=str(seed) if data.mode == "auto" else None,
        parameters=groups,
        discount=0,
        cart_version=version,
        total=total,
        pay_amount=total,
        wallet=WALLET or None,
        network="TRC20",
        contract=tron.USDT_CONTRACT,
    )
    db.add(o)
    db.flush()
    # executemany вместо ORM-объектов: на 500k позиций ORM тратит ~30 с и ~2 ГБ памяти
    from collections import Counter

    counts = Counter(i for i, _, _ in items)
    dates = {}
    for i, g in enumerate(groups):
        plan = g.get("days") or planning.schedule(g, counts[i])
        dates[i] = iter(
            [date.fromisoformat(d) if d != "tomorrow" else None for d, n in plan.items() for _ in range(n)]
        )
    domains = dict(db.query(Site.id, Site.domain).all())
    costs = dict(
        planning.offers(db).with_entities(Offer.site_id, func.min(Offer.price)).group_by(Offer.site_id)
    )
    db.execute(
        insert(OrderItem),
        [
            {
                "order_id": o.id,
                "group_no": n + 1,
                "quoted_cost": costs[sid],
                "original_domain": domains[sid],
                "client_domain": domains[sid],
                "site_id": sid,
                "acceptor": g.acceptor,
                "scheduled_date": next(dates[n]),
                "anchor": g.anchor,
                "date_from": g.date_from,
                "date_to": g.date_to,
            }
            for n, g, sid in items
        ],
    )
    admin_notice(db, f"Новый заказ #{o.id}, ожидает оплаты", "new:" + str(o.id))
    db.commit()
    return order_out(o)


def own_order(oid: int, user: User, db: Session) -> Order:
    o = db.query(Order).filter_by(id=oid, user_id=user.id).one_or_none()
    if not o:
        raise HTTPException(404, "Заказ не найден")
    return o


@app.get("/api/orders")
def my_orders(
    search: str = "",
    status: str = "",
    day: str = "",
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Order).filter_by(user_id=user.id)
    if status:
        q = q.filter_by(status=status)
    if day:
        try:
            d = date.fromisoformat(day)
        except ValueError:
            raise HTTPException(422, "Проверьте дату")
        q = q.filter(Order.created_at >= d, Order.created_at < d + timedelta(days=1))
    if search:
        if search.lstrip("#").isdigit() and len(search) < 12:
            q = q.filter_by(id=int(search.lstrip("#")))
        else:
            q = q.filter(Order.items.any(OrderItem.acceptor.contains(search, autoescape=True)))
    return [order_out(o, False) for o in q.order_by(Order.id.desc())]


@app.get("/api/orders/{oid}")
def get_order(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return order_out(own_order(oid, user, db))


class PaymentHash(BaseModel):
    tx_hash: str = Field(max_length=128)

    @field_validator("tx_hash")
    @classmethod
    def normalize(cls, value):
        value = value.strip().lower()
        if not re.fullmatch("[a-f0-9]{64}", value):
            raise ValueError("Хэш должен содержать 64 шестнадцатеричных символа")
        return value


@app.post("/api/orders/{oid}/payment")
def submit_payment(
    oid: int, data: PaymentHash, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    rate_limit(f"pay:{user.id}", 12, 60)
    with PAYMENT_LOCK:
        order = own_order(oid, user, db)
        if order.status not in {"awaiting_payment", "payment_review"}:
            raise HTTPException(409, "Счёт закрыт")
        if order.status == "awaiting_payment" and order.created_at + ORDER_TTL < now():
            order.status = "expired"
            db.commit()
            raise HTTPException(409, "Срок счёта истёк")
        claim = db.get(Submission, (oid, data.tx_hash))
        if claim and claim.active:
            return order_out(order)
        db.query(Submission).filter_by(order_id=oid, active=True).update({"active": False})
        if not claim:
            claim = Submission(order_id=oid, tx_hash=data.tx_hash)
            db.add(claim)
        claim.active = True
        claim.result = tron.verify(data.tx_hash, order)
        claim.checked_at = now()
        order.status = "payment_review"
        audit(db, user.id, "payment.submitted", oid, claim.result)
        db.flush()
        conflict = has_conflict(db, claim)
        admin_notice(db, f"Проверка оплаты заказа #{oid}: " + ("конфликт" if conflict else claim.result))
        db.commit()
    return order_out(order)


@app.post("/api/admin/orders/{oid}/payment/{action}")
def review_payment(
    oid: int,
    action: str,
    data: PaymentHash,
    user: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    with PAYMENT_LOCK:
        order = require_admin_order(oid, db)
        if action == "confirm" and order.tx_id == data.tx_hash and order.paid_at:
            return admin_order_out(order)
        claim = db.get(Submission, (oid, data.tx_hash))
        if not claim or not claim.active or order.status != "payment_review":
            raise HTTPException(409, "Заявка больше не актуальна")
        if action == "reject":
            claim.active = False
            order.status = "awaiting_payment"
        elif action in {"verify", "confirm"}:
            claim.result = tron.verify(claim.tx_hash, order)
            claim.checked_at = now()
            audit(db, user.id, "payment.verify", oid, claim.result)
            if action == "confirm":
                used = db.get(IncomingReceipt, claim.tx_hash)
                if claim.result != "verified" or has_conflict(db, claim) or used:
                    db.commit()
                    raise HTTPException(409, "Проверьте технический результат и конфликт заявок")
                db.add(IncomingReceipt(tx_hash=claim.tx_hash, order_id=oid))
                order.status, order.paid_at, order.tx_id = "paid", now(), claim.tx_hash
                set_payment_dates(db, order)
                order_notice(db, order, f"Оплата заказа #{oid} подтверждена.")
        else:
            raise HTTPException(404)
        audit(db, user.id, "payment." + action, oid)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "Платёж уже зачтён")
    return admin_order_out(order)


def set_payment_dates(db, order):
    from zoneinfo import ZoneInfo
    from datetime import timezone

    day = (
        order.paid_at.replace(tzinfo=timezone.utc)
        .astimezone(ZoneInfo(os.getenv("BUSINESS_TZ", "Europe/Moscow")))
        .date()
    )
    available = planning.offers(db).with_entities(Offer.site_id)
    if (
        db.query(OrderItem.id)
        .filter(OrderItem.order_id == order.id, ~OrderItem.site_id.in_(available))
        .first()
    ):
        admin_notice(db, f"В заказе #{order.id} есть позиции без действующего предложения.")
    if (
        db.query(OrderItem.id)
        .filter(OrderItem.order_id == order.id, OrderItem.scheduled_date < day)
        .first()
    ):
        admin_notice(db, f"Проверьте прошедшие даты размещений заказа #{order.id}.")
    db.query(OrderItem).filter_by(order_id=order.id, date_from=None, scheduled_date=None).update(
        {"scheduled_date": day + timedelta(days=1)}
    )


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
    return [admin_order_out(o, False) for o in q]


@app.get("/api/admin/order-list")
def order_list(
    status: str = "",
    page: int = Query(1, ge=1),
    _: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    counts = dict(db.query(Order.status, func.count(Order.id)).group_by(Order.status).all())
    q = db.query(Order).options(joinedload(Order.user))
    if status:
        q = q.filter(Order.status == status)
    return {
        "counts": counts,
        "total": q.count(),
        "items": [
            admin_order_out(o, False) for o in q.order_by(Order.id.desc()).offset((page - 1) * 50).limit(50)
        ],
    }


@app.get("/api/admin/review-queue")
def payment_queue(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Submission, Order)
        .join(Order, Order.id == Submission.order_id)
        .filter(Order.status == "payment_review", Submission.active.is_(True))
        .order_by(Order.id)
    )
    return [
        {
            **admin_order_out(o, False),
            "contract": o.contract,
            "submissions": [
                {
                    "hash": c.tx_hash,
                    "result": c.result,
                    "active": True,
                    "conflict": has_conflict(db, c),
                    "credited": bool(db.get(IncomingReceipt, c.tx_hash)),
                }
            ],
        }
        for c, o in rows
    ]


class OrderPatch(BaseModel):
    status: str | None = None
    admin_note: str | None = None
    client_comment: str | None = Field(None, max_length=4000)


@app.patch("/api/admin/orders/{oid}")
def admin_patch_order(
    oid: int, p: OrderPatch, admin: User = Depends(admin_user), db: Session = Depends(get_db)
):
    o = require_admin_order(oid, db)
    notify = None
    with PAYMENT_LOCK:
        db.refresh(o)
        if p.status and p.status != o.status:
            if p.status not in {"paid", "in_progress", "done"} or not o.paid_at:
                raise HTTPException(400, "Для изменения статуса требуется подтверждённая оплата")
            audit(db, admin.id, "order.status", oid, p.status)
            if o.user.telegram_id and p.status in ("in_progress", "done"):
                notify = f"Заказ #{o.id}: " + (
                    "в работе" if p.status == "in_progress" else "выполнен, отчёт в личном кабинете"
                )
            o.status = p.status
        if p.client_comment is not None:
            o.client_comment = p.client_comment
        if p.admin_note is not None:
            o.admin_note = p.admin_note
        if notify:
            order_notice(db, o, notify)
        db.commit()
    return admin_order_out(o)


class ItemPatch(BaseModel):
    status: str | None = None
    placed_url: str | None = None
    domain: str | None = None
    scheduled_date: date | None = None
    confirm_file_change: bool = False
    cost: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=4)


@app.patch("/api/admin/items/{iid}")
def admin_patch_item(
    iid: int, p: ItemPatch, admin: User = Depends(admin_user), db: Session = Depends(get_db)
):
    i = db.get(OrderItem, iid)
    if not i:
        raise HTTPException(404, "Позиция не найдена")
    from db import Assignment

    assignment = db.get(Assignment, i.id)
    if p.scheduled_date:
        if assignment:
            if not p.confirm_file_change:
                raise HTTPException(409, "Подтвердите изменение даты в таблице поставщика")
            if not db.get(fulfillment.Batch, assignment.batch_id).initialized:
                raise HTTPException(409, "Дождитесь подготовки таблицы")
            enqueue(
                db,
                "date:" + secrets.token_urlsafe(16),
                "date",
                {
                    "batch": assignment.batch_id,
                    "key": assignment.row_key,
                    "before": str(i.scheduled_date),
                    "after": str(p.scheduled_date),
                    "actor": admin.id,
                },
            )
            audit(db, admin.id, "item.date.request", i.id, str(p.scheduled_date))
        else:
            audit(db, admin.id, "item.date", i.id, str([i.scheduled_date, p.scheduled_date]))
            i.scheduled_date = p.scheduled_date
    if p.cost is not None:
        if not assignment:
            raise HTTPException(409, "Назначение ещё не утверждено")
        audit(db, admin.id, "assignment.cost", i.id, str([assignment.cost, p.cost]))
        assignment.cost = p.cost
    if p.status:
        if p.status not in ITEM_STATUSES:
            raise HTTPException(400, "Неизвестный статус")
        audit(db, admin.id, "item.status", i.id, p.status)
        i.status = p.status
        if p.status == "unavailable":
            if assignment:
                batch = db.get(fulfillment.Batch, assignment.batch_id)
                offer = db.get(Offer, (batch.supplier_id, i.site_id))
                if offer:
                    offer.active = False
                candidates = fulfillment.alternatives(i.id, "", db)["options"]
                alt = (
                    f"Вариант #{candidates[0]['supplier_id']}, {candidates[0]['price']} USDT"
                    if candidates
                    else "Нужна ручная замена донора"
                )
                admin_notice(db, f"Заказ #{i.order_id}, позиция {i.id} недоступна. {alt}")
            else:
                admin_notice(db, f"Недоступна позиция {i.id} заказа #{i.order_id}")
    if p.placed_url is not None:
        url = p.placed_url.strip()
        if url and not re.match(
            r"^https?://", url, re.I
        ):  # ссылка уходит клиенту в href — javascript: не пускаем
            raise HTTPException(400, "Ссылка должна начинаться с http:// или https://")
        i.placed_url = url
    if p.domain:
        domain = clean_domain(p.domain)
        if len(domain) > 255 or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z0-9-]+", domain
        ):
            raise HTTPException(422, "Проверьте домен донора")
        site = db.query(Site).filter_by(domain=domain).first()
        observed = assignment and assignment.observed and assignment.observed[0] == domain
        if not site and not observed:
            raise HTTPException(400, "Такого сайта нет в предложениях или наблюдаемой строке")
        if (i.client_domain or i.site.domain) != domain:
            if assignment and not p.confirm_file_change:
                raise HTTPException(409, "Подтвердите согласованную замену донора")
            if assignment and not observed:
                raise HTTPException(
                    409, "Для другого донора переназначьте позицию или согласуйте изменение строки таблицы"
                )
            audit(db, admin.id, "item.replacement", i.id, str([i.client_domain or i.site.domain, domain]))
            i.original_domain = i.original_domain or i.client_domain or i.site.domain
            i.replaced_at = now()
            if site:
                i.site_id = site.id
            i.client_domain, i.status, i.placed_url = domain, "pending", ""
            if assignment:
                assignment.approved_domain = domain
                assignment.disputed = True
                from db import Job

                j = db.get(Job, "sync:" + assignment.batch_id)
                if j and j.state != "running":
                    j.due = now()
    db.commit()
    db.refresh(i)
    return admin_order_out(db.get(Order, i.order_id))


@app.get("/api/admin/orders/{oid}/csv")
def admin_order_csv(oid: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    o = require_admin_order(oid, db)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Донор", "Акцептор", "Анкор", "Дата с", "Дата по"])
    rows = (
        db.query(
            func.coalesce(OrderItem.client_domain, Site.domain),
            OrderItem.acceptor,
            OrderItem.anchor,
            OrderItem.date_from,
            OrderItem.date_to,
        )
        .join(Site, Site.id == OrderItem.site_id)
        .filter(OrderItem.order_id == o.id, OrderItem.status != "unavailable")
        .order_by(OrderItem.id)
    )
    for row in rows:
        w.writerow([csv_safe(v or "") for v in row])
    return Response(
        "﻿" + buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=order-{o.id}.csv"},
    )


def csv_safe(v):
    """Анкор задаёт клиент: '=...' в Excel выполнится как формула, поэтому экранируем апострофом."""
    return (
        "'" + v
        if isinstance(v, str)
        and (v.lstrip().startswith(("=", "+", "-", "@")) or v.startswith(("\t", "\r", "\n")))
        else v
    )


def clean_domain(v: str) -> str:
    v = re.sub(r"^https?://", "", v.strip().lower()).split("/")[0]
    return v.removeprefix("www.")


def parse_sites(text: str) -> list[dict]:
    """Строки: домен[;DR;трафик;страна;язык;категория]. Разделитель — таб, ; или , (вставка из Excel/Google Sheets)."""
    out = {}
    import csv

    delimiter = "\t" if "\t" in text else ";" if ";" in text else ","
    geo_header = False
    for line, parts in enumerate(csv.reader(text.splitlines(), delimiter=delimiter), 1):
        parts = [v.strip() for v in parts]
        if line == 1 and len(parts) == 3 and parts[0].lower() in {"website", "domain", "домен"}:
            geo_header = parts[2].lower() in {"geo", "country", "страна"}
        if not any(parts) or (line == 1 and parts[0].lower() in {"website", "domain", "домен"}):
            continue
        d = clean_domain(parts[0])
        if (
            not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}", d)
            or len(d) > 255
            or len(parts) > 6
        ):
            raise HTTPException(422, f"Строка {line}: проверьте домен и колонки")
        short = len(parts) == 3 and (geo_header or not parts[2].isdigit())

        def numeric(i):
            if i >= len(parts) or not parts[i]:
                return None
            if (
                not parts[i].isascii()
                or not parts[i].isdigit()
                or len(parts[i]) > 10
                or int(parts[i]) > (100 if i == 1 else 2**31 - 1)
            ):
                raise HTTPException(422, f"Строка {line}: некорректное число")
            return int(parts[i])

        def field(i, limit):
            if i >= len(parts) or not parts[i]:
                return None
            if len(parts[i]) > limit:
                raise HTTPException(422, f"Строка {line}: слишком длинное значение")
            return parts[i]

        out[d] = dict(
            domain=d,
            dr=numeric(1),
            traffic=None if short else numeric(2),
            country=field(2 if short else 3, 64),
            language=field(4, 64),
            category=field(5, 128),
        )
    return list(out.values())


class TextIn(BaseModel):
    text: str = Field("", max_length=5_000_000)
    xlsx: str | None = Field(None, max_length=2700000)


@app.get("/api/admin/sites")
def admin_sites(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    available = {sid for sid, in planning.catalog(db, {}).with_entities(Site.id)}
    return [{**site_out(s), "available": s.id in available} for s in db.query(Site).order_by(Site.domain)]


def site_query(db, search, state):
    available = planning.catalog(db, {}).with_entities(Site.id)
    q = db.query(Site).filter(Site.domain.contains(search.strip().lower(), autoescape=True))
    if state == "missing":
        q = q.filter(Site.is_active.is_(True), ~Site.id.in_(available))
    if state in ("active", "inactive"):
        q = q.filter(Site.is_active.is_(state == "active"))
    return q


@app.get("/api/admin/catalog")
def admin_catalog(
    search: str = "",
    state: str = "all",
    page: int = Query(1, ge=1),
    _: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    q = site_query(db, search, state)
    available = planning.catalog(db, {}).count()
    all_sites = db.query(Site).count()
    rows = q.order_by(Site.domain).offset((page - 1) * 50).limit(50).all()
    suppliers = dict(
        db.query(Offer.site_id, func.count(Offer.supplier_id))
        .join(Supplier)
        .filter(
            Offer.site_id.in_([r.id for r in rows]),
            Offer.active.is_(True),
            Supplier.active.is_(True),
            Offer.price >= 0,
        )
        .group_by(Offer.site_id)
        .all()
    )
    return {
        "total": q.count(),
        "all": all_sites,
        "available": available,
        "items": [
            {
                **site_out(r),
                "supplier_count": suppliers.get(r.id, 0),
                "available": bool(r.is_active and suppliers.get(r.id)),
            }
            for r in rows
        ],
    }


class SiteSelection(BaseModel):
    all: bool = False
    ids: list[SiteId] = Field(default=[], max_length=20000)
    search: str = Field("", max_length=255)
    state: str = "all"


@app.post("/api/admin/catalog/deactivate")
def deactivate(selection: SiteSelection, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    q = site_query(db, selection.search, selection.state).filter(Site.is_active.is_(True))
    q = q.filter(~Site.id.in_(selection.ids) if selection.all else Site.id.in_(selection.ids))
    affected = (
        db.query(OrderItem.order_id)
        .join(Order)
        .filter(
            Order.status.in_(["paid", "in_progress"]),
            OrderItem.client_domain.in_(q.with_entities(Site.domain)),
        )
        .distinct()
        .all()
    )
    n = q.update({"is_active": False, "removed_at": now()}, synchronize_session=False)
    if n:
        audit(db, admin.id, "catalog.deactivate", "sites", str(n))
    for (oid,) in affected:
        admin_notice(db, f"Площадка оплаченного заказа #{oid} снята из каталога. Проверьте размещения.")
    db.commit()
    return {"removed": n}


@app.post("/api/admin/sites/import")
def admin_import(t: TextIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    from importing import read_rows

    if t.xlsx:
        buf = io.StringIO()
        csv.writer(buf, delimiter="\t").writerows(read_rows("", t.xlsx, 50000))
        rows = parse_sites(buf.getvalue())
    else:
        rows = parse_sites(t.text)
    if not rows:
        raise HTTPException(422, "Файл пуст")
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
    audit(db, admin.id, "catalog.import", "sites", f"{added}/{updated}")
    db.commit()
    return {"added": added, "updated": updated}


@app.post("/api/admin/sites/remove")
def admin_remove(t: TextIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    domains = {r["domain"] for r in parse_sites(t.text)}
    # мягкое удаление: сайт пропадает из каталога, но остаётся в старых заказах; без IN (...) — см. admin_import
    n = 0
    for s in db.query(Site).filter(Site.is_active == True):
        if s.domain in domains:
            s.is_active, s.removed_at, n = False, now(), n + 1
    if n:
        audit(db, admin.id, "catalog.deactivate", "sites", str(n))
    affected = {
        oid
        for oid, domain in db.query(OrderItem.order_id, OrderItem.client_domain)
        .join(Order)
        .filter(Order.status.in_(["paid", "in_progress"]))
        .distinct()
        if domain in domains
    }
    for oid in affected:
        admin_notice(db, f"Площадка оплаченного заказа #{oid} снята из каталога. Проверьте размещения.")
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
def admin_patch_site(
    sid: int, p: SitePatch, admin: User = Depends(admin_user), db: Session = Depends(get_db)
):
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
    audit(db, admin.id, "catalog.edit", sid, ",".join(data))
    for k, v in data.items():
        setattr(s, k, v.strip() if isinstance(v, str) else v)
    db.commit()
    return site_out(s)


# ── SPA ───────────────────────────────────────────────────────────────────────


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404)
    f = (DIST / path).resolve()
    if path and f.is_file() and DIST in f.parents:
        return FileResponse(f)
    if not (DIST / "index.html").exists():
        return Response(
            "Фронтенд не собран: cd frontend && npm install && npm run build", media_type="text/plain"
        )
    return FileResponse(DIST / "index.html")
