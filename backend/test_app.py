import hashlib
import hmac
import os
import time
from decimal import Decimal

os.environ.update(DATABASE_URL="sqlite:///./test.db", ADMIN_EMAIL="admin@test.io", ADMIN_PASSWORD="adminpass1",
                  SEED_DEMO="1", USDT_TRC20_WALLET="TWALLET", TELEGRAM_BOT_TOKEN="")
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
        assert o["links_count"] == 5 and o["total"] == 50
        assert [i["group_no"] for i in o["items"]] == [1, 2, 1, 2, 1]
        assert Decimal("50.001") <= Decimal(o["pay_amount"]) <= Decimal("50.999")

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
        item = o["items"][0]["id"]
        r = c.patch(f"/api/admin/items/{item}", headers=a, json={"status": "placed", "placed_url": "https://d.com/"}).json()
        assert r["items"][0]["status"] == "placed"
        assert "Донор" in c.get(f"/api/admin/orders/{o['id']}/csv", headers=a).text

        assert c.post("/api/admin/sites/import", headers=a, json={"text": "https://www.New.com/x\t55\t1 200\tUS\ten\tTech\nbad line"}).json() == {"added": 1, "updated": 0}
        assert c.post("/api/admin/sites/remove", headers=a, json={"text": "new.com\n" + sites[0]["domain"]}).json() == {"removed": 2}
        assert len(c.get("/api/sites", headers=u).json()) == 59
        assert c.post("/api/orders", headers=u, json={"mode": "sites", "site_ids": [sites[0]["id"]], "groups": g}).status_code == 400


def test_telegram_signature(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    data = {"id": 42, "first_name": "X", "auth_date": int(time.time())}
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    data["hash"] = hmac.new(hashlib.sha256(b"123:abc").digest(), check.encode(), hashlib.sha256).hexdigest()
    assert tg.verify_login(data)
    assert not tg.verify_login({**data, "id": 43})
