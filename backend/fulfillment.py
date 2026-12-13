from sqlalchemy.exc import IntegrityError
import hashlib
import json
import os
import secrets
import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from authentication import admin_user
from db import (
    PayoutTransfer,
    AssignmentHistory,
    Assignment,
    Audit,
    Batch,
    Offer,
    Order,
    OrderItem,
    Site,
    Supplier,
    User,
    audit,
    get_db,
    now,
)
from importing import read_rows
from jobs import admin_notice, enqueue, order_notice
from planning import allocations, auto_sites

router = APIRouter(prefix="/api/admin", dependencies=[Depends(admin_user)])


class PriceImport(BaseModel):
    text: str = Field("", max_length=2_000_000)
    xlsx: str | None = Field(None, max_length=2_700_000)
    common_price: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=4)
    remove_missing: bool = False
    apply: bool = False


class SupplierData(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    contact: str = Field("", max_length=255)
    note: str = Field("", max_length=4000)
    active: bool = True
    offers: PriceImport | None = None
    request_key: str | None = Field(None, pattern=r"^[a-zA-Z0-9-]{16,64}$")


def supplier_out(s):
    return {"id": s.id, **{k: getattr(s, k) for k in ("name", "contact", "note", "active")}}


@router.get("/suppliers")
def suppliers(db: Session = Depends(get_db)):
    return [supplier_out(s) for s in db.query(Supplier).order_by(Supplier.id)]


@router.post("/suppliers")
@router.put("/suppliers/{sid}")
def save_supplier(
    p: SupplierData, sid: int | None = None, user: User = Depends(admin_user), db: Session = Depends(get_db)
):
    from db import Job

    receipt = None
    if not sid and p.request_key:
        key = f"supplier:{user.id}:{p.request_key}"
        from sqlalchemy.dialects import postgresql, sqlite

        dialect = postgresql if db.bind.dialect.name == "postgresql" else sqlite
        saved = db.execute(
            dialect.insert(Job)
            .values(key=key, kind="supplier_create", payload={}, state="done", due=now())
            .on_conflict_do_nothing(index_elements=["key"])
        ).rowcount
        receipt = db.get(Job, key)
        if not saved:
            return supplier_out(db.get(Supplier, receipt.payload["id"]))
    s = db.get(Supplier, sid) if sid else Supplier()
    if not s:
        raise HTTPException(404)
    for k, v in p.model_dump(exclude={"offers", "request_key"}).items():
        setattr(s, k, v)
    db.add(s)
    db.flush()
    if receipt:
        receipt.payload = {"id": s.id}
    if p.offers:
        import_prices(s.id, p.offers.model_copy(update={"apply": True}), user, db)
    audit(db, user.id, "supplier.edit", s.id)
    db.commit()
    return supplier_out(s)


@router.post("/suppliers/{sid}/offers")
def prices(sid: int, p: PriceImport, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    result = import_prices(sid, p, user, db)
    if p.apply:
        db.commit()
    return result


def import_prices(sid, p, user, db):
    from main import clean_domain

    if not db.get(Supplier, sid):
        raise HTTPException(404)
    sites = dict(db.query(Site.domain, Site.id).all())
    old = {o.site_id: o for o in db.query(Offer).filter_by(supplier_id=sid)}
    result, errors, seen = [], [], set()
    sep = "\t" if "\t" in p.text else ";" if ";" in p.text else ","
    for line, values in enumerate(read_rows(p.text, p.xlsx, 50000, sep), 1):
        if line == 1 and values and values[0].lower() == "website":
            continue
        try:
            if not 1 <= len(values) <= 2:
                raise ValueError("проверьте колонки Website и Price")
            domain = clean_domain(values[0])
            site = sites.get(domain)
            if not site:
                raise ValueError("нет сайта в каталоге")
            price = Decimal(values[1].strip().replace(",", ".")) if len(values) == 2 else p.common_price
            if (
                price is None
                or not price.is_finite()
                or not 0 <= price < 10**10
                or price.as_tuple().exponent < -4
            ):
                raise ValueError("некорректная цена")
            if site in seen:
                raise ValueError("домен повторяется")
            seen.add(site)
            result.append(
                {
                    "domain": domain,
                    "site_id": site,
                    "price": str(price),
                    "previous": str(old[site].price) if site in old else None,
                }
            )
        except (ValueError, ArithmeticError) as e:
            errors.append(
                f"Строка {line}: " + (str(e) if isinstance(e, ValueError) else "некорректная цена")
            )
    if p.apply:
        if errors or not result:
            raise HTTPException(422, "\n".join(errors[:25]) or "Пустой прайс")
        for r in result:
            o = old.get(r["site_id"]) or Offer(supplier_id=sid, site_id=r["site_id"])
            if o.price != Decimal(r["price"]) or not o.active:
                audit(
                    db,
                    user.id,
                    "offer.price",
                    f"{sid}/{o.site_id}",
                    json.dumps([r["previous"], r["price"]]),
                )
            o.price, o.active = Decimal(r["price"]), True
            db.add(o)
        if p.remove_missing:
            for site, o in old.items():
                if site not in seen and o.active:
                    o.active = False
                    audit(db, user.id, "offer.deactivate", f"{sid}/{site}")
    return {"rows": result, "errors": errors, "removed": len(set(old) - seen) if p.remove_missing else 0}


def paid_order(db, oid, lock=True):
    if lock:
        db.query(Order).filter_by(id=oid).update({"allocation": Order.allocation})
    order = db.get(Order, oid)
    if not order:
        raise HTTPException(404)
    if not order.paid_at:
        raise HTTPException(409, "Сначала подтвердите оплату")
    return order


def order_plans(db, order):
    items = (
        db.query(OrderItem)
        .options(joinedload(OrderItem.site))
        .filter_by(order_id=order.id)
        .order_by(OrderItem.id)
        .all()
    )
    a, b, missing = allocations(db, items)
    plans = {}
    supplier_names = dict(db.query(Supplier.id, Supplier.name).all())
    for name, plan in (("A", a), ("B", b)):
        groups = defaultdict(lambda: {"count": 0, "cost": Decimal(0)})
        for supplier, price in plan.values():
            groups[supplier]["count"] += 1
            groups[supplier]["cost"] += price
        for sid, r in groups.items():
            r["name"] = supplier_names[sid]
        cost = sum((r["cost"] for r in groups.values()), Decimal(0))
        digest = hashlib.sha256(
            json.dumps([(i, *v) for i, v in sorted(plan.items())], default=str).encode()
        ).hexdigest()
        plans[name] = {
            "positions": [
                {"item_id": i, "supplier_id": s, "cost": p} for i, (s, p) in sorted(plan.items())
            ],
            "suppliers": groups,
            "cost": cost,
            "profit": order.total - cost,
            "margin": (order.total - cost) * 100 / order.total if order.total else 0,
            "shortfall": sum(max(0, 10 - r["count"]) for r in groups.values()),
            "digest": digest,
        }
    return (
        items,
        {"A": a, "B": b},
        {
            "plans": plans,
            "missing": missing,
            "whole": order.auto_whole,
            "price_changes": sum(
                i.id in a and i.quoted_cost is not None and i.quoted_cost != a[i.id][1] for i in items
            ),
        },
    )


@router.get("/orders/{oid}/plans")
def preview(oid: int, db: Session = Depends(get_db)):
    order = paid_order(db, oid, lock=False)
    return order_plans(db, order)[2]


class Reroll(BaseModel):
    whole: bool


@router.post("/orders/{oid}/auto")
def reroll(oid: int, p: Reroll, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    from main import Group

    order = paid_order(db, oid)
    if order.mode != "auto" or not order.parameters or db.query(Batch).filter_by(order_id=oid).first():
        raise HTTPException(409, "Пересборка недоступна")
    groups = [
        Group(
            acceptor=g["acceptor"],
            anchor=g["anchor"],
            count=g["count"],
            exclude=g["exclude"],
            filters=g["filters"],
        )
        for g in order.parameters
    ]
    items = db.query(OrderItem).filter_by(order_id=oid).order_by(OrderItem.id).all()
    seed = secrets.randbits(48)
    chosen = auto_sites(
        db,
        groups,
        order.user_id,
        order.unit_price if order.unit_price is not None else Decimal(str(order.price_per_link)),
        seed,
        p.whole,
        oid,
    )
    for item, (_, _, sid) in zip(items, chosen, strict=True):
        if item.site_id != sid:
            audit(db, user.id, "auto.donor", item.id, json.dumps([item.site_id, sid]))
            item.site_id = sid
            item.client_domain = db.get(Site, sid).domain
    order.auto_whole, order.auto_seed = p.whole, str(seed)
    audit(db, user.id, "auto.reroll", oid, json.dumps({"seed": seed, "whole": p.whole}))
    db.commit()
    return order_plans(db, order)[2]


class Approve(BaseModel):
    algorithm: Literal["A", "B"]
    digest: str


def new_batch(db, oid, supplier, algorithm, day, count, cost):
    folder = day.strftime("%Y/%m")
    months = "January February March April May June July August September October November December".split()
    prefix = f"Order {months[day.month-1]} {count} links #"
    used = {title.rsplit("#", 1)[-1] for title, in db.query(Batch.title).filter(Batch.folder == folder)}
    free = [n for n in range(1, 10001) if str(n) not in used]
    secrets.SystemRandom().shuffle(free)
    for number in free:
        try:
            with db.begin_nested():
                batch = Batch(
                    id=str(uuid.uuid4()),
                    order_id=oid,
                    supplier_id=supplier,
                    algorithm=algorithm,
                    plan_cost=cost,
                    folder=folder,
                    file_number=number,
                    title=prefix + str(number),
                )
                db.add(batch)
                db.flush()
            return batch
        except IntegrityError:
            if not db.query(Batch.id).filter_by(folder=folder, file_number=number).first():
                raise
    raise HTTPException(409, "Номера файлов в папке месяца исчерпаны")


@router.post("/orders/{oid}/allocate")
def approve(oid: int, p: Approve, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    order = paid_order(db, oid)
    if db.query(Batch).filter_by(order_id=oid).first():
        return batches(oid, db)
    items, plans, summary = order_plans(db, order)
    if summary["missing"] or p.digest != summary["plans"][p.algorithm]["digest"]:
        raise HTTPException(409, "Предложения изменились или отсутствуют. Обновите расчёт")
    locked = db.query(Order).filter_by(id=oid, allocation=None).update({"allocation": p.algorithm})
    if not locked:
        raise HTTPException(409, "Назначения уже утверждены")
    by_supplier = defaultdict(list)
    for item in items:
        supplier, price = plans[p.algorithm][item.id]
        by_supplier[supplier].append((item, price))
    day = datetime.now(ZoneInfo(os.getenv("BUSINESS_TZ", "Europe/Moscow"))).date()
    for supplier, lines in by_supplier.items():
        batch = new_batch(db, oid, supplier, p.algorithm, day, len(lines), sum(price for _, price in lines))
        for row, (item, price) in enumerate(lines, 2):
            if not item.scheduled_date or item.scheduled_date < day:
                raise HTTPException(409, "Проверьте прошедшие или неизвестные даты размещений")
            cells = [item.site.domain, item.anchor, item.acceptor, item.scheduled_date.isoformat(), ""]
            db.add(
                Assignment(
                    item_id=item.id,
                    batch_id=batch.id,
                    cost=price,
                    row_key=secrets.token_urlsafe(16),
                    row_no=row,
                    original=cells,
                    observed=cells,
                    approved_domain=item.site.domain,
                )
            )
        enqueue(db, "sheet:" + batch.id, "sheet", {"batch": batch.id})
    audit(db, user.id, "allocation." + p.algorithm, oid, p.digest)
    db.commit()
    return batches(oid, db)


def batch_out(db, b):
    from main import DEMO_LOCAL

    cost = db.query(func.sum(Assignment.cost)).filter_by(batch_id=b.id).scalar() or Decimal(0)
    cost += db.query(func.sum(AssignmentHistory.incurred)).filter_by(batch_id=b.id).scalar() or Decimal(0)
    return {
        "id": b.id,
        "order_id": b.order_id,
        "supplier_id": b.supplier_id,
        "title": b.title,
        "cost": cost,
        "state": b.sheet_state,
        "url": (
            (
                f"/api/admin/demo/sheets/{b.id}"
                if DEMO_LOCAL
                else f"https://docs.google.com/spreadsheets/d/{b.file_id}/edit"
            )
            if b.file_id and b.initialized
            else None
        ),
        "handed_at": b.handed_at,
        "payout_comment": b.payout_comment,
        "payout_hash": b.payout_hash,
        "payout_amount": b.payout_amount,
        "synced_at": b.synced_at,
    }


@router.get("/batches")
def batches(oid: int | None = None, db: Session = Depends(get_db)):
    q = db.query(Batch)
    if oid is not None:
        q = q.filter_by(order_id=oid)
    return [batch_out(db, b) for b in q.order_by(Batch.created_at.desc())]


def batch_for_update(db, bid):
    db.query(Batch).filter_by(id=bid).update({"handed_at": Batch.handed_at})
    b = db.get(Batch, bid)
    if not b:
        raise HTTPException(404)
    return b


def hand(db, b, value, actor):
    if bool(b.handed_at) == value:
        return
    b.handed_at = now() if value else None
    audit(db, actor, "batch.handoff", b.id, str(value))
    order = db.get(Order, b.order_id)
    if value and order.status == "paid":
        order.status = "in_progress"
        order_notice(db, order, f"Заказ #{order.id} в работе.")


class Handoff(BaseModel):
    handed: bool


@router.patch("/batches/{bid}/handoff")
def handoff(bid: str, p: Handoff, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    b = batch_for_update(db, bid)
    hand(db, b, p.handed, user.id)
    db.commit()
    return batch_out(db, b)


class Payout(BaseModel):
    tx_hash: str = Field(pattern="^[a-fA-F0-9]{64}$")
    amount: Decimal | None = Field(None, ge=0, max_digits=16, decimal_places=4)
    comment: str = Field("", max_length=2000)
    transfer_total: Decimal | None = Field(None, ge=0, max_digits=16, decimal_places=4)


@router.put("/batches/{bid}/payout")
def payout(bid: str, p: Payout, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    b = batch_for_update(db, bid)
    tx = p.tx_hash.lower()
    from sqlalchemy.exc import IntegrityError

    ledger = db.get(PayoutTransfer, tx)
    if not ledger:
        try:
            with db.begin_nested():
                db.add(PayoutTransfer(tx_hash=tx, supplier_id=b.supplier_id))
                db.flush()
        except IntegrityError:
            pass
    ledger = db.query(PayoutTransfer).filter_by(tx_hash=tx).with_for_update().one()
    if ledger.supplier_id != b.supplier_id:
        raise HTTPException(409, "Хэш связан с другим поставщиком")
    if p.transfer_total is not None:
        if ledger.transfer_total is not None and ledger.transfer_total != p.transfer_total:
            raise HTTPException(409, "Ранее указана другая общая сумма перевода")
        ledger.transfer_total = p.transfer_total
    related = db.query(Batch).filter(Batch.id != bid, Batch.payout_hash == tx).all()
    if any(r.supplier_id != b.supplier_id for r in related):
        raise HTTPException(409, "Хэш связан с другим поставщиком")
    amount = p.amount if p.amount is not None else batch_out(db, b)["cost"]
    total = sum((r.payout_amount for r in related), amount)
    if ledger.transfer_total is not None and total > ledger.transfer_total:
        raise HTTPException(409, "Части превышают сумму перевода")
    if (b.payout_hash, b.payout_amount, b.payout_comment) != (tx, amount, p.comment):
        audit(
            db,
            user.id,
            "payout.save",
            bid,
            json.dumps([b.payout_hash, str(b.payout_amount), tx, str(amount)]),
        )
        b.payout_hash, b.payout_amount, b.payout_comment, b.payout_at = tx, amount, p.comment, now()
        hand(db, b, True, user.id)
    db.commit()
    return {**batch_out(db, b), "related": [r.id for r in related], "accounted": total}


@router.get("/finance")
def finance(
    start: date | None = None,
    end: date | None = None,
    db: Session = Depends(get_db),
    supplier_id: int | None = None,
):
    from datetime import timezone

    tz = ZoneInfo(os.getenv("BUSINESS_TZ", "Europe/Moscow"))

    def boundary(day):
        return datetime.combine(day, time.min, tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)

    def period(q, col):
        if start:
            q = q.filter(col >= boundary(start))
        if end:
            q = q.filter(col < boundary(end + timedelta(days=1)))
        return q

    if start and end and start > end:
        raise HTTPException(422, "Проверьте период")
    orders = period(db.query(Order).filter(Order.paid_at.isnot(None)), Order.paid_at).all()
    revenue = sum((o.total for o in orders), Decimal(0))
    totals = defaultdict(
        lambda: {
            "cost": Decimal(0),
            "plan": Decimal(0),
            "paid": Decimal(0),
            "balance": Decimal(0),
            "links": 0,
        }
    )
    recognized = set()
    cost_by_order = defaultdict(Decimal)
    batches = db.query(Batch)
    if supplier_id is not None:
        batches = batches.filter(Batch.supplier_id == supplier_id)
    for b in batches:
        s = totals[b.supplier_id]
        rows = db.query(Assignment.cost).filter_by(batch_id=b.id).all()
        cost = batch_out(db, b)["cost"]
        if supplier_id is not None and end:
            # Until reassignment the old batch carried the full agreed cost.
            later = (
                db.query(AssignmentHistory)
                .filter_by(batch_id=b.id)
                .filter(AssignmentHistory.archived_at >= boundary(end + timedelta(days=1)))
                .all()
            )
            cost += sum((h.cost - h.incurred for h in later), Decimal(0))
            rows.extend(later)
        created_ok = not end or b.created_at < boundary(end + timedelta(days=1))
        if created_ok:
            s["balance"] += cost
            recognized.add(b.order_id)
            cost_by_order[b.order_id] += cost
            if not start or b.created_at >= boundary(start):
                s["plan"] += b.plan_cost or Decimal(0)
                s["cost"] += cost
                s["links"] += len(rows)
        if b.payout_at and (not end or b.payout_at < boundary(end + timedelta(days=1))):
            s["balance"] -= b.payout_amount
            if not start or b.payout_at >= boundary(start):
                s["paid"] += b.payout_amount
    matched = sum((o.total for o in orders if o.id in recognized), Decimal(0))
    if supplier_id is not None:
        from collections import Counter

        q = (
            db.query(OrderItem.order_id, Assignment.item_id, Batch.created_at)
            .join(Assignment, Assignment.item_id == OrderItem.id)
            .join(Batch, Batch.id == Assignment.batch_id)
            .filter(Batch.supplier_id == supplier_id)
        )
        cutoff = boundary(end + timedelta(days=1)) if end else None
        positions = {(oid, iid) for oid, iid, created in q if not cutoff or created < cutoff}
        if cutoff:
            history = (
                db.query(OrderItem.order_id, AssignmentHistory.item_id)
                .join(AssignmentHistory, AssignmentHistory.item_id == OrderItem.id)
                .join(Batch, Batch.id == AssignmentHistory.batch_id)
                .filter(
                    Batch.supplier_id == supplier_id,
                    Batch.created_at < cutoff,
                    AssignmentHistory.archived_at >= cutoff,
                )
            )
            positions.update(history.all())
        assigned = Counter(oid for oid, _ in positions)
        orders = [o for o in orders if assigned[o.id] or o.id in recognized]
        matched = revenue = sum(
            (o.total * assigned[o.id] / o.links_count for o in orders if o.links_count), Decimal(0)
        )
    profit = matched - sum(cost_by_order[o.id] for o in orders if o.id in recognized)
    return {
        "plan_cost": sum(s["plan"] for s in totals.values()),
        "orders": len(orders),
        "revenue": revenue,
        "unallocated": revenue - matched,
        "cost": sum(s["cost"] for s in totals.values()),
        "profit": profit,
        "margin": profit * 100 / matched if matched else 0,
        "suppliers": totals,
    }


@router.get("/audit")
def journal(offset: int = 0, db: Session = Depends(get_db)):
    return [
        {"at": e.created_at, "actor": e.actor, "action": e.action, "target": e.target, "detail": e.detail}
        for e in db.query(Audit)
        .order_by(Audit.created_at.desc(), Audit.id)
        .offset(max(0, offset))
        .limit(100)
    ]


class LegacyWallet(BaseModel):
    wallet: str = Field(pattern="^T[1-9A-HJ-NP-Za-km-z]{33}$")
    reason: str = Field(min_length=3, max_length=512)


@router.put("/orders/{oid}/legacy-wallet")
def legacy_wallet(
    oid: int, p: LegacyWallet, user: User = Depends(admin_user), db: Session = Depends(get_db)
):
    from tron import USDT_CONTRACT

    order = db.get(Order, oid)
    if not order:
        raise HTTPException(404)
    if order.network or order.paid_at:
        raise HTTPException(409, "Реквизиты зафиксированы")
    order.wallet, order.network, order.contract = p.wallet, "TRC20", USDT_CONTRACT
    audit(db, user.id, "legacy.wallet", oid, p.reason)
    db.commit()
    return {"ok": True}


class Reassign(BaseModel):
    supplier_id: int
    site_id: int
    reason: str = Field(min_length=3, max_length=512)
    incurred: Decimal = Field(Decimal(0), ge=0, max_digits=14, decimal_places=4)
    expected_key: str


@router.get("/items/{iid}/alternatives")
def alternatives(iid: int, domain: str = "", db: Session = Depends(get_db)):
    from planning import offers

    item = db.get(OrderItem, iid)
    if not item:
        raise HTTPException(404)
    current = db.get(Assignment, iid)
    if not current:
        raise HTTPException(409, "Нет утверждённого назначения")
    site = (
        db.query(Site)
        .filter_by(domain=domain.strip().lower() or item.client_domain or item.site.domain)
        .first()
    )
    opts = offers(db).filter(Offer.site_id == site.id).order_by(Offer.price, Supplier.id) if site else []
    batch = db.get(Batch, current.batch_id)
    return {
        "key": current.row_key,
        "options": [
            {"supplier_id": supplier, "site_id": sid, "price": price}
            for sid, supplier, price in opts
            if (sid, supplier) != (item.site_id, batch.supplier_id)
        ],
    }


@router.post("/items/{iid}/reassign")
def reassign(iid: int, p: Reassign, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    from db import AssignmentHistory
    from planning import offers

    a = db.query(Assignment).filter_by(item_id=iid).with_for_update().first()
    if not a or a.row_key != p.expected_key:
        raise HTTPException(409, "Назначение изменилось")
    old = db.get(Batch, a.batch_id)
    item = db.get(OrderItem, iid)
    offer = offers(db).filter(Offer.supplier_id == p.supplier_id, Offer.site_id == p.site_id).first()
    if not offer or (old.supplier_id, item.site_id) == (p.supplier_id, p.site_id):
        raise HTTPException(409, "Выберите действующее альтернативное предложение")
    if item.scheduled_date is None:
        raise HTTPException(409, "Требуется дата размещения")
    day = datetime.now(ZoneInfo(os.getenv("BUSINESS_TZ", "Europe/Moscow"))).date()
    batch = new_batch(db, old.order_id, p.supplier_id, old.algorithm, day, 1, offer.price)
    db.add(
        AssignmentHistory(
            row_key=a.row_key,
            item_id=iid,
            batch_id=old.id,
            original=a.original,
            observed=a.observed,
            row_no=a.row_no,
            cost=a.cost,
            incurred=p.incurred,
            reason=p.reason,
        )
    )
    domain = db.get(Site, p.site_id).domain
    cells = [domain, item.anchor, item.acceptor, item.scheduled_date.isoformat(), ""]
    if item.site_id != p.site_id:
        item.original_domain = item.original_domain or item.client_domain or item.site.domain
        item.client_domain = domain
        item.site_id, item.replaced_at = p.site_id, now()
    item.status, item.placed_url = "pending", ""
    a.batch_id, a.cost, a.row_key, a.row_no = batch.id, offer.price, secrets.token_urlsafe(16), 2
    a.original, a.observed, a.approved_domain, a.disputed, a.status_review = (
        cells,
        cells,
        domain,
        False,
        False,
    )
    a.reported_at, a.agreed_date = None, item.scheduled_date
    audit(db, user.id, "item.reassign", iid, json.dumps([old.id, batch.id, p.reason], ensure_ascii=False))
    admin_notice(
        db,
        f"Позиция {iid}: сообщите прежнему поставщику об отмене строки. Новый пакет в заказе #{old.order_id}.",
    )
    enqueue(db, "sheet:" + batch.id, "sheet", {"batch": batch.id})
    db.commit()
    return batch_out(db, batch)


@router.get("/jobs")
def failed_jobs(db: Session = Depends(get_db)):
    from db import Job

    rows = (
        db.query(Job)
        .filter(
            Job.kind.in_(["sheet", "date", "sync", "message"]),
            Job.state != "done",
            ((Job.error.isnot(None)) | Job.state.in_(["paused", "uncertain", "sending"])),
        )
        .order_by(Job.due)
        .limit(100)
    )
    return [
        {
            "key": j.key,
            "kind": j.kind,
            "state": j.state,
            "error": j.error,
            "attempts": j.attempts,
            "due": j.due,
        }
        for j in rows
    ]


@router.post("/jobs/{key}/retry")
def retry_job(key: str, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    from db import Job

    job = (
        db.query(Job)
        .filter(Job.key == key, Job.kind.in_(["sheet", "date", "sync", "message"]))
        .with_for_update()
        .first()
    )
    if not job:
        raise HTTPException(404)
    if job.state in ("running", "done") or (job.state == "sending" and job.due > now()):
        raise HTTPException(409, "Задание выполняется или завершено")
    audit(db, user.id, "job.retry", key, job.state)
    job.state, job.due = "queued", now()
    db.commit()
    return {"ok": True}
