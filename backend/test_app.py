import os
from decimal import Decimal

import tempfile
from pathlib import Path
import pytest

_testdir = tempfile.TemporaryDirectory()
_database_url = "sqlite:///" + str(Path(_testdir.name) / "test.db")
if _socket := os.getenv("SITEWIDE_TEST_PG_SOCKET"):
    # postgres_smoke starts this cluster with no TCP listener.
    pg = Path(_socket).resolve()
    if (
        pg.parent != Path(tempfile.gettempdir()).resolve()
        or not pg.name.startswith("sitewide-pg-")
        or not (pg / "cluster" / "PG_VERSION").is_file()
    ):
        raise RuntimeError("Expected disposable PostgreSQL cluster created by tests/postgres_smoke.py")
    _database_url = "postgresql+psycopg2:///sitewide_fixture?host=" + str(pg)
os.environ.update(
    DATABASE_URL=_database_url,
    SECRET_KEY="integration-only-secret",
    APP_ENV="development",
    SITE_URL="http://localhost:8710",
    DEV_ADMIN_LOGIN="1",
    ENABLE_EMAIL_LOGIN="1",
    ADMIN_EMAIL="admin@test.io",
    ADMIN_PASSWORD="adminpass1",
    SEED_DEMO="1",
    USDT_TRC20_WALLET="TWALLET",
    MIN_ORDER_USD="0",
    TELEGRAM_BOT_TOKEN="",
    TELEGRAM_POLLING="0",
    TRONGRID_ENABLED="0",
)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    import socket

    main._hits.clear()

    def block(*args):
        pytest.fail("Unexpected external network request")

    monkeypatch.setattr(socket.socket, "connect", block)

    async def idle_worker():
        import asyncio

        await asyncio.Event().wait()

    monkeypatch.setattr(main.worker, "run", idle_worker)


from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
import tg  # noqa: E402
import tron  # noqa: E402


def auth(c, email, pwd, register=False):
    c.cookies.clear()
    c.headers["Origin"] = main.auth.ORIGIN
    c.headers["X-CSRF-Token"] = c.get("/api/config").json()["csrf"]
    r = c.post(
        "/api/auth/register" if register else "/api/auth/login", json={"email": email, "password": pwd}
    )
    assert r.status_code == 200, r.text
    return {
        "Cookie": "sitewide_session=" + c.cookies.get(main.auth.SESSION),
        "X-CSRF-Token": r.json()["csrf"],
    }


def mutate(c, h, op, **kwargs):
    v = c.get("/api/cart", headers=h).json()["version"]
    r = c.patch("/api/cart", headers=h, json={"version": v, "op": op, **kwargs})
    assert r.is_success, r.text
    return r.json()


def test_full_flow(monkeypatch):
    with TestClient(main.app) as c:
        assert c.get("/api/sites").status_code == 401
        u = auth(c, "client@mail.com", "secret123", register=True)
        a = auth(c, "admin@test.io", "adminpass1")
        other = auth(c, "other@mail.com", "secret123", register=True)
        page = c.get("/api/sites", headers=u).json()
        assert len(page["items"]) == 50 and page["total"] == 60
        assert c.get("/api/sites?limit=101", headers=u).status_code == 422
        assert len(c.get("/api/sites?page=2", headers=u).json()["items"]) == 10
        mutate(c, u, "mode", mode="sites")
        mutate(c, u, "selection", ids=[s["id"] for s in page["items"][:5]])
        cart = mutate(c, u, "group", values={"acceptor": "a.com/1", "anchor": "first"})
        ver = cart["version"]
        assert c.patch("/api/cart", headers=u, json={"op": "clear", "version": ver - 1}).status_code == 409
        assert c.get("/api/cart", headers=a).json()["count"] == 0
        o = c.post("/api/orders", headers=u, json={"version": ver}).json()
        assert o["links_count"] == 5 and Decimal(o["total"]) == 75 and Decimal(o["pay_amount"]) == 75
        assert c.post("/api/orders", headers=u, json={"version": ver}).json()["id"] == o["id"]
        assert c.get("/api/cart", headers=u).json()["count"] == 0
        for mode, price in (("auto", 10), ("groups", 15)):
            mutate(c, u, "mode", mode=mode)
            cart = mutate(c, u, "group", values={"acceptor": "https://a.com", "anchor": "x", "count": 3})
            if mode == "groups":
                cart = mutate(c, u, "selection", ids=[s["id"] for s in page["items"][:3]])
            row = c.post("/api/orders", headers=u, json={"version": cart["version"]}).json()
            assert row["links_count"] == 3 and Decimal(row["total"]) == 3 * price
        path = "/api/orders/" + str(o["id"])
        adm = "/api/admin/orders/" + str(o["id"])
        tx = {"tx_hash": "ab" * 32}
        assert c.post(path + "/payment", headers=other, json=tx).status_code == 404
        assert c.get(path, headers=a).status_code == 404
        assert c.get(adm, headers=u).status_code == 403
        assert c.patch(adm, headers=a, json={"status": "paid"}).status_code == 400
        assert c.post(path + "/payment", headers=u, json=tx).json()["status"] == "payment_review"
        assert c.post(adm + "/payment/confirm", headers=a, json=tx).status_code == 409
        monkeypatch.setattr(tron, "verify", lambda *args: "verified")
        assert c.post(adm + "/payment/confirm", headers=a, json=tx).json()["status"] == "paid"
        assert c.post(adm + "/payment/confirm", headers=a, json=tx).json()["status"] == "paid"
        assert (
            c.patch(adm, headers=a, json={"admin_note": "internal", "client_comment": "hello"}).json()[
                "admin_note"
            ]
            == "internal"
        )
        for r in (c.get(path, headers=u), c.get("/api/orders", headers=u)):
            assert "admin_note" not in r.text and r.headers["Cache-Control"] == "no-store"
        assert c.get(path, headers=u).json()["client_comment"] == "hello"
        assert c.post("/api/admin/sites/import", headers=a, json={"text": "new.com"}).json()["added"] == 1
        assert c.get("/api/sites?q=new.com", headers=u).json()["total"] == 0
        assert c.post("/api/admin/sites/remove", headers=a, json={"text": "new.com"}).json()["removed"] == 1


