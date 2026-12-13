"""Loopback-only demonstration. The ordinary application never imports this launcher."""

import argparse
import csv
import fcntl
import io
import json
import os
import secrets
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def launch(port, folder=None):
    os.umask(0o077)
    folder = folder or ROOT / ".run" / "demo"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if folder.resolve() != folder:
        raise RuntimeError("Проверьте путь к демонстрационной базе")
    lock = (folder / "server.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Демосервер уже запущен. Для остановки используйте ./demo.sh --stop.")
        return
    stop_request = folder / "stop-request"
    stop_request.touch(exist_ok=True)
    start_stamp = stop_request.stat().st_mtime_ns
    dbfile = folder / "demo-local.db"
    secret = folder / "session.key"
    for path in (dbfile, secret):
        if path.is_symlink() or path.exists() and path.stat().st_nlink != 1:
            raise RuntimeError("Проверьте файлы демонстрационной базы")
    if not secret.exists():
        secret.write_text(secrets.token_urlsafe(40))
    if dbfile.exists() and not (folder / "demo.marker").exists():
        raise RuntimeError("Неизвестная существующая база")
    (folder / "demo.marker").touch()
    for key in list(os.environ):
        if key not in {"PATH", "HOME", "LANG", "TMPDIR"}:
            del os.environ[key]
    os.environ.update(
        APP_ENV="development",
        SITE_URL=f"http://127.0.0.1:{port}",
        DATABASE_URL="sqlite:///" + str(dbfile),
        SECRET_KEY=secret.read_text(),
        DEV_ADMIN_LOGIN="1",
        ADMIN_EMAIL="owner@sitewide.example",
        ADMIN_PASSWORD=secrets.token_urlsafe(32),
        USDT_TRC20_WALLET="DEMO-LOCAL",
        SEED_DEMO="0",
    )

    def offline(event, args):
        if event in {"socket.connect", "socket.sendto", "socket.getaddrinfo"}:
            raise PermissionError("Внешние соединения отключены в деморежиме")

    sys.addaudithook(offline)
    import main, authentication as auth, sheets, tron, uvicorn
    from db import get_db, SessionLocal, User, Batch, Job, now
    from fastapi import Depends, HTTPException, Request, Response
    from fastapi.responses import PlainTextResponse
    from sqlalchemy.orm import Session
    from server import Server

    auth.SESSION, auth.BROWSER = "sitewide_demo_session", "sitewide_demo_browser"

    class DemoGoogle:
        def __init__(self, db):
            self.db = db

        def find(self, key):
            return key if self.db.get(Job, "demo-sheet:" + key) else None

        def folder(self, path):
            return path

        def create(self, b, parent):
            self.db.add(
                Job(key="demo-sheet:" + b.id, kind="demo_sheet", due=now(), state="done", payload={})
            )
            self.db.flush()
            return b.id

        def initialize(self, b, items):
            sheet = self.db.get(Job, "demo-sheet:" + b.id)
            if not sheet.payload:
                sheet.payload = {
                    "rows": [[[], sheets.HEADERS]] + [[[a.row_key], list(a.original)] for a in items]
                }
            return 0

        def read(self, b):
            return self.db.get(Job, "demo-sheet:" + b.id).payload["rows"]

        def request(self, method, url, json):
            bid = url.split("/")[-2]
            row = json["data"][0]
            key = row["dataFilter"]["developerMetadataLookup"]["metadataValue"]
            sheet = self.db.get(Job, "demo-sheet:" + bid)
            rows = sheet.payload["rows"]
            for keys, cells in rows:
                if keys == [key]:
                    cells[3] = row["values"][0][3]
            sheet.payload = {"rows": rows}
            from sqlalchemy.orm.attributes import flag_modified

            flag_modified(sheet, "payload")

    main.tg.token = lambda: "local-mock"
    main.tg.call = lambda method, payload, timeout=10: {}
    sheets.Google = DemoGoogle
    tron.verify = lambda tx, order: (
        "verified" if len(tx) == 64 and order.wallet == "DEMO-LOCAL" else "unconfirmed"
    )
    main.DEMO_LOCAL = True
    # Append demonstration routes ahead of the existing SPA catch-all.
    spa = main.app.router.routes.pop()

    @main.app.post("/api/demo/login/{role}")
    def login(role: str, request: Request, response: Response, db: Session = Depends(get_db)):
        email = {"client": "client1@sitewide.example", "admin": "owner@sitewide.example"}.get(role)
        if not email:
            raise HTTPException(404)
        return auth.issue(db, db.query(User).filter_by(email=email).one(), request, response)

    @main.app.get("/api/admin/demo/sheets/{bid}")
    def sheet(bid: str, db: Session = Depends(get_db), _=Depends(auth.admin_user)):
        b = db.get(Batch, bid)
        if not b or not b.initialized:
            raise HTTPException(404)
        out = io.StringIO()
        csv.writer(out, delimiter="\t").writerows(cells for _, cells in DemoGoogle(db).read(b))
        return PlainTextResponse(out.getvalue())

    @main.app.post("/api/admin/demo/sheets/{bid}/done")
    def finish_demo_rows(bid: str, db: Session = Depends(get_db), _=Depends(auth.admin_user)):
        batch = db.get(Batch, bid)
        if not batch or not batch.initialized:
            raise HTTPException(409, "Дождитесь подготовки таблицы")
        record = db.get(Job, "demo-sheet:" + bid)
        rows = json.loads(json.dumps(record.payload["rows"]))
        for keys, cells in rows[1:]:
            if keys:
                cells[4] = "Done"
        record.payload = {"rows": rows}
        sheets.sync(db, bid)
        db.commit()
        return {"ok": True}

    main.app.router.routes.append(spa)
    main.bootstrap()
    with SessionLocal() as db:
        seed(main, db)
    print(f"Демонстрационная база: {dbfile}\nДеморежим: http://127.0.0.1:{port}", flush=True)

    class DemoServer(Server):
        async def on_tick(self, counter):
            if counter % 10 == 0 and stop_request.stat().st_mtime_ns != start_stamp:
                main.tg.stopping.set()
                self.should_exit = True
            return await super().on_tick(counter)

    DemoServer(
        uvicorn.Config(
            main.app, host="127.0.0.1", port=port, access_log=False, timeout_graceful_shutdown=15
        )
    ).run()


