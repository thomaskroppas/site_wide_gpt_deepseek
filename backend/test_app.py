import hashlib
import hmac
import os
import time
from decimal import Decimal

os.environ.update(DATABASE_URL="sqlite:///./test.db", SECRET_KEY="test-secret-0123456789", ADMIN_EMAIL="admin@test.io", ADMIN_PASSWORD="adminpass1",
                  SEED_DEMO="1", USDT_TRC20_WALLET="TWALLET", MIN_ORDER_USD="0", TELEGRAM_BOT_TOKEN="")
if os.path.exists("test.db"):
    os.remove("test.db")

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
import tg  # noqa: E402
import tron  # noqa: E402


def auth(c, email, pwd, register=False):
    r = c.post("/api/auth/register" if register else "/api/auth/login", json={"email": email, "password": pwd})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_full_flow(monkeypatch):
    with TestClient(main.app) as c:
        assert c.get("/api/sites").status_code == 401
        u = auth(c, "Client@Mail.com", "secret123", register=True)
        sites = c.get("/api/sites", headers=u).json()
        assert len(sites) == 60
        ids = [s["id"] for s in sites[:5]]

        g = [{"acceptor": "https://a.com/1", "anchor": "one"}, {"acceptor": "https://b.com/2", "anchor": "two"}]
        o = c.post("/api/orders", headers=u, json={"mode": "sites", "site_ids": ids + [ids[0]], "groups": g}).json()
        assert o["links_count"] == 5 and o["total"] == 75
        assert [i["group_no"] for i in o["items"]] == [1, 2, 1, 2, 1]
        assert Decimal("75.001") <= Decimal(o["pay_amount"]) <= Decimal("75.999")

        auto = c.post("/api/orders", headers=u, json={"mode": "auto", "groups": [{**g[0], "count": 3}, {**g[1], "count": 2}]}).json()
        assert auto["links_count"] == 5 and auto["total"] == 50 and auto["price_per_link"] == 10
        assert [i["group_no"] for i in auto["items"]] == [1, 1, 1, 2, 2]
        assert len({i["domain"] for i in auto["items"][:3]}) == 3
        assert c.post("/api/orders", headers=u, json={"mode": "auto", "groups": [{**g[0], "count": 61}]}).status_code == 400
        monkeypatch.setattr(main, "MIN_TOTAL", Decimal(300))
        assert c.post("/api/orders", headers=u, json={"mode": "auto", "groups": [{**g[0], "count": 29}]}).status_code == 400
        assert c.post("/api/orders", headers=u, json={"mode": "auto", "groups": [{**g[0], "count": 30}]}).status_code == 200
        monkeypatch.setattr(main, "MIN_TOTAL", Decimal(0))

        bad = c.post("/api/orders", headers=u, json={"mode": "groups", "groups": [{"acceptor": "a.com", "anchor": "x", "site_ids": ids}]})
        assert bad.status_code == 422
        o2 = c.post("/api/orders", headers=u, json={"mode": "groups", "groups": [
            {"acceptor": "https://a.com", "anchor": "x", "site_ids": ids[:2], "date_from": "2026-11-05", "date_to": "2026-11-11"},
            {"acceptor": "https://b.com", "anchor": "y", "site_ids": ids[:2]}]}).json()
        assert o2["links_count"] == 4

        tx = {"transaction_id": "tx1", "to": "TWALLET", "token_info": {"address": tron.USDT_CONTRACT},
              "value": str(int(Decimal(o["pay_amount"]) * 1_000_000)), "block_timestamp": int(time.time() * 1000) + 1000}
        monkeypatch.setattr(tron, "fetch_incoming", lambda w, ts: [tx])
        assert c.post(f"/api/orders/{o['id']}/check", headers=u).json()["status"] == "paid"
        assert c.post(f"/api/orders/{o2['id']}/check", headers=u).json()["status"] == "awaiting_payment"

        assert c.get("/api/admin/orders", headers=u).status_code == 403
        a = auth(c, "admin@test.io", "adminpass1")
        path = f"/api/orders/{o['id']}"
        admin_path = f"/api/admin/orders/{o['id']}"
        assert c.patch(admin_path, headers=a, json={"admin_note": "internal"}).json()["admin_note"] == "internal"
        assert c.get(admin_path, headers=a).json()["admin_note"] == "internal"
        assert c.get(admin_path, headers=u).status_code == 403
        assert c.get(path, headers=a).status_code == 404
        assert c.post(path + "/cancel", headers=a).status_code == 404
        for response in (c.get(path, headers=u), c.get("/api/orders", headers=u)):
            assert response.headers["Cache-Control"] == "no-store"
            assert "admin_note" not in response.text
        item = o["items"][0]["id"]
        r = c.patch(f"/api/admin/items/{item}", headers=a, json={"status": "placed", "placed_url": "https://d.com/"}).json()
        assert r["items"][0]["status"] == "placed"
        assert "Донор" in c.get(f"/api/admin/orders/{o['id']}/csv", headers=a).text

        assert c.post("/api/admin/sites/import", headers=a, json={"text": "https://www.New.com/x\t55\t1 200\tUS\ten\tTech\nbad line"}).json() == {"added": 1, "updated": 0}
        assert c.post("/api/admin/sites/remove", headers=a, json={"text": "new.com\n" + sites[0]["domain"]}).json() == {"removed": 2}
        assert len(c.get("/api/sites", headers=u).json()) == 59
        gone = {s["domain"]: s for s in c.get("/api/admin/sites", headers=a).json() if not s["is_active"]}
        assert set(gone) == {"new.com", sites[0]["domain"]} and all(s["removed_at"] for s in gone.values())
        back = c.patch(f"/api/admin/sites/{gone['new.com']['id']}", headers=a, json={"is_active": True}).json()
        assert back["is_active"] and back["removed_at"] is None
        assert c.post("/api/orders", headers=u, json={"mode": "sites", "site_ids": [sites[0]["id"]], "groups": g}).status_code == 400


        s1 = sites[1]
        r = c.patch(f"/api/admin/sites/{s1['id']}", headers=a, json={"dr": 77, "category": " News ", "domain": "https://www.Fixed.com/"})
        assert r.json()["dr"] == 77 and r.json()["category"] == "News" and r.json()["domain"] == "fixed.com"
        assert c.patch(f"/api/admin/sites/{s1['id']}", headers=a, json={"domain": sites[2]["domain"]}).status_code == 400
        assert c.patch(f"/api/admin/sites/{s1['id']}", headers=u, json={"dr": 1}).status_code == 403