def test_bot_challenge(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_NAME", "test_fixture_bot")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "offline")
    with TestClient(main.app) as c, TestClient(main.app) as other:
        for browser in (c, other):
            browser.headers["Origin"] = main.auth.ORIGIN
            browser.headers["X-CSRF-Token"] = browser.get("/api/config").json()["csrf"]
        challenge = c.post("/api/auth/challenge").json()
        c.headers["X-CSRF-Token"] = challenge["csrf"]
        token = challenge["link"].split("=")[1]
        assert tg.bind_challenge(token, {"id": 517, "username": "fixture", "first_name": "A"})
        assert not tg.bind_challenge(token, {"id": 518}, confirm=True)
        assert tg.bind_challenge(token, {"id": 517}, confirm=True)
        assert not tg.bind_challenge(token, {"id": 517}, confirm=True)
        assert other.post("/api/auth/challenge/poll").status_code == 410
        result = c.post("/api/auth/challenge/poll").json()
        assert result["user"]["display_name"] == "A" and not result["user"]["is_admin"]
        c.headers["X-CSRF-Token"] = result["csrf"]
        assert c.post("/api/auth/challenge/poll").status_code == 410
        assert (
            c.patch("/api/me/theme", json={"theme": "dark"}, headers={"Origin": "http://other"}).status_code
            == 403
        )
        assert c.post("/api/auth/logout").is_success
        assert c.get("/api/me").status_code == 401


def test_planning_and_receipt():
    from types import SimpleNamespace
    from datetime import datetime
    from planning import daily_counts, normalize_url

    assert normalize_url("WWW.Example.com/a/?x=1#h") == "https://www.example.com/a/?x=1"
    for random_dates in (True, False):
        counts = daily_counts(100, 7, random_dates, 217)
        assert sum(counts) == 100 and min(counts) >= 1
        assert (max(counts) - min(counts) > 1) == random_dates
    wallet = tron.base58_address("01" * 20)
    order = SimpleNamespace(
        wallet=wallet,
        contract=tron.USDT_CONTRACT,
        network="TRC20",
        pay_amount=Decimal("3.01"),
        created_at=datetime(2020, 1, 1),
    )
    tx = "ab" * 32
    event = {
        "address": "a614f803b6fd780986a42c78ec9c7f77e6ded13c",
        "topics": [tron.TRANSFER, "00" * 32, "00" * 12 + "01" * 20],
        "data": format(3010000, "064x"),
    }
    receipt = {"id": tx, "receipt": {"result": "SUCCESS"}, "blockTimeStamp": 1700000000000, "log": [event]}
    assert tron.inspect_receipt(receipt, tx, order) == "verified"
    for patch, result in (
        ({"id": "other"}, "unconfirmed"),
        ({"log": [event, event]}, "ambiguous"),
        ({"blockTimeStamp": 1}, "too_early"),
        ({"receipt": {"result": "REVERT"}}, "failed"),
        ({"log": [{**event, "data": "0" * 64}]}, "wrong_amount"),
    ):
        assert tron.inspect_receipt({**receipt, **patch}, tx, order) == result


def test_login_rate_limit():
    main._hits.clear()
    with TestClient(main.app) as c:
        c.headers.update({"Origin": main.auth.ORIGIN, "X-CSRF-Token": c.get("/api/config").json()["csrf"]})
        codes = [
            c.post("/api/auth/login", json={"email": "nobody@test.io", "password": "wrongpass"}).status_code
            for _ in range(11)
        ]
        assert codes[:10] == [400] * 10 and codes[10] == 429
    main._hits.clear()


def test_bulk_import_over_sqlite_param_limit():
    # SQLite режет IN (...) на 32766 параметрах — список поставщика бывает больше
    with TestClient(main.app) as c:
        a = auth(c, "admin@test.io", "adminpass1")
        text = "\n".join(f"bulk{i}.com" for i in range(40_000))
        r = c.post("/api/admin/sites/import", json={"text": text}, headers=a)
        assert r.status_code == 200 and r.json()["added"] == 40_000, r.text
        r = c.post("/api/admin/sites/remove", json={"text": text}, headers=a)
        assert r.status_code == 200 and r.json()["removed"] == 40_000, r.text


def test_order_items_cap():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="500000"):
        main.OrderIn(mode="auto", groups=[main.Group(acceptor="example.org", anchor="x", count=100000)] * 6)


def fixture_order(c, h, n=3, anchor="test", acceptor="https://project.test/path"):
    mutate(c, h, "mode", mode="auto")
    state = mutate(c, h, "group", values={"acceptor": acceptor, "anchor": anchor, "count": n})
    r = c.post("/api/orders", headers=h, json={"version": state["version"]})
    assert r.is_success, r.text
    return r.json()


def pay(c, h, admin, o, tx, monkeypatch):
    monkeypatch.setattr(tron, "verify", lambda *args: "verified")
    data = {"tx_hash": tx}
    assert (
        c.post(f"/api/orders/{o['id']}/payment", headers=h, json=data).json()["status"] == "payment_review"
    )
    r = c.post(f"/api/admin/orders/{o['id']}/payment/confirm", headers=admin, json=data)
    assert r.is_success, r.text


def test_payment_conflict(monkeypatch):
    with TestClient(main.app) as c:
        a = auth(c, "admin@test.io", "adminpass1")
        h1 = auth(c, "claim1@test.io", "secret123", True)
        h2 = auth(c, "claim2@test.io", "secret123", True)
        orders = [fixture_order(c, h) for h in (h1, h2)]
        tx = {"tx_hash": "  " + "CC" * 32 + " "}
        monkeypatch.setattr(tron, "verify", lambda *args: "verified")
        paths = [f"/api/admin/orders/{o['id']}/payment/" for o in orders]
        for o, h in zip(orders, (h1, h2)):
            r = c.post(f"/api/orders/{o['id']}/payment", json=tx, headers=h)
            assert r.is_success and "conflict" not in r.text and "supplier" not in r.text
        for path in paths:
            assert c.post(path + "confirm", headers=a, json=tx).status_code == 409
        assert c.post(paths[1] + "reject", headers=a, json=tx).is_success
        assert c.post(paths[0] + "confirm", headers=a, json=tx).is_success
        assert c.post(f"/api/orders/{orders[1]['id']}/payment", json=tx, headers=h2).is_success
        assert c.post(paths[1] + "confirm", headers=a, json=tx).status_code == 409


def test_cart_conflicts_dates_and_global_auto():
    from concurrent.futures import ThreadPoolExecutor

    with TestClient(main.app) as c:
        h = auth(c, "dates@test.io", "secret123", True)
        mutate(c, h, "mode", mode="auto")
        state = mutate(
            c,
            h,
            "group",
            values={
                "count": 30,
                "acceptor": "www.example.org/page?q=1",
                "anchor": "z",
                "useDates": True,
                "date_from": "2030-07-01",
                "date_to": "2030-07-07",
                "randomDates": True,
            },
        )
        orig = state["days"]
        assert sum(orig.values()) == 30
        state = mutate(c, h, "reroll")
        assert orig != state["days"]
        state = mutate(c, h, "append")
        state = mutate(
            c, h, "group", index=1, values={"acceptor": "example.org/2", "anchor": "y", "count": 20}
        )
        with ThreadPoolExecutor(3) as pool:
            outcomes = list(
                pool.map(
                    lambda n: c.patch(
                        "/api/cart",
                        headers=h,
                        json={"version": state["version"], "op": "group", "values": {"anchor": f"z{n}"}},
                    ).status_code,
                    range(3),
                )
            )
        assert sorted(outcomes) == [200, 409, 409]
        state = c.get("/api/cart", headers=h).json()
        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(
                    lambda _: c.post("/api/orders", headers=h, json={"version": state["version"]}).json(),
                    range(2),
                )
            )
        assert results[0]["id"] == results[1]["id"]
        items = results[0]["items"]
        assert len({i["domain"] for i in items}) == 50
        from collections import Counter

        assert Counter(i["scheduled_date"] for i in items if i["group_no"] == 1) == {
            d: n for d, n in state["days"].items() if d.startswith("2030-")
        }