def seed(main, db):
    from db import User, Order, Site, Supplier, Offer, Batch, Job, now
    from fulfillment import Approve, approve, preview, payout, Payout
    from shopping import group, persist_dates
    import sheets

    if db.get(Job, "demo-seeded-v1"):
        return
    if not db.query(Supplier).first():
        providers = [Supplier(name=f"Партнёр {n+1}") for n in range(5)]
        db.add_all(providers)
        db.flush()
        for i in range(120):
            site = Site(
                domain=f"journal-{i+1:03}.example",
                dr=10 + i % 85,
                country=["DE", "FR", "US", "PL", "ES", "GB"][i % 6],
                is_active=i != 119,
            )
            db.add(site)
            db.flush()
            if i >= 115:
                continue
            for j in (i % 5, (i + 1) % 5):
                db.add(
                    Offer(
                        site_id=site.id, supplier_id=providers[j].id, price=3 + (i + j) % 6, active=i != 114
                    )
                )
        for i in range(1, 6):
            db.add(
                User(
                    email=f"client{i}@sitewide.example",
                    password_hash="!",
                    display_name=f"Демо-клиент {i}",
                    telegram_id=str(700000 + i),
                    reminders=False,
                )
            )
        db.commit()
    clients = db.query(User).filter(User.email.like("client%@sitewide.example")).order_by(User.id).all()
    admin = db.query(User).filter_by(email="owner@sitewide.example").one()
    ids = [sid for sid, in db.query(Site.id).order_by(Site.id)]
    for i in range(18):
        user = clients[i % 5]
        version = 100000 + i
        o = db.query(Order).filter_by(user_id=user.id, cart_version=version).first()
        if not o:
            g = group()
            g.update(
                anchor=f"Публикация {i+1}",
                acceptor=f"https://project-{i%5+1}.example/article",
                count=30 + i,
                date_from=(date.today() + timedelta(days=2)).isoformat(),
                date_to=(date.today() + timedelta(days=6)).isoformat(),
                useDates=True,
            )
            mode = "auto" if i % 3 == 0 else "groups"
            if mode == "groups":
                g["siteIds"] = ids[i : i + 10]
                g["quantities"] = {str(sid): 3 for sid in g["siteIds"]}
            persist_dates({"groups": [g], "mode": mode, "siteIds": []})
            order = main.OrderIn(
                mode=mode,
                groups=[
                    main.Group(
                        **{k: g[k] for k in ("anchor", "acceptor", "count", "date_from", "date_to")},
                        site_ids=g["siteIds"],
                        quantities=g.get("quantities", {}),
                    )
                ],
            )
            result = main.create_order(order, user, db, version, [g])
            o = db.get(Order, result["id"])
        state = i % 6
        if state == 0:
            continue
        tx = main.PaymentHash(tx_hash=f"{i+1:064x}")
        if o.status == "awaiting_payment":
            main.submit_payment(o.id, tx, user, db)
        if state == 1:
            continue
        if not o.paid_at:
            main.review_payment(o.id, "confirm", tx, admin, db)
        if state == 2:
            continue
        algorithm = "A" if i % 2 else "B"
        if not o.allocation:
            digest = preview(o.id, db)["plans"][algorithm]["digest"]
            approve(o.id, Approve(algorithm=algorithm, digest=digest), admin, db)
        for b in db.query(Batch).filter_by(order_id=o.id).all():
            sheets.prepare(db, b.id)
            mock = db.get(Job, "demo-sheet:" + b.id)
            rows = json.loads(json.dumps(mock.payload["rows"]))
            for j, (_, cells) in enumerate(rows[1:]):
                if state >= 5 or state == 4 and j == 0:
                    cells[4] = "Done"
            mock.payload = {"rows": rows}
            sheets.apply_observations(db, b, rows)
            db.commit()
            if state == 5 and not b.payout_hash:
                import hashlib

                payout(b.id, Payout(tx_hash=hashlib.sha256(b.id.encode()).hexdigest()), admin, db)
    db.add(Job(key="demo-seeded-v1", kind="demo_seed", state="done", payload={}, due=now()))
    db.commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8720)
    launch(parser.parse_args().port)
