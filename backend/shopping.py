import asyncio
import copy
import secrets
from collections import Counter
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import authentication as auth
from db import Cart, SessionLocal, Site, User, get_db, now
from planning import catalog, schedule

router = APIRouter()
MODES = Literal["sites", "groups", "auto"]


def group():
    return dict(
        acceptor="",
        anchor="",
        date_from="",
        date_to="",
        useDates=False,
        randomDates=False,
        seed=secrets.randbits(48),
        exclude=False,
        count=1,
        siteIds=[],
        filters={},
    )


def ensure_cart(db, uid):
    cart = db.get(Cart, uid)
    if not cart:
        try:
            with db.begin_nested():
                cart = Cart(user_id=uid, version=0, content={})
                db.add(cart)
                db.flush()
            db.commit()
        except IntegrityError:
            db.rollback()
            cart = db.get(Cart, uid)
    return cart


def group_count(data, i):
    g = data["groups"][i]
    if data["mode"] == "auto":
        return g["count"]
    if data["mode"] == "groups":
        return len(g["siteIds"])
    return len(data["siteIds"][i :: len(data["groups"])])


def persist_dates(data):
    for i, g in enumerate(data.get("groups", [])):
        n = group_count(data, i)
        signature = [g["date_from"], g["date_to"], g["useDates"], g["randomDates"], n, g["seed"]]
        if g.get("schedule_signature") != signature:
            g["days"] = schedule(g, n)
            g["schedule_signature"] = signature


def snapshot(cart):
    data = copy.deepcopy(cart.content)
    all_dates = Counter()
    total = 0
    for i, g in enumerate(data.get("groups", [])):
        n = group_count(data, i)
        total += n
        all_dates.update(g.pop("days", None) or schedule(g, n))
        g.pop("schedule_signature", None)
        g["selected"] = len(g["siteIds"])
        g["siteIds"] = g["siteIds"][:50]
        del g["seed"]
    data["siteIds"] = data.get("siteIds", [])[:50]
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    import os

    forecast = (
        datetime.now(ZoneInfo(os.getenv("BUSINESS_TZ", "Europe/Moscow"))).date() + timedelta(days=1)
    ).isoformat()
    projected = all_dates.pop("tomorrow", 0)
    if projected:
        all_dates[forecast] += projected
    return {
        **data,
        "forecast": forecast if projected else None,
        "version": cart.version,
        "count": total,
        "days": dict(sorted(all_dates.items())),
    }


def conflict(cart):
    raise HTTPException(
        409,
        {
            "message": "Корзина изменилась на другом устройстве. Проверьте актуальные данные.",
            "cart": snapshot(cart),
        },
    )


class Change(BaseModel):
    version: int = Field(ge=0)
    op: Literal["mode", "clear", "group", "append", "remove", "copy", "selection", "reroll", "import"]
    mode: MODES | None = None
    index: int = Field(default=0, ge=0)
    source: int = Field(default=0, ge=0)
    values: dict = {}
    ids: list[Annotated[int, Field(ge=1, le=2**31 - 1)]] | None = Field(default=None, max_length=20000)
    filters: dict = {}
    selected: bool = True
    rows: list[dict] = Field(default=[], max_length=200)


def edit_group(g, values):
    for k, v in values.items():
        if (
            k in {"anchor", "acceptor", "date_from", "date_to"}
            and isinstance(v, str)
            and len(v) <= (512 if k == "anchor" else 2048)
        ):
            if k.startswith("date_") and v:
                date.fromisoformat(v)
        elif k in {"randomDates", "useDates", "exclude"} and type(v) is bool:
            pass
        elif k == "count" and isinstance(v, int) and 0 <= v <= 100000:
            pass
        elif k == "filters" and isinstance(v, dict):
            from planning import validate_filters

            v = validate_filters(v)
        else:
            raise ValueError("Проверьте параметры группы")
        g[k] = v


def apply_change(db, data, p):
    if p.op == "clear":
        return {}
    if p.op == "mode":
        if not p.mode:
            raise ValueError("Выберите способ заказа")
        return data if data.get("mode") == p.mode else {"mode": p.mode, "groups": [group()], "siteIds": []}
    if not data or p.index >= len(data["groups"]):
        raise ValueError("Выберите корзину и группу")
    groups, mode = data["groups"], data["mode"]
    g = groups[p.index]
    if p.op == "group":
        edit_group(g, p.values)
    elif p.op == "append":
        groups.append(group())
    elif p.op == "remove":
        if len(groups) == 1:
            raise ValueError("В заказе нужна хотя бы одна группа")
        groups.pop(p.index)
    elif p.op == "copy":
        if mode != "groups" or p.source >= len(groups):
            raise ValueError("Нет такого списка")
        g["siteIds"] = list(groups[p.source]["siteIds"])
    elif p.op == "selection":
        target = data if mode == "sites" else g
        if mode == "auto":
            raise ValueError("Для автоподбора укажите количество")
        q = catalog(db, p.filters).with_entities(Site.id).order_by(Site.id)
        if p.ids is not None:
            ids = set(p.ids)
            matching = ids if not p.selected else {s for s, in q.filter(Site.id.in_(ids))}
        else:
            matching = {s for s, in q}
        current = target["siteIds"]
        target["siteIds"] = (
            current + sorted(matching - set(current))
            if p.selected
            else [s for s in current if s not in matching]
        )
        if len(target["siteIds"]) > 20000:
            raise ValueError("В одном списке доступно до 20 000 доноров")
    elif p.op == "import":
        if (
            p.rows
            and len(groups) == 1
            and not (groups[0]["anchor"] or groups[0]["acceptor"] or groups[0]["siteIds"])
        ):
            groups.clear()
        for row in p.rows:
            new = group()
            edit_group(new, row)
            groups.append(new)
    elif p.op == "reroll":
        changed = False
        for i, g in enumerate(groups):
            if not (g["useDates"] and g["randomDates"] and g["date_from"] and g["date_to"] > g["date_from"]):
                continue
            n = group_count(data, i)
            previous = g.get("days") or schedule(g, n)
            if len(set(previous.values())) == 1:
                continue
            g["seed"] = secrets.randbits(48)
            persist_dates(data)
            if g["days"] == previous:
                # A nonconstant sequence always has a distinct one-position rotation.
                counts = list(previous.values())
                g["days"] = dict(zip(previous, counts[1:] + counts[:1]))
            changed = True
        if not changed:
            raise ValueError("Для текущего количества другой план недоступен")
    if len(groups) > 200:
        raise ValueError("В одном заказе доступно до 200 групп")
    return data