def test_admin_users():
    with TestClient(main.app) as c:
        a = auth(c, "admin@test.io", "adminpass1")
        me = c.get("/api/me", headers=a).json()
        r = c.post("/api/admin/users", headers=a, json={"email": "New@User.io", "password": "password1"})
        assert r.status_code == 200 and r.json()["is_admin"] is False and r.json()["email"] == "new@user.io"
        uid = r.json()["id"]
        assert c.post("/api/admin/users", headers=a, json={"email": "new@user.io", "password": "password1"}).status_code == 400
        assert c.post("/api/admin/users", headers=auth(c, "new@user.io", "password1"), json={"email": "x@y.io", "password": "password1"}).status_code == 403
        assert c.patch(f"/api/admin/users/{uid}", headers=a, json={"password": "password2", "is_admin": True}).json()["is_admin"]
        auth(c, "new@user.io", "password2")
        assert c.patch(f"/api/admin/users/{me['id']}", headers=a, json={"is_admin": False}).status_code == 400
        assert c.delete(f"/api/admin/users/{me['id']}", headers=a).status_code == 400
        assert c.delete(f"/api/admin/users/{uid}", headers=a).status_code == 200
        assert c.post("/api/auth/login", json={"email": "new@user.io", "password": "password2"}).status_code == 400
        client = next(x for x in c.get("/api/admin/users", headers=a).json() if x["orders"])
        assert c.delete(f"/api/admin/users/{client['id']}", headers=a).status_code == 400