def test_session_and_legacy_routes(monkeypatch):
    from datetime import timedelta
    from db import LoginSession

    with TestClient(main.app) as c:
        h = auth(c, "sessions@test.io", "secret123", True)
        r = c.get("/api/me", headers=h)
        assert r.is_success and "token" not in r.json()
        assert (
            c.patch("/api/me/theme", headers={**h, "X-CSRF-Token": ""}, json={"theme": "dark"}).status_code
            == 403
        )
        monkeypatch.setenv("ENABLE_EMAIL_LOGIN", "0")
        assert (
            c.post(
                "/api/auth/login", json={"email": "sessions@test.io", "password": "secret123"}, headers=h
            ).status_code
            == 404
        )
        assert (
            c.post(
                "/api/auth/register", json={"email": "more@test.io", "password": "secret123"}, headers=h
            ).status_code
            == 404
        )
        assert c.post("/api/auth/telegram", json={"id": 123}, headers=h).status_code in (404, 405)
        with main.SessionLocal.begin() as db:
            session = db.get(LoginSession, main.auth.digest(h["Cookie"].split("=")[1]))
            session.last_active = main.now() - timedelta(days=8)
        assert c.get("/api/me", headers=h).status_code == 401


def test_allocations_against_exhaustive_search():
    import itertools
    import random
    from collections import Counter
    from types import SimpleNamespace
    from db import Supplier, Site, Offer
    from planning import allocations

    with TestClient(main.app), main.SessionLocal() as db:
        rng = random.Random(67)
        suppliers = [Supplier(name=f"fixture-{i}", priority=i) for i in range(4)]
        sites = [Site(domain=f"optimizer-{i}.example") for i in range(6)]
        db.add_all(suppliers + sites)
        db.flush()
        for attempt in range(6):
            options = {}
            for site in sites:
                options[site.id] = {}
                for s in suppliers:
                    if rng.random() < 0.65 or not options[site.id]:
                        price = rng.randrange(1, 8)
                        options[site.id][s.id] = price
                        offer = db.get(Offer, (s.id, site.id)) or Offer(supplier_id=s.id, site_id=site.id)
                        offer.price, offer.active = price, True
                        db.add(offer)
            db.flush()
            items = [SimpleNamespace(id=i, site_id=s.id) for i, s in enumerate(sites)]
            a, b, missing = allocations(db, items)
            assert not missing and sum(p for _, p in a.values()) == sum(
                min(v.values()) for v in options.values()
            )
            active = {s for s, _ in a.values()}

            def score(choice):
                counts = Counter(choice)
                return (
                    -sum(min(counts[s], 10) for s in active),
                    sum((10 - min(counts[s], 10)) ** 2 for s in active),
                    sum(options[i.site_id][s] for i, s in zip(items, choice)),
                )

            choices = itertools.product(*(set(options[i.site_id]) & active for i in items))
            optimum = min(score(c) for c in choices if set(c) == active)
            assert score([b[i.id][0] for i in items]) == optimum
            db.query(Offer).filter(Offer.supplier_id.in_([s.id for s in suppliers])).delete()
            db.flush()
        db.rollback()


def test_balancing_quotas():
    from types import SimpleNamespace
    from collections import Counter
    from db import Supplier, Site, Offer
    from planning import allocations

    with TestClient(main.app), main.SessionLocal() as db:
        suppliers = [Supplier(name="quota" + str(n), priority=n) for n in range(5)]
        sites = [Site(domain=f"quota-{i}.example") for i in range(5)]
        db.add_all(suppliers + sites)
        db.flush()
        for i, site in enumerate(sites):
            for j, s in enumerate(suppliers):
                db.add(Offer(site_id=site.id, supplier_id=s.id, price=1 if i == j else 2))
        db.flush()
        for counts, expected in [([65, 25, 7, 3, 0], None), ([12, 10, 8, 7, 3], [8] * 5)]:
            items = [
                SimpleNamespace(id=i, site_id=sid)
                for i, sid in enumerate([s.id for s, n in zip(sites, counts) for _ in range(n)])
            ]
            a, b, missing = allocations(db, items)
            ca, cb = Counter(s for s, _ in a.values()), Counter(s for s, _ in b.values())
            assert not missing and [ca[s.id] for s in suppliers] == counts and set(ca) == set(cb)
            if expected:
                assert sorted(cb.values()) == expected
            else:
                assert min(cb.values()) >= 10
        db.rollback()


def test_google_lifecycle_and_finance(monkeypatch):
    import sheets
    from db import Assignment, Audit

    external = {}

    class MockGoogle:
        def __init__(self, db):
            pass

        def find(self, key):
            return external.get(key)

        def folder(self, path):
            return "fixture-folder"

        def create(self, b, parent):
            assert b.id not in external
            external[b.id] = "fixture-file"
            raise TimeoutError("simulated lost response")

        def initialize(self, b, items):
            external["rows"] = [([], sheets.HEADERS)] + [([a.row_key], list(a.original)) for a in items]
            return 0

        def read(self, b):
            return external["rows"]

    monkeypatch.setattr(sheets, "Google", MockGoogle)
    with TestClient(main.app) as c:
        u = auth(c, "sheets@test.io", "secret123", True)
        a = auth(c, "admin@test.io", "adminpass1")
        o = fixture_order(c, u, 3)
        oid = o["id"]
        pay(c, u, a, o, "ae" * 32, monkeypatch)
        path = f"/api/admin/orders/{oid}"
        plan = c.get(path + "/plans", headers=a).json()
        req = {"algorithm": "B", "digest": plan["plans"]["B"]["digest"]}
        batch = c.post(path + "/allocate", headers=a, json=req).json()[0]
        bid = batch["id"]
        assert c.post(path + "/allocate", headers=a, json=req).json()[0]["id"] == bid
        with main.SessionLocal() as db:
            with pytest.raises(TimeoutError):
                sheets.prepare(db, bid)
            db.rollback()
            sheets.prepare(db, bid)
            db.commit()
            sheets.prepare(db, bid)
            rows = external["rows"]
            assert len(rows) == 4 and all(len(r) == 5 for _, r in rows)
            sheets.sync(db, bid)
            db.commit()
            count = (
                lambda: db.query(Audit).filter(Audit.action.in_(("sheet.structure", "sheet.row"))).count()
            )
            before = count()
            rows.append(([], ["reserve.test", "", "", "", ""]))
            sheets.sync(db, bid)
            db.commit()
            assert count() == before
            item = db.query(Assignment).filter_by(batch_id=bid).order_by(Assignment.row_no).first()
            original = list(item.original)
            rows[1][1][0] = "changed.example"
            rows[1][1][4] = "Done"
            sheets.sync(db, bid)
            db.commit()
            assert item.disputed and item.original == original and count() == before + 1
            sheets.sync(db, bid)
            db.commit()
            assert count() == before + 1
            rows[1][1][0] = original[0]
            for _, r in rows[1:4]:
                r[4] = " Done "
            sheets.sync(db, bid)
            db.commit()
            assert db.get(main.Order, oid).status == "done"
            rows[2][1][:] = [""] * 5
            sheets.sync(db, bid)
            db.commit()
            assert db.get(main.Order, oid).status == "done"
        bp = "/api/admin/batches/" + bid
        assert c.patch(bp + "/handoff", headers=a, json={"handed": True}).json()["payout_amount"] is None
        result = c.put(bp + "/payout", headers=a, json={"tx_hash": "10" * 32}).json()
        assert Decimal(str(result["payout_amount"])) == 15
        result = c.patch(bp + "/handoff", headers=a, json={"handed": False}).json()
        assert not result["handed_at"] and result["payout_hash"] == "10" * 32
        assert not c.put(bp + "/payout", headers=a, json={"tx_hash": "10" * 32}).json()["handed_at"]
        assert c.put(bp + "/payout", headers=a, json={"tx_hash": ""}).status_code == 422
        report = c.get(f"/api/orders/{oid}/report", headers=u)
        assert (
            report.is_success and "fixture-file" not in report.text and "changed.example" not in report.text
        )
        assert c.get(f"/api/orders/{oid}/report", headers=a).status_code == 404
        assert "supplier" not in c.get(f"/api/orders/{oid}", headers=u).text


