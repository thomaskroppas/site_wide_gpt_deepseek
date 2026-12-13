import csv
import io
from collections import defaultdict
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from openpyxl import Workbook
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, update
from sqlalchemy.orm import Session

from authentication import current_user
from db import Cart, Order, OrderItem, Project, Site, Submission, User, get_db, now
from planning import catalog
from shopping import ensure_cart, conflict, group, snapshot

router = APIRouter(prefix="/api")
COLUMNS = [
    "Исходный донор",
    "Донор",
    "Анкор",
    "Акцептор",
    "Дата",
    "Статус",
    "Размещение",
    "Дата замены",
    "Заказ",
    "DR",
]


def rows(db, user, oid=None, search="", status=""):
    from main import own_order

    q = (
        db.query(OrderItem, Site)
        .join(Order, Order.id == OrderItem.order_id)
        .join(Site, Site.id == OrderItem.site_id)
        .filter(Order.user_id == user.id)
    )
    if oid is None:
        q = q.filter(Order.paid_at.isnot(None))
    else:
        own_order(oid, user, db)
        q = q.filter(Order.id == oid)
    if search:
        q = q.filter(
            or_(
                func.coalesce(OrderItem.client_domain, Site.domain).contains(search, autoescape=True),
                OrderItem.acceptor.contains(search, autoescape=True),
                OrderItem.anchor.contains(search, autoescape=True),
            )
        )
    if status:
        q = q.filter(OrderItem.status == status)
    return q.order_by(OrderItem.order_id.desc(), OrderItem.id)


def item_out(i, s):
    return {
        "id": i.id,
        "original_domain": i.original_domain,
        "domain": i.client_domain or s.domain,
        "anchor": i.anchor,
        "acceptor": i.acceptor,
        "scheduled_date": i.scheduled_date,
        "status": i.status,
        "placed_url": i.placed_url,
        "replaced_at": i.replaced_at,
        "order_id": i.order_id,
        "dr": s.dr if not i.client_domain or i.client_domain == s.domain else None,
    }