def test_telegram_signature(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    data = {"id": 42, "first_name": "X", "auth_date": int(time.time())}
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    data["hash"] = hmac.new(hashlib.sha256(b"123:abc").digest(), check.encode(), hashlib.sha256).hexdigest()
    assert tg.verify_login(data)
    assert not tg.verify_login({**data, "id": 43})


def test_review_fixes(monkeypatch):
    """Регрессии по ревизии: CSV-инъекция, повтор суммы, статусы, границы id, оплата до истечения, лимиты."""
    with TestClient(main.app) as c:
        u = auth(c, "fix@test.io", "secret123", register=True)
        a = auth(c, "admin@test.io", "adminpass1")
        sid = c.get("/api/sites", headers=u).json()[5]["id"]
        g = [{"acceptor": "https://a.com/1", "anchor": "=HYPERLINK(\"http://evil\")", "site_ids": [sid]}]
        new = lambda: c.post("/api/orders", headers=u, json={"mode": "groups", "groups": g})

        assert c.post("/api/orders", headers=u, json={"mode": "sites", "site_ids": [10**20], "groups": g}).status_code == 422
        assert c.post("/api/orders", headers=u, json={"mode": "sites", "site_ids": [sid], "groups": g * 2}).status_code == 400

        o = new().json()
        assert "'=HYPERLINK" in c.get(f"/api/admin/orders/{o['id']}/csv", headers=a).text
        assert c.patch(f"/api/admin/items/{o['items'][0]['id']}", headers=a, json={"placed_url": "javascript:alert(1)"}).status_code == 400

        # сумма отменённого заказа не выдаётся новому, пока не прошёл двойной срок жизни
        monkeypatch.setattr(tron, "fetch_incoming", lambda w, ts: [])
        assert c.post(f"/api/orders/{o['id']}/cancel", headers=u).json()["status"] == "cancelled"
        assert c.patch(f"/api/admin/orders/{o['id']}", headers=a, json={"status": "awaiting_payment"}).status_code == 400
        monkeypatch.setattr(main.random, "choice", lambda free: free[0])
        amounts = {new().json()["pay_amount"] for _ in range(4)}
        assert len(amounts) == 4 and o["pay_amount"] not in amounts
        assert new().status_code == 200 and new().status_code == 429  # пятый неоплаченный ещё можно, шестой — нет

        # просроченный, но оплаченный вовремя заказ засчитывается, а не истекает
        with main.SessionLocal() as db:
            late = db.query(main.Order).filter(main.Order.status == "awaiting_payment", main.Order.user.has(email="fix@test.io")).first()
            late.created_at -= main.ORDER_TTL + main.timedelta(minutes=5)
            db.commit()
            pay = {"transaction_id": "late-tx", "to": "TWALLET", "token_info": {"address": tron.USDT_CONTRACT},
                   "value": str(int(late.pay_amount * 1_000_000)), "block_timestamp": int(time.time() * 1000)}
            late_id = late.id
        monkeypatch.setattr(tron, "fetch_incoming", lambda w, ts: [pay])
        main.payment_tick()
        assert c.get(f"/api/orders/{late_id}", headers=u).json()["status"] == "paid"


def test_login_rate_limit():
    main._hits.clear()
    with TestClient(main.app) as c:
        codes = [c.post("/api/auth/login", json={"email": "nobody@test.io", "password": "wrongpass"}).status_code for _ in range(11)]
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
    with TestClient(main.app) as c:
        u = auth(c, "cap@mail.com", "secret123", register=True)
        g = {"acceptor": "https://a.com/p", "anchor": "x", "site_ids": list(range(1, 20_001))}
        r = c.post("/api/orders", json={"mode": "groups", "groups": [g] * 26}, headers=u)
        assert r.status_code == 422 and "500000" in r.text, r.text
        g = {"acceptor": "https://a.com/p", "anchor": "x", "count": 100_000}
        r = c.post("/api/orders", json={"mode": "auto", "groups": [g] * 6}, headers=u)
        assert r.status_code == 422 and "500000" in r.text, r.text