def test_import_exclusions_and_projects(monkeypatch):
    from planning import exclude_ids
    from io import BytesIO
    from openpyxl import Workbook
    import base64

    with TestClient(main.app) as c:
        a = auth(c, "admin@test.io", "adminpass1")
        h = auth(c, "import@test.io", "secret123", True)
        other = auth(c, "otherimport@test.io", "secret123", True)
        wb = Workbook()
        sheet = wb.active
        for r in (("anchor", "URL", "Count"), ("пример", "domain.test/a/", 2), ("=1+1", "domain.test", 1)):
            sheet.append(r)
        buf = BytesIO()
        wb.save(buf)
        req = {"mode": "auto", "xlsx": base64.b64encode(buf.getvalue()).decode()}
        preview = c.post("/api/cart/import-preview", headers=h, json=req).json()
        assert len(preview["rows"]) == 1 and "3" in preview["errors"][0]
        o = fixture_order(c, h, 2, acceptor="https://www.Domain.test/a/?q=1#h")
        pay(c, h, a, o, "1a" * 32, monkeypatch)
        uid = c.get("/api/me", headers=h).json()["id"]
        other_id = c.get("/api/me", headers=other).json()["id"]
        with main.SessionLocal() as db:
            assert len(exclude_ids(db, uid, "domain.test")) == 2
            assert len(exclude_ids(db, uid, "http://domain.test/a/?q=1")) == 2
            assert not exclude_ids(db, uid, "domain.test/a?q=1") and not exclude_ids(
                db, other_id, "domain.test"
            )
        project = c.post("/api/projects", headers=h, json={"name": "Private", "anchors": ["a"]}).json()
        for headers in (other, a):
            assert (
                c.put(f"/api/projects/{project['id']}", headers=headers, json={"name": "other"}).status_code
                == 404
            )
            assert "Private" not in c.get("/api/projects", headers=headers).text
            assert c.get(f"/api/orders/{o['id']}/progress", headers=headers).status_code == 404
        assert c.get(f"/api/orders/{o['id']}/report?format=xlsx", headers=h).content.startswith(b"PK")


def test_encrypted_restore(tmp_path, monkeypatch):
    import sqlite3
    from cryptography.fernet import Fernet
    from backup import backup, restore
    from migrate import migrate
    from sqlalchemy import create_engine

    key = tmp_path / "key"
    key.write_bytes(Fernet.generate_key())
    monkeypatch.setenv("BACKUP_KEY_FILE", str(key))
    url = "sqlite:///" + str(tmp_path / "src.db")
    engine = create_engine(url)
    migrate(engine)
    migrate(engine)
    engine.dispose()
    with sqlite3.connect(tmp_path / "src.db") as db:
        db.execute("INSERT INTO users (id,is_admin) VALUES (17,0)")
        db.execute(
            "INSERT INTO sessions(token_hash,user_id,created_at,last_active,expires_at) VALUES ('fixture',17,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"
        )
    encrypted = backup(url, tmp_path / "bk", "hourly")
    dest = tmp_path / "restored.db"
    restore("sqlite:///" + str(dest), encrypted)
    assert not encrypted.read_bytes().startswith(b"SQLite")
    with sqlite3.connect(dest) as db:
        assert db.execute("SELECT id FROM users").fetchall() == [(17,)]
        assert db.execute("SELECT count(*) FROM sessions").fetchone() == (0,)
    with pytest.raises(ValueError):
        restore("sqlite:///" + str(dest), encrypted)


def test_reminders_and_job_retries(monkeypatch):
    from datetime import timedelta
    from db import Cart, Job, User
    from jobs import dispatch

    calls = []
    monkeypatch.setattr(tg, "call", lambda method, payload: calls.append((method, payload)))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "offline")
    with TestClient(main.app) as c:
        h = auth(c, "reminders@test.io", "secret123", True)
        uid = c.get("/api/me", headers=h).json()["id"]
        with main.SessionLocal.begin() as db:
            db.get(User, uid).telegram_id = "918"
        mutate(c, h, "mode", mode="auto")
        assert c.patch("/api/me/reminders", headers=h, json={"enabled": True}).is_success
        state = mutate(c, h, "group", values={"acceptor": "reminder.test", "anchor": "private"})
        with main.SessionLocal.begin() as db:
            cart = db.get(Cart, uid)
            key = f"reminder:{uid}:{cart.version}"
            job = db.get(Job, key)
            assert job
            assert dispatch(db, job) == "defer"
            cart.last_interaction = main.now() - timedelta(hours=2)
            db.flush()
            old = db.get(Job, f"reminder:{uid}:{cart.version-1}")
            dispatch(db, old)
            assert not calls
            job.due = main.now() - timedelta(days=3)
        main.worker.tick()
        main.worker.tick()
        assert len([p for m, p in calls if p.get("chat_id") == "918"]) == 1
        assert all("private" not in repr(p) for _, p in calls)
        same = mutate(c, h, "group", values={"anchor": "private"})
        assert state["version"] == same["version"]
        new = mutate(c, h, "group", values={"anchor": "private2"})
        assert new["version"] > same["version"]
        assert c.patch("/api/me/reminders", headers=h, json={"enabled": False}).is_success
        n = len(calls)
        with main.SessionLocal.begin() as db:
            dispatch(db, db.get(Job, f"reminder:{uid}:{new['version']}"))
        assert len(calls) == n


def test_google_oauth_state_and_chunks(monkeypatch):
    from cryptography.fernet import Fernet
    from types import SimpleNamespace
    from urllib.parse import urlparse, parse_qs
    from db import Integration
    import sheets

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "fixture-client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "fixture-secret")
    monkeypatch.setenv("GOOGLE_ENCRYPTION_KEY", Fernet.generate_key().decode())
    with TestClient(main.app) as c:
        a = auth(c, "admin@test.io", "adminpass1")
        link = c.post("/api/admin/google/connect", headers=a).json()["url"]
        p = parse_qs(urlparse(link).query)
        assert p["scope"] == [sheets.SCOPE] and p["access_type"] == ["offline"]
        fake = SimpleNamespace(
            status_code=200,
            json=lambda: {"refresh_token": "fixture-refresh"},
            raise_for_status=lambda: None,
        )
        monkeypatch.setattr(sheets.httpx, "post", lambda *args, **kw: fake)
        cb = "/api/admin/google/callback"
        assert c.get(cb + "?code=x&state=no", headers=a).status_code == 403
        target = cb + "?code=x&state=" + p["state"][0]
        assert c.get(target, headers=a, follow_redirects=False).status_code == 303
        assert c.get(target, headers=a, follow_redirects=False).status_code == 403
        with main.SessionLocal() as db:
            value = db.get(Integration, "google").encrypted_token
            assert (
                value != "fixture-refresh" and sheets.cipher().decrypt(value.encode()) == b"fixture-refresh"
            )
        assert not c.post("/api/admin/google/disconnect", headers=a).json()["connected"]
    google = object.__new__(sheets.Google)
    batches = []
    marks = {}

    def request(method, url, **kwargs):
        if method == "GET":
            return {"sheets": [{"properties": {"sheetId": 33}}]}
        if url.endswith(":search"):
            key = kwargs["json"]["dataFilters"][0]["developerMetadataLookup"]["metadataKey"]
            return {
                "matchedDeveloperMetadata": [
                    {"developerMetadata": {"metadataValue": v}} for v in marks.get(key, [])
                ]
            }
        reqs = kwargs["json"]["requests"]
        batches.append(reqs)
        for r in reqs:
            if "createDeveloperMetadata" in r:
                m = r["createDeveloperMetadata"]["developerMetadata"]
                marks.setdefault(m["metadataKey"], []).append(m["metadataValue"])
        return {}

    google.request = request
    assignments = [
        SimpleNamespace(row_key=str(i), original=["a.com", "=a", "https://t.test", "2030-01-01", ""])
        for i in range(1001)
    ]
    b = SimpleNamespace(file_id="fixture")
    assert google.initialize(b, assignments) == 33 and len(marks["sitewide_row"]) == 1001
    cells = [row for batch in batches for r in batch for row in r.get("updateCells", {}).get("rows", [])]
    assert len(cells) == 1002 and all(len(row["values"]) == 5 for row in cells)
    assert cells[1]["values"][1]["userEnteredValue"] == {"stringValue": "=a"}
    size = len(batches)
    google.initialize(b, assignments)
    assert len(batches) == size