@router.get("/api/cart")
def get_cart(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return snapshot(ensure_cart(db, user.id))


@router.patch("/api/cart")
def mutate(p: Change, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    from main import rate_limit

    rate_limit(f"cart-write:{user.id}", 300, 60)
    cart = ensure_cart(db, user.id)
    if cart.version != p.version:
        conflict(cart)
    try:
        data = apply_change(db, copy.deepcopy(cart.content), p)
        if data == cart.content:
            return snapshot(cart)
        persist_dates(data)
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e))
    changed = db.execute(
        update(Cart)
        .where(Cart.user_id == user.id, Cart.version == p.version)
        .values(content=data, version=p.version + 1, updated_at=now(), last_interaction=now())
    ).rowcount
    if not changed:
        db.rollback()
        conflict(db.get(Cart, user.id))
    from jobs import reminder

    reminder(db, cart, user)
    db.commit()
    return snapshot(cart)


@router.get("/api/cart/events")
async def events(request: Request):
    token = request.cookies.get(auth.SESSION, "")

    def version():
        with SessionLocal() as db:
            s = auth.valid_session(db, token)
            if not s:
                return None
            return db.query(Cart.version).filter_by(user_id=s.user_id).scalar() or 0

    if await asyncio.to_thread(version) is None:
        raise HTTPException(401)

    async def stream():
        previous = -1
        while not await request.is_disconnected():
            current = await asyncio.to_thread(version)
            if current is None:
                return
            yield f"data: {current}\n\n" if previous != current else ": heartbeat\n\n"
            previous = current
            await asyncio.sleep(2)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )


@router.get("/api/sites")
def sites(
    request: Request,
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    sort: str = "dr",
    desc: bool = True,
    index: int = Query(0, ge=0),
    user: User = Depends(auth.current_user),
    db: Session = Depends(get_db),
):
    from main import rate_limit

    rate_limit(f"catalog:{user.id}", 180, 60)
    rate_limit(f"catalog-ip:{request.client.host if request.client else '?'}", 600, 60)
    fields = ("domain", "dr", "traffic", "country", "language", "category")
    if sort not in fields:
        raise HTTPException(422, "Неизвестный порядок сортировки")
    q = catalog(db, dict(request.query_params))
    col = getattr(Site, sort)
    cart = ensure_cart(db, user.id).content
    selected = cart.get("siteIds", [])
    if cart.get("mode") == "groups" and index < len(cart["groups"]):
        selected = cart["groups"][index]["siteIds"]
    selected = set(selected)
    rows = q.order_by(col.desc() if desc else col, Site.id).offset((page - 1) * limit).limit(limit)
    return {
        "total": q.count(),
        "items": [
            {
                "id": s.id,
                "selected": s.id in selected,
                "is_active": True,
                **{k: getattr(s, k) for k in fields},
            }
            for s in rows
        ],
    }


class ImportData(BaseModel):
    mode: MODES
    text: str = Field("", max_length=500000)
    xlsx: str | None = Field(None, max_length=2700000)


@router.post("/api/cart/import-preview")
def import_preview(p: ImportData, user: User = Depends(auth.current_user)):
    from importing import read_rows
    from planning import normalize_url

    rows, errors = [], []
    for line, values in enumerate(read_rows(p.text, p.xlsx, 200), 1):
        if line == 1 and [v.lower() for v in values[:2]] == ["anchor", "url"]:
            continue
        try:
            if len(values) not in ((2, 3) if p.mode == "auto" else (2,)):
                raise ValueError("проверьте число колонок")
            anchor, url = (v.strip() for v in values[:2])
            if (
                not anchor
                or len(anchor) > 512
                or any(v.lstrip().startswith(("=", "+", "@", "-")) for v in values)
            ):
                raise ValueError("пустой анкор или формула")
            count = int(values[2]) if len(values) == 3 else 1
            if not 1 <= count <= 100000:
                raise ValueError("проверьте количество")
            rows.append(dict(anchor=anchor, acceptor=normalize_url(url), count=count))
        except ValueError as e:
            errors.append(f"Строка {line}: {e}")
    return {"rows": rows, "errors": errors}


class Consent(BaseModel):
    enabled: bool


@router.patch("/api/me/reminders")
def consent(p: Consent, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    from jobs import reminder

    user.reminders = p.enabled
    cart = ensure_cart(db, user.id)
    reminder(db, cart, user)
    db.commit()
    return {"enabled": user.reminders}


@router.post("/api/cart/activity")
def activity(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    cart = ensure_cart(db, user.id)
    cart.last_interaction = now()
    db.commit()
    return {"ok": True}