@router.get("/links")
@router.get("/orders/{oid}/progress")
def progress(
    oid: int | None = None,
    page: int = Query(1, ge=1),
    search: str = "",
    status: str = "",
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    q = rows(db, user, oid, search, status)
    return {"total": q.count(), "items": [item_out(i, s) for i, s in q.offset((page - 1) * 50).limit(50)]}


@router.get("/links/report")
@router.get("/orders/{oid}/report")
def report(
    oid: int | None = None,
    format: Literal["csv", "xlsx"] = "csv",
    search: str = "",
    status: str = "",
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    from main import csv_safe

    if format == "xlsx":
        wb = Workbook(write_only=True)
        sheet = wb.create_sheet("Размещения")
        append = sheet.append
    else:
        stream = io.StringIO()
        append = csv.writer(stream).writerow
    append(COLUMNS)
    for i, s in rows(db, user, oid, search, status).yield_per(512):
        data = item_out(i, s)
        append([csv_safe(v if v is not None else "") for k, v in data.items() if k != "id"])
    if format == "xlsx":
        buf = io.BytesIO()
        wb.save(buf)
        payload, content = (
            buf.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    else:
        payload, content = "\ufeff" + stream.getvalue(), "text/csv"
    return Response(
        payload, media_type=content, headers={"Content-Disposition": f"attachment; filename=links.{format}"}
    )


@router.get("/payments")
def payments(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [
        {
            "order_id": o.id,
            "amount": o.pay_amount,
            "status": o.status,
            "date": o.paid_at or o.created_at,
            "network": o.network,
            "hash": o.tx_id or db.query(Submission.tx_hash).filter_by(order_id=o.id, active=True).scalar(),
        }
        for o in db.query(Order).filter_by(user_id=user.id).order_by(Order.id.desc())
    ]


@router.get("/overview")
def overview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    orders = db.query(Order).filter_by(user_id=user.id)
    paid = orders.filter(Order.paid_at.isnot(None))
    count, spent = paid.with_entities(func.sum(Order.links_count), func.sum(Order.total)).one()
    return {
        "orders": orders.count(),
        "projects": [
            p.name
            for p in db.query(Project).filter_by(user_id=user.id).order_by(Project.id.desc()).limit(5)
        ],
        "in_progress": orders.filter_by(status="in_progress").count(),
        "links": count or 0,
        "spent": spent or 0,
        "active": [
            {
                "id": o.id,
                "status": o.status,
                "count": o.links_count,
                "done": db.query(OrderItem.id).filter_by(order_id=o.id, status="placed").count(),
            }
            for o in orders.filter(
                Order.status.in_(["paid", "in_progress", "payment_review", "awaiting_payment"])
            )
            .order_by(Order.id.desc())
            .limit(10)
        ],
    }


class ProjectData(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    anchors: list[str] = Field(default=[], max_length=200)


@router.get("/projects")
def projects(user: User = Depends(current_user), db: Session = Depends(get_db)):
    grouped = defaultdict(list)
    for url, anchor, oid, count in (
        db.query(OrderItem.acceptor, OrderItem.anchor, OrderItem.order_id, func.count())
        .join(Order)
        .filter(Order.user_id == user.id, Order.paid_at.isnot(None))
        .group_by(OrderItem.acceptor, OrderItem.anchor, OrderItem.order_id)
    ):
        grouped[urlsplit(url).hostname or url].append(
            {"url": url, "anchor": anchor, "order": oid, "count": count}
        )
    return {
        "purchased": grouped,
        "saved": [
            {"id": p.id, "name": p.name, "anchors": p.anchors}
            for p in db.query(Project).filter_by(user_id=user.id).order_by(Project.id.desc())
        ],
    }


@router.post("/projects")
@router.put("/projects/{pid}")
def save_project(
    p: ProjectData,
    pid: int | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    project = (
        db.query(Project).filter_by(id=pid, user_id=user.id).first() if pid else Project(user_id=user.id)
    )
    if not project:
        raise HTTPException(404)
    if any(len(a) > 2550 for a in p.anchors):
        raise HTTPException(422, "Слишком длинная строка проекта")
    project.name, project.anchors = p.name, p.anchors
    db.add(project)
    db.commit()
    return {"id": project.id, "name": project.name, "anchors": project.anchors}


class Repeat(BaseModel):
    version: int = Field(ge=0)
    mode: Literal["copy", "donors", "targets"]
    replace: bool = False


@router.post("/orders/{oid}/repeat")
def repeat(oid: int, p: Repeat, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from main import own_order

    o = own_order(oid, user, db)
    cart = ensure_cart(db, user.id)
    if cart.version != p.version:
        conflict(cart)
    if cart.content and not p.replace:
        raise HTTPException(409, "Подтвердите замену текущей корзины")
    groups = {}
    available = dict(catalog(db, {}).with_entities(Site.domain, Site.id).all())
    missing = []
    for item in db.query(OrderItem).filter_by(order_id=o.id).order_by(OrderItem.id):
        if item.group_no not in groups:
            g = group()
            if p.mode != "donors":
                g.update(acceptor=item.acceptor, anchor=item.anchor)
            g["count"] = 0
            groups[item.group_no] = g
        g = groups[item.group_no]
        g["count"] += 1
        if p.mode != "targets":
            domain = item.client_domain or item.site.domain
            if domain not in available:
                missing.append(domain)
            else:
                sid = available[domain]
                amounts = g.setdefault("quantities", {})
                if str(sid) not in amounts:
                    g["siteIds"].append(sid)
                amounts[str(sid)] = amounts.get(str(sid), 0) + 1
    if missing:
        raise HTTPException(409, f"Доноры недоступны ({len(missing)}): " + ", ".join(missing[:10]))
    content = {
        "groups": list(groups.values()),
        "mode": "auto" if p.mode == "targets" else "groups",
        "siteIds": [],
    }
    if p.mode == "targets":
        for g in content["groups"]:
            g["exclude"] = True
    changed = db.execute(
        update(Cart)
        .where(Cart.user_id == user.id, Cart.version == p.version)
        .values(content=content, version=p.version + 1, updated_at=now(), last_interaction=now())
    ).rowcount
    if not changed:
        db.rollback()
        conflict(db.get(Cart, user.id))
    from jobs import reminder

    reminder(db, cart, user)
    db.commit()
    return snapshot(cart)