def test_promo_disabled_and_redemption():
    import promos
    from db import PromoCode

    with TestClient(main.app), main.SessionLocal() as db:
        db.add(PromoCode(code="fixture", active=True, percentage=True, value=25, max_uses=1, cap=5))
        db.flush()
        assert promos.possible_discount(db, "fixture", 99, Decimal(100)) == 0
        assert promos.possible_discount(db, "fixture", 99, Decimal(100), True) == 5
        db.get(PromoCode, "fixture").expires_at = main.now()
        assert promos.possible_discount(db, "fixture", 99, Decimal(100), True) == 0
        db.rollback()


def test_multi_supplier_progress_payout_and_reassignment(monkeypatch):
    from db import Assignment, Batch, Offer, Supplier, OrderItem
    import sheets

    with TestClient(main.app) as c:
        u = auth(c, "packages@test.io", "secret123", True)
        a = auth(c, "admin@test.io", "adminpass1")
        o = fixture_order(c, u, 3)
        oid = o["id"]
        pay(c, u, a, o, "ad" * 32, monkeypatch)
        with main.SessionLocal.begin() as db:
            items = db.query(OrderItem).filter_by(order_id=oid).order_by(OrderItem.id).all()
            for k, item in enumerate(items):
                s = Supplier(name=f"matrix-{k}")
                db.add(s)
                db.flush()
                db.add(Offer(site_id=item.site_id, supplier_id=s.id, price=Decimal("3.45")))
        path = f"/api/admin/orders/{oid}"
        plan = c.get(path + "/plans", headers=a).json()["plans"]["A"]
        parts = c.post(
            path + "/allocate", headers=a, json={"algorithm": "A", "digest": plan["digest"]}
        ).json()
        assert len(parts) == 3
        for b in parts:
            finance = c.get("/api/admin/finance?supplier_id=" + str(b["supplier_id"]), headers=a).json()
            assert Decimal(str(finance["revenue"])) == Decimal(str(o["total"])) / 3
            assert Decimal(str(finance["cost"])) == Decimal("3.45")
            assert set(finance["suppliers"]) == {str(b["supplier_id"])}
        first = parts[0]
        with main.SessionLocal.begin() as db:
            for n, b in enumerate(parts):
                batch = db.get(Batch, b["id"])
                row = db.query(Assignment).filter_by(batch_id=batch.id).one()
                batch.initialized = True
                observed = list(row.original)
                observed[4] = "Done"
                sheets.apply_observations(db, batch, [([], sheets.HEADERS), ([row.row_key], observed)])
                assert db.get(main.Order, oid).status == ("done" if n == 2 else "in_progress")
                if n == 0:
                    iid = row.item_id
        alt = c.get(f"/api/admin/items/{iid}/alternatives", headers=a).json()
        new = c.post(
            f"/api/admin/items/{iid}/reassign",
            headers=a,
            json={
                **alt["options"][0],
                "expected_key": alt["key"],
                "reason": "гарантийная замена",
                "incurred": 2,
            },
        )
        assert new.is_success, new.text
        new = new.json()
        assert new["id"] != first["id"] and c.get(path, headers=a).json()["status"] == "done"
        for b in (first, new):
            assert c.put(
                "/api/admin/batches/" + b["id"] + "/payout",
                headers=a,
                json={"tx_hash": ("af" if b == first else "bf") * 32},
            ).is_success
        assert (
            c.put(
                "/api/admin/batches/" + parts[1]["id"] + "/payout", headers=a, json={"tx_hash": "af" * 32}
            ).status_code
            == 409
        )
        with main.SessionLocal.begin() as db:
            old = db.get(Batch, first["id"])
            history = db.query(main.fulfillment.AssignmentHistory).filter_by(batch_id=old.id).one()
            observed = list(history.original)
            observed[4] = "Done"
            sheets.apply_observations(db, old, [([], sheets.HEADERS), ([history.row_key], observed)])
            assert db.get(OrderItem, iid).status == "pending"


def test_bulk_report_and_import_limit(monkeypatch):
    import csv, io
    from db import OrderItem, Order, Site

    with TestClient(main.app) as c:
        h = auth(c, "report@test.io", "secret123", True)
        uid = c.get("/api/me", headers=h).json()["id"]
        with main.SessionLocal.begin() as db:
            site = db.query(Site).first()
            order = Order(
                user_id=uid,
                mode="groups",
                status="done",
                links_count=1003,
                price_per_link=10,
                total=10030,
                pay_amount=10030,
                paid_at=main.now(),
            )
            db.add(order)
            db.flush()
            oid = order.id
            db.execute(
                main.insert(OrderItem),
                [
                    dict(
                        order_id=oid,
                        group_no=1,
                        site_id=site.id,
                        acceptor="https://target.test",
                        anchor=" =example",
                        status="placed",
                    )
                    for _ in range(1003)
                ],
            )
        r = c.get(f"/api/orders/{oid}/report", headers=h)
        assert r.is_success
        rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
        assert len(rows) == 1004 and rows[1][2] == "' =example"
        assert len(c.get(f"/api/orders/{oid}/progress?page=21", headers=h).json()["items"]) == 3
        assert (
            c.post(
                "/api/cart/import-preview",
                headers=h,
                json={"mode": "groups", "text": "a\thttps://a.test\n" * 202},
            ).status_code
            == 422
        )


def test_reminder_activity_and_confirmed_receipt_guards():
    from types import SimpleNamespace
    from datetime import datetime

    event = {
        "address": "a614f803b6fd780986a42c78ec9c7f77e6ded13c",
        "topics": [tron.TRANSFER, "00" * 32, "00" * 12 + "01" * 20],
        "data": format(1000000, "064x"),
    }
    order = SimpleNamespace(
        wallet=tron.base58_address("01" * 20),
        contract=tron.USDT_CONTRACT,
        network="TRC20",
        pay_amount=Decimal("1"),
        created_at=datetime(2020, 1, 1),
    )
    tx = "ab" * 32
    receipt = {"id": tx, "log": [event], "blockTimeStamp": 1700000000000, "receipt": {"result": "SUCCESS"}}
    order.wallet = tron.base58_address("02" * 20)
    assert tron.inspect_receipt(receipt, tx, order) == "wrong_recipient"
    assert (
        tron.inspect_receipt({**receipt, "log": [{**event, "address": "11" * 20}]}, tx, order)
        == "wrong_token"
    )
    order.network = "other"
    assert tron.inspect_receipt(receipt, tx, order) == "wrong_token"


