"""Local demo acceptance. Only loopback requests are allowed."""

import io
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright, expect
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".run" / "acceptance-01"
OUT.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    origin = f"http://127.0.0.1:{port}"
    with (OUT / "server.log").open("w") as log:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "from demo import launch;from pathlib import Path;import sys;launch(int(sys.argv[1]),Path(sys.argv[2]))",
                str(port),
                str(Path(tmp).resolve() / "demo"),
            ],
            cwd=ROOT / "backend",
            stdout=log,
            stderr=log,
        )
        try:
            for i in range(160):
                try:
                    urlopen(origin + "/api/config", timeout=1).close()
                    break
                except OSError:
                    if proc.poll() is not None:
                        raise RuntimeError("Demo startup failed")
                    time.sleep(0.15)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome", args=["--disable-background-networking"])
                ctx = browser.new_context(color_scheme="dark", viewport={"width": 360, "height": 820})
                ctx.route(
                    "**/*", lambda r: r.continue_() if r.request.url.startswith(origin + "/") else r.abort()
                )
                page = ctx.new_page()
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))

                def go(path):
                    page.goto(origin + path, wait_until="domcontentloaded")
                    page.wait_for_selector("h1,h2")
                    page.wait_for_timeout(55)

                def shot(name):
                    page.screenshot(path=OUT / (name + ".png"), animations="disabled", timeout=5000)

                def fits():
                    overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
                    assert overflow <= 1, (page.url, overflow, page.viewport_size)

                def req(path, body=None, method="POST"):
                    result = page.evaluate(
                        """async ([p,b,m])=>{let csrf=(await (await fetch('/api/config')).json()).csrf; let r=await fetch('/api'+p,{method:m,headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:b?JSON.stringify(b):undefined});return [r.status,await r.json()]}""",
                        [path, body, method],
                    )
                    assert result[0] == 200, (path, result)
                    return result[1]

                def mutate(op, **params):
                    return req(
                        "/cart",
                        {"version": req("/cart", method="GET")["version"], "op": op, **params},
                        "PATCH",
                    )

                go("/")
                assert page.locator("html").get_attribute("data-theme") == "light"
                shot("login")
                for preview in ("dark", "light"):
                    page.evaluate("theme=>document.documentElement.dataset.theme=theme", preview)
                    for width in (360, 768, 1440):
                        page.set_viewport_size({"width": width, "height": 820})
                        fits()
                        shot(f"{preview}-{width}-login")
                page.set_viewport_size({"width": 360, "height": 820})
                page.get_by_role("button", name="Войти как клиент").click()
                expect(page.get_by_role("heading", name="Как заказать сквозные ссылки")).to_be_visible()
                mutate("mode", mode="groups")
                go("/plan")
                wb = Workbook()
                wb.active.append(["anchor", "URL"])
                wb.active.append(["Визуальная проверка", "https://project.example/article"])
                buf = io.BytesIO()
                wb.save(buf)
                page.locator("input[type=file]").set_input_files(
                    {
                        "name": "anchors.xlsx",
                        "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        "buffer": buf.getvalue(),
                    }
                )
                expect(page.get_by_label("Анкор", exact=True)).to_have_value("Визуальная проверка")
                page.get_by_role("button", name="Выбрать сайты", exact=True).click()
                expect(page.get_by_role("dialog")).to_be_visible()
                quantities = page.get_by_role("textbox", name="Количество ссылок")
                for i, n in enumerate(("30", "20")):
                    quantities.nth(i).fill(n)
                    with page.expect_response(
                        lambda r: r.url.endswith("/api/cart") and r.request.method == "PATCH"
                    ) as response:
                        quantities.nth(i).press("Tab")
                    assert response.value.ok
                expect(
                    page.get_by_role("dialog").get_by_text("Доноров 2 · Ссылок 50 · $750", exact=True)
                ).to_be_visible()
                shot("donor-modal")
                page.get_by_role("button", name="Подтвердить выбор").click()
                page.get_by_label("Указать дату").click()
                page.get_by_role("button", name="С", exact=True).click()
                shot("calendar")
                page.keyboard.press("Escape")
                page.get_by_label("Указать дату").click()
                page.get_by_role("button", name="В корзину", exact=True).click()
                expect(page.get_by_text("$750", exact=True)).to_be_visible()
                shot("cart")
                for theme in ("light", "dark"):
                    req("/me/theme", {"theme": theme}, "PATCH")
                    for width in (360, 768, 1440):
                        page.set_viewport_size({"width": width, "height": 820})
                        go("/cart")
                        fits()
                        shot(f"{theme}-{width}-review-cart")
                page.get_by_role("button", name="Купить", exact=True).click()
                expect(page.get_by_role("heading", name="Заказ #19", exact=True)).to_be_visible()
                assert req("/orders/19", method="GET")["links_count"] == 50
                req("/orders/19/payment", {"tx_hash": "ab" * 32})
                mutate("mode", mode="auto")
                mutate(
                    "group",
                    values={"acceptor": "https://demo.example/auto", "anchor": "Автоподбор", "count": 30},
                )
                auto = req("/orders", {"version": req("/cart", method="GET")["version"]})
                assert auto["links_count"] == 30 and len({r["domain"] for r in auto["items"]}) == 30
                req("/orders/" + str(auto["id"]) + "/payment", {"tx_hash": "cd" * 32})
                for theme in ("light", "dark"):
                    req("/me/theme", {"theme": theme}, "PATCH")
                    for width in (360, 768, 1440):
                        page.set_viewport_size({"width": width, "height": 820})
                        for route in (
                            "/",
                            "/overview",
                            "/orders",
                            "/orders/19",
                            "/projects",
                            "/payments",
                            "/links",
                            "/about",
                            "/sites",
                            "/auto",
                            "/plan",
                            "/cart",
                        ):
                            if route in ("/sites", "/auto", "/plan"):
                                mutate(
                                    "mode",
                                    mode={"/sites": "sites", "/auto": "auto", "/plan": "groups"}[route],
                                )
                            go(route)
                            fits()
                            shot(f"{theme}-{width}-{route.strip('/').replace('/','-') or 'home'}")
                            if route == "/sites":
                                page.get_by_role("button", name="Фильтры (0)").click()
                                expect(page.get_by_text("DR от", exact=True)).to_be_visible()
                            if route == "/plan":
                                page.get_by_role("button", name="Выбрать сайты", exact=True).click()
                                shot(f"{theme}-{width}-picker")
                                page.keyboard.press("Escape")

                page.get_by_role("button", name="Выйти").click()
                page.get_by_role("button", name="Войти как администратор").click()
                expect(page.get_by_role("heading", name="Как заказать сквозные ссылки")).to_be_visible()
                go("/admin/review")
                expect(page.get_by_text("ab" * 32, exact=True)).to_be_visible()
                card = page.locator("section.card").filter(has_text="ab" * 32)
                card.get_by_role("button", name="Подтвердить оплату").click()
                expect(page.get_by_text("ab" * 32, exact=True)).to_have_count(0)
                for theme in ("light", "dark"):
                    req("/me/theme", {"theme": theme}, "PATCH")
                    for width in (360, 768, 1440):
                        page.set_viewport_size({"width": width, "height": 820})
                        for route in (
                            "/admin",
                            "/admin/sites",
                            "/admin/orders/19",
                            "/admin/review",
                            "/admin/suppliers",
                            "/admin/batches",
                            "/admin/finance",
                            "/admin/audit",
                        ):
                            go(route)
                            fits()
                            shot(f"{theme}-{width}-{route.strip('/').replace('/','-')}")
                            if route == "/admin/finance":
                                page.get_by_role("button", name="Поставщик", exact=True).click()
                                page.get_by_role("option", name="Партнёр 1", exact=True).click()
                                expect(
                                    page.get_by_role("button", name="Поставщик", exact=True)
                                ).to_contain_text("Партнёр 1")
                            if route == "/admin/sites":
                                page.get_by_role("checkbox", name="Все по поиску").check()
                                page.get_by_role("button", name="Удалить выбранные (120)").click()
                                page.get_by_role("button", name="Отмена", exact=True).click()
                go("/admin")
                page.get_by_role("button", name="Статус заказа #19", exact=True).click()
                shot("status-dropdown")
                page.get_by_role("option", name="В работе", exact=True).click()
                expect(page.get_by_role("button", name="Статус заказа #19")).to_contain_text("В работе")
                page.get_by_role("button", name="В работе ·").click()
                expect(page.get_by_role("button", name="В работе ·")).to_have_attribute(
                    "aria-pressed", "true"
                )
                assert not errors, errors
                req(f"/admin/orders/{auto['id']}/payment/confirm", {"tx_hash": "cd" * 32})
                import hashlib

                for oid, algorithm, n in [(19, "A", 50), (auto["id"], "B", 30)]:
                    choices = req(f"/admin/orders/{oid}/plans", method="GET")["plans"]
                    assert all(len(plan["positions"]) == n for plan in choices.values())
                    batches = req(
                        f"/admin/orders/{oid}/allocate",
                        {"algorithm": algorithm, "digest": choices[algorithm]["digest"]},
                    )
                    for batch in batches:
                        for _ in range(160):
                            info = next(
                                b
                                for b in req("/admin/batches?oid=" + str(oid), method="GET")
                                if b["id"] == batch["id"]
                            )
                            if info["url"]:
                                break
                            time.sleep(0.15)
                        assert info["url"].startswith("/api/admin/demo/sheets/")
                        req(info["url"][4:] + "/done")
                        req(
                            "/admin/batches/" + batch["id"] + "/payout",
                            {"tx_hash": hashlib.sha256(batch["id"].encode()).hexdigest()},
                            "PUT",
                        )
                        totals = req(
                            "/admin/finance?supplier_id=" + str(batch["supplier_id"]), method="GET"
                        )
                        assert float(totals["revenue"]) > 0 and len(totals["suppliers"]) == 1
                    assert req(f"/admin/orders/{oid}", method="GET")["status"] == "done"
                proc.send_signal(signal.SIGINT)
                proc.wait(timeout=16)
                print(
                    "Chromium: XLSX, quantities 30+20, checkout $750, mock payment, chips, status, 20 routes × 2 themes × 3 widths, shutdown with SSE"
                )
                browser.close()
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=20)
assert "Traceback" not in (OUT / "server.log").read_text()