def test_legacy_invoice_keeps_amount_and_wallet(monkeypatch):
    from db import Order

    with TestClient(main.app) as c:
        u = auth(c, "legacy@test.io", "secret123", True)
        a = auth(c, "admin@test.io", "adminpass1")
        uid = c.get("/api/me", headers=u).json()["id"]
        with main.SessionLocal.begin() as db:
            o = Order(
                user_id=uid,
                mode="auto",
                links_count=1,
                total=15,
                pay_amount=Decimal("15.123"),
                price_per_link=15,
            )
            db.add(o)
            db.flush()
            oid = o.id
        r = c.get(f"/api/orders/{oid}", headers=u).json()
        assert r["wallet"] is None and r["pay_amount"] == "15.123"
        wallet = tron.base58_address("55" * 20)
        url = f"/api/admin/orders/{oid}/legacy-wallet"
        assert c.put(url, headers=a, json={"wallet": wallet, "reason": "fixture record"}).is_success
        monkeypatch.setattr(main, "WALLET", "other")
        assert c.get(f"/api/orders/{oid}", headers=u).json()["wallet"] == wallet
        assert c.put(url, headers=a, json={"wallet": wallet, "reason": "changed"}).status_code == 409


def test_login_ttl_username_and_cancellation(monkeypatch):
    from db import Challenge
    from datetime import timedelta

    monkeypatch.setenv("TELEGRAM_BOT_NAME", "fixture")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "offline")
    with TestClient(main.app) as c:
        c.headers["Origin"] = main.auth.ORIGIN

        def start():
            c.headers["X-CSRF-Token"] = c.get("/api/config").json()["csrf"]
            link = c.post("/api/auth/challenge").json()
            c.headers["X-CSRF-Token"] = link["csrf"]
            return link["link"].split("=")[1]

        token = start()
        with main.SessionLocal.begin() as db:
            db.get(Challenge, main.auth.digest(token)).expires_at = main.now() - timedelta(seconds=1)
        assert not tg.bind_challenge(token, {"id": 1234})
        assert c.post("/api/auth/challenge/poll").status_code == 410
        token = start()
        assert c.post("/api/auth/challenge/cancel").is_success and not tg.bind_challenge(
            token, {"id": 1234}
        )
        ids = []
        for name in ("first", "second"):
            token = start()
            sender = {"id": 1234, "username": name, "first_name": "T"}
            assert tg.bind_challenge(token, sender) and tg.bind_challenge(token, sender, confirm=True)
            data = c.post("/api/auth/challenge/poll").json()
            assert data["user"]["telegram_username"] == name
            ids.append(data["user"]["id"])
            c.headers["X-CSRF-Token"] = data["csrf"]
            old = c.cookies.get(main.auth.SESSION)
            c.post("/api/auth/logout")
            assert c.get("/api/me", headers={"Cookie": "sitewide_session=" + old}).status_code == 401
        assert ids[0] == ids[1]


def test_global_auto_matching_and_eligibility():
    from db import Site, Offer, Supplier
    from planning import auto_sites

    with TestClient(main.app), main.SessionLocal() as db:
        sup = Supplier(name="matching")
        db.add(sup)
        db.flush()
        for i in range(3):
            site = Site(
                domain=f"matching-{i}.example",
                category="matching",
                country="fixture-only" if i == 0 else "alt",
            )
            db.add(site)
            db.flush()
            db.add(Offer(supplier_id=sup.id, site_id=site.id, price=[1, 2, 100][i]))
        db.flush()
        groups = [
            main.Group(acceptor="target.test", anchor="w", filters={"q": "matching-"}),
            main.Group(acceptor="target.test", anchor="x", filters={"country": "fixture-only"}),
        ]
        for whole in (True, False):
            rows = auto_sites(db, groups, -1, Decimal(10), 77, whole)
            assert [db.get(Site, s).domain for _, _, s in rows] == [
                "matching-1.example",
                "matching-0.example",
            ]
        groups[0].count = 2
        from fastapi import HTTPException

        with pytest.raises(HTTPException, match="2 из 3"):
            auto_sites(db, groups, -1, Decimal(10), 1)
        db.rollback()


def test_shared_supplier_transfer_and_limit(monkeypatch):
    from db import Batch, Order, Supplier

    with TestClient(main.app) as c:
        a = auth(c, "admin@test.io", "adminpass1")
        with main.SessionLocal.begin() as db:
            uid = c.get("/api/me", headers=a).json()["id"]
            s = Supplier(name="payout fixture")
            db.add(s)
            db.flush()
            parts = []
            from datetime import date

            for n in (1, 2, 3):
                order = Order(
                    user_id=uid,
                    mode="auto",
                    status="done",
                    links_count=n,
                    total=15 * n,
                    pay_amount=15 * n,
                    price_per_link=15,
                    paid_at=main.now(),
                )
                db.add(order)
                db.flush()
                parts.append(
                    main.fulfillment.new_batch(db, order.id, s.id, "A", date(2030, 12, 1), n, 3 * n).id
                )
            numbers = [db.get(Batch, bid).file_number for bid in parts]
            assert len(set(numbers)) == 3
        tx = {"tx_hash": "d0" * 32}
        resp = c.put(
            "/api/admin/batches/" + parts[0] + "/payout",
            headers=a,
            json={**tx, "amount": "4", "transfer_total": "10"},
        )
        assert resp.is_success, resp.text
        resp = c.put("/api/admin/batches/" + parts[1] + "/payout", headers=a, json={**tx, "amount": "6"})
        assert (
            resp.is_success
            and resp.json()["related"] == [parts[0]]
            and Decimal(str(resp.json()["accounted"])) == 10
        )
        assert (
            c.put(
                "/api/admin/batches/" + parts[2] + "/payout", headers=a, json={**tx, "amount": "1"}
            ).status_code
            == 409
        )


def test_catalog_snapshot_and_repeat(monkeypatch):
    from db import Site

    with TestClient(main.app) as c:
        a = auth(c, "admin@test.io", "adminpass1")
        h = auth(c, "identity@test.io", "secret123", True)
        o = fixture_order(c, h, 1)
        pay(c, h, a, o, "df" * 32, monkeypatch)
        path = f"/api/orders/{o['id']}"
        domain = o["items"][0]["domain"]
        with main.SessionLocal() as db:
            sid = db.query(Site.id).filter_by(domain=domain).scalar()
        assert c.patch(
            f"/api/admin/sites/{sid}", headers=a, json={"domain": "renamed-catalog.example"}
        ).is_success
        assert c.get(path, headers=h).json()["items"][0]["domain"] == domain
        assert c.get(f"/api/admin/orders/{o['id']}/plans", headers=a).json()["missing"]
        v = c.get("/api/cart", headers=h).json()["version"]
        assert c.post(path + "/repeat", headers=h, json={"mode": "copy", "version": v}).status_code == 409
        r = c.post(path + "/repeat", headers=h, json={"mode": "targets", "version": v})
        assert r.is_success and r.json()["count"] == 1 and r.json()["groups"][0]["exclude"]


def test_approved_google_replacement_does_not_create_catalog_entry(monkeypatch):
    from db import Assignment, Batch, Site
    import sheets

    with TestClient(main.app) as c:
        u = auth(c, "replace@test.io", "secret123", True)
        a = auth(c, "admin@test.io", "adminpass1")
        o = fixture_order(c, u, 1)
        oid = o["id"]
        pay(c, u, a, o, "df" * 31 + "ef", monkeypatch)
        path = f"/api/admin/orders/{oid}"
        req = c.get(path + "/plans", headers=a).json()["plans"]["A"]
        bid = c.post(
            path + "/allocate", headers=a, json={"algorithm": "A", "digest": req["digest"]}
        ).json()[0]["id"]
        iid = o["items"][0]["id"]
        with main.SessionLocal.begin() as db:
            row = db.get(Assignment, iid)
            cells = list(row.original)
            cells[0], cells[4] = "observed-only.example", "Done"
            observed = [([], sheets.HEADERS), ([row.row_key], cells)]
            sheets.apply_observations(db, db.get(Batch, bid), observed)
        assert "observed-only.example" not in c.get(f"/api/orders/{oid}", headers=u).text
        r = c.patch(
            f"/api/admin/items/{iid}",
            headers=a,
            json={"domain": "observed-only.example", "confirm_file_change": True},
        )
        assert r.is_success, r.text
        with main.SessionLocal.begin() as db:
            assert db.query(Site).filter_by(domain="observed-only.example").first() is None
            sheets.apply_observations(db, db.get(Batch, bid), observed)
        out = c.get(f"/api/orders/{oid}", headers=u).json()
        assert (
            out["items"][0]["domain"] == "observed-only.example"
            and out["items"][0]["original_domain"] == o["items"][0]["domain"]
            and out["status"] == "done"
        )


def test_manual_quantities_checkout_allocation_and_repeat(monkeypatch):
    from collections import Counter
    from db import Assignment, OrderItem

    with TestClient(main.app) as c:
        u = auth(c, "quantities@test.io", "manual1234", True)
        a = auth(c, "admin@test.io", "adminpass1")
        mutate(c, u, "mode", mode="groups")
        site_ids = [s["id"] for s in c.get("/api/sites", headers=u).json()["items"][:2]]
        mutate(c, u, "group", values={"acceptor": "target.example", "anchor": "Анкор"})
        for sid, qty in zip(site_ids, (30, 20)):
            last = mutate(c, u, "selection", ids=[sid], quantity=qty)
        assert (last["unique"], last["count"], sum(last["days"].values())) == (2, 50, 50)
        for qty in (-1, 1.5, True, "2", 500001):
            assert (
                c.patch(
                    "/api/cart",
                    headers=u,
                    json={
                        "op": "selection",
                        "ids": site_ids[:1],
                        "quantity": qty,
                        "version": last["version"],
                    },
                ).status_code
                == 422
            )
        mutate(c, u, "selection", ids=site_ids)
        mutate(c, u, "append")
        copied = mutate(c, u, "copy", source=0, index=1)
        assert copied["count"] == 100 and copied["unique"] == 2
        cart = mutate(c, u, "remove", index=1)
        order = c.post("/api/orders", headers=u, json={"version": cart["version"]}).json()
        assert Decimal(order["total"]) == 750
        oid = order["id"]
        assert c.post("/api/orders", headers=u, json={"version": cart["version"]}).json()["id"] == oid
        monkeypatch.setattr(tron, "verify", lambda *args: "verified")
        tx = {"tx_hash": "d3" * 32}
        assert c.post(f"/api/orders/{oid}/payment", json=tx, headers=u).status_code == 200
        assert any(o["id"] == oid for o in c.get("/api/admin/review-queue", headers=a).json())
        assert c.post(f"/api/admin/orders/{oid}/payment/confirm", json=tx, headers=a).status_code == 200
        plans = c.get(f"/api/admin/orders/{oid}/plans", headers=a).json()
        for plan in plans["plans"].values():
            assert len(plan["positions"]) == 50
        assert c.post(
            f"/api/admin/orders/{oid}/allocate",
            headers=a,
            json={"algorithm": "B", "digest": plans["plans"]["B"]["digest"]},
        ).is_success
        with main.SessionLocal() as db:
            items = db.query(OrderItem).filter_by(order_id=oid).all()
            assert Counter(i.site_id for i in items) == dict(zip(site_ids, (30, 20)))
            rows = db.query(Assignment).filter(Assignment.item_id.in_([i.id for i in items])).all()
            assert len({r.row_key for r in rows}) == 50
            assert all(i.scheduled_date for i in items)
        version = c.get("/api/cart", headers=u).json()["version"]
        assert c.post(
            f"/api/orders/{oid}/repeat",
            headers=u,
            json={"mode": "copy", "version": version, "replace": True},
        ).is_success
        assert c.get("/api/cart", headers=u).json()["count"] == 50


def test_catalog_assignment_removal_and_legacy_cart():
    from selections import assignments
    from shopping import group, apply_change, Change

    with main.SessionLocal() as db:
        data = {"mode": "sites", "groups": [group(), group(), group()], "siteIds": [10, 20, 30, 40]}
        assert list(assignments(data)) == [(0, 10, 1), (1, 20, 1), (2, 30, 1), (0, 40, 1)]
        data["quantities"] = {"10": 7, "20": 2, "30": 8}
        prior = list(assignments(data))
        data = apply_change(db, data, Change(op="drop", ids=[10], index=0, version=0))
        assert list(assignments(data)) == [row for row in prior if row[:2] != (0, 10)]
        data = apply_change(db, data, Change(op="drop", ids=[20], index=1, version=0))
        assert list(assignments(data)) == [row for row in prior if row[:2] not in {(0, 10), (1, 20)}]


def test_catalog_pricelist_atomicity_status_finance_and_privacy():
    from db import Supplier

    with TestClient(main.app) as c:
        a = auth(c, "admin@test.io", "adminpass1")
        u = auth(c, "catalog-fix@test.io", "catalog123", True)

        def post(path, data):
            return c.post("/api/admin/" + path, headers=a, json=data)

        def sites():
            return c.get("/api/sites?q=fix-offer", headers=u).json()["items"]

        assert post(
            "sites/import", {"text": "website;DR;GEO\nHTTPS://www.fix-offer.example/a;39;FR"}
        ).is_success
        assert sites() == []
        key = "price-import-atomic-001"
        body = {"name": "Проверка импорта", "request_key": key, "offers": {"text": "missing.example;3"}}
        assert post("suppliers", body).status_code == 422
        with main.SessionLocal() as db:
            assert not db.query(Supplier).filter_by(name=body["name"]).first()
        body["offers"] = {"text": "website;price\nfix-offer.example;3.75"}
        s = post("suppliers", body).json()
        assert post("suppliers", body).json()["id"] == s["id"]
        row = sites()[0]
        assert (
            row["dr"] == 39
            and row["country"] == "FR"
            and set(row) == {"id", "domain", "dr", "country", "selected", "quantity"}
        )
        assert c.get("/api/sites?q=fix-offer&country=US,FR&category=hidden", headers=u).json()["total"] == 1
        cat = c.get("/api/admin/catalog?search=fix-offer", headers=a).json()
        assert cat["items"][0]["supplier_count"] == 1 and cat["items"][0]["available"]
        assert post("sites/import", {"text": "spare-price.example;40;DE"}).is_success
        assert post(
            f"suppliers/{s['id']}/offers",
            {"text": "spare-price.example;6", "apply": True, "remove_missing": True},
        ).is_success
        assert not sites()
        assert post(
            f"suppliers/{s['id']}/offers", {"text": "fix-offer.example;3.75", "apply": True}
        ).is_success
        assert len(sites()) == 1
        assert (
            post("catalog/deactivate", {"search": "fix-offer", "all": True, "ids": []}).json()["removed"]
            == 1
        )
        assert not sites()
        for path in ("review-queue", "order-list", "finance?supplier_id=1", "catalog"):
            assert c.get("/api/admin/" + path, headers=u).status_code in (401, 403)
        assert c.get("/api/admin/finance?supplier_id=" + str(s["id"]), headers=a).json()["revenue"] == 0


def test_telegram_update_dedup_and_safe_errors(monkeypatch):
    import httpx, logging, socket, ssl

    sent = []
    monkeypatch.setenv("SUPPORT_CONTACT", "@vargaann")
    monkeypatch.setattr(tg, "send", lambda uid, text, **kw: sent.append(text))

    def update(n, text):
        return {
            "update_id": n,
            "message": {"chat": {"type": "private", "id": 123}, "from": {"id": 123}, "text": text},
        }

    with TestClient(main.app):
        msg = update(76541, "/start")
        tg.process_update(msg)
        tg.process_update(msg)
        assert len(sent) == 1
        tg.process_update(update(76542, "/start malformed"))
        assert len(sent) == 2 and "вход" in sent[-1] and "/price" not in sent[-1]
        for i, cmd in enumerate(("/start support", "/support")):
            tg.process_update(update(76543 + i, cmd))
            assert "https://t.me/vargaann" in sent[-1]
        monkeypatch.setattr(tg, "handle", lambda _: 1 / 0)
        tg.process_update(update(76546, "/start"))
        for code in (401, 409, 429):
            fake = httpx.Response(
                code,
                json={
                    "error_code": code,
                    "parameters": {"retry_after": 33},
                    "description": "secret-payload",
                },
            )
            monkeypatch.setattr(httpx, "post", lambda *a, **k: fake)
            with pytest.raises(tg.TelegramError) as err:
                tg.call("getUpdates", {})
            assert tg.diagnosis(err.value)[1:] == (code, 33)
            assert "secret-payload" not in str(err.value)
        assert tg.diagnosis(httpx.ConnectTimeout("redacted"))[0] == "timeout"
        assert tg.diagnosis(socket.gaierror())[0] == "dns"
        assert tg.diagnosis(ssl.SSLError())[0] == "tls"
        monkeypatch.setenv("SUPPORT_CONTACT", "https://t.me.evil.example/test")
        assert tg.support_url() is None


def test_cart_selection_paging_xlsx_and_visible_filters():
    from io import BytesIO
    from openpyxl import Workbook, load_workbook
    import base64

    with TestClient(main.app) as c:
        u = auth(c, "pages@test.io", "catalog123", True)
        mutate(c, u, "mode", mode="sites")
        sites = c.get("/api/sites?limit=100", headers=u).json()["items"]
        for site in sites[:10]:
            mutate(c, u, "selection", ids=[site["id"]], quantity=10)
        before = mutate(c, u, "selection", selected=True)
        assert before["count"] == before["unique"] + 90 and before["unique"] > 50
        first = c.get("/api/cart/selected", headers=u).json()
        more = c.get("/api/cart/selected?page=2", headers=u).json()
        assert len(first["items"]) == 50 and len(more["items"]) == before["unique"] - 50
        assert sum(r["quantity"] for r in first["items"] + more["items"]) == before["count"]
        mutate(c, u, "mode", mode="auto")
        template = c.get("/api/cart/template?mode=auto", headers=u)
        assert list(next(load_workbook(BytesIO(template.content)).active.values)) == [
            "anchor",
            "URL",
            "Count",
        ]

        def upload(rows):
            wb = Workbook()
            for row in rows:
                wb.active.append(row)
            buf = BytesIO()
            wb.save(buf)
            version = c.get("/api/cart", headers=u).json()["version"]
            return c.patch(
                "/api/cart",
                headers=u,
                json={
                    "op": "import_file",
                    "version": version,
                    "xlsx": base64.b64encode(buf.getvalue()).decode(),
                },
            )

        bad = upload([["anchor", "URL", "Count"], ["one", "one.example", 2], ["=1+1", "two.example", 3]])
        assert bad.status_code == 422 and "Строка 3" in bad.text
        assert not c.get("/api/cart", headers=u).json()["groups"][0]["anchor"]
        good = upload([["anchor", "URL", "Count"], ["one", "one.example"], ["two", "two.example", 5]])
        assert [g["count"] for g in good.json()["groups"]] == [0, 5]
        assert c.post("/api/orders", headers=u, json={"version": good.json()["version"]}).status_code == 422


def test_polling_distinct_login_responses(monkeypatch):
    arg = "x" * 32
    replies = []
    monkeypatch.setattr(tg, "send", lambda uid, text, **kw: replies.append(text))
    monkeypatch.setattr(tg, "call", lambda *a: True)
    monkeypatch.setattr(tg, "bind_challenge", lambda token, sender, confirm=False: token == arg)
    sender = {"id": 941}
    msg = {"chat": {"type": "private", "id": 941}, "from": sender}
    for cmd in ("/start", "/start " + arg, "/start " + "z" * 32):
        tg.handle({"message": {**msg, "text": cmd}})
    tg.handle({"callback_query": {"id": "offline", "message": msg, "from": sender, "data": "login:" + arg}})
    assert (
        len(replies) == 4
        and "/site" in replies[0]
        and "Подтвердите" in replies[1]
        and "ещё раз" in replies[2]
        and "вернуться" in replies[3]
    )


def test_poller_singleton_restart_and_failed_update(monkeypatch, caplog):
    import threading
    from db import Job

    with TestClient(main.app):
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "offline-poller-fixture")
        waiting = threading.Event()
        release = threading.Event()
        offsets = []
        actions = []

        def fetch(method, payload, timeout):
            offsets.append(payload["offset"])
            if len(offsets) == 1:
                waiting.set()
                assert release.wait(5)
                return [{"update_id": 34501}, {"update_id": 34502}, {"update_id": 34503}]
            tg.stopping.set()
            return []

        def handle(update):
            actions.append(update["update_id"])
            if update["update_id"] == 34502:
                raise ValueError("private message")

        monkeypatch.setattr(tg, "call", fetch)
        monkeypatch.setattr(tg, "handle", handle)
        thread = threading.Thread(target=tg.run_bot)
        thread.start()
        try:
            assert waiting.wait(5)
            tg.run_bot()
        finally:
            release.set()
            thread.join(6)
        assert not thread.is_alive() and actions == [34501, 34502, 34503]
        tg.stopping.clear()
        tg.run_bot()
        assert offsets == [0, 34504, 34504]
        tg.process_update({"update_id": 34503})
        assert len(actions) == 3
        assert "local_poller_exists" in caplog.text and "private message" not in caplog.text
        assert "offline-poller-fixture" not in caplog.text
