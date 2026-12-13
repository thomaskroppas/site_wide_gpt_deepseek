import os, subprocess, tempfile, time, socket
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    origin = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "APP_ENV": "development",
        "SITE_URL": origin,
        "SECRET_KEY": "isolated-browser-fixture-only",
        "DEV_ADMIN_LOGIN": "1",
        "ENABLE_EMAIL_LOGIN": "0",
        "SEED_DEMO": "1",
        "ADMIN_EMAIL": "browser@example.test",
        "ADMIN_PASSWORD": "fixture-local-only",
        "DATABASE_URL": "sqlite:///" + tmp + "/smoke.db",
        "USDT_TRC20_WALLET": "",
        "TELEGRAM_BOT_TOKEN": "",
        "TELEGRAM_POLLING": "0",
        "ADMIN_TG_USER_ID": "",
        "MIN_ORDER_USD": "0",
        "TRONGRID_ENABLED": "0",
        "GOOGLE_CLIENT_ID": "",
        "GOOGLE_CLIENT_SECRET": "",
        "GOOGLE_ENCRYPTION_KEY": "",
    }
    server = subprocess.Popen(
        [
            str(ROOT / ".venv/bin/python"),
            "-m",
            "uvicorn",
            "main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
        ],
        cwd=ROOT / "backend",
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for i in range(120):
            try:
                if urlopen(origin + "/api/config").status == 200:
                    break
            except OSError:
                time.sleep(0.1)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel=os.getenv("BROWSER_CHANNEL", "chrome"),
                headless=True,
                args=["--disable-background-networking"],
            )
            ctx = browser.new_context()
            ctx.route(
                "**/*",
                lambda route: (
                    route.continue_() if route.request.url.startswith(origin + "/") else route.abort()
                ),
            )
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(origin, wait_until="domcontentloaded")
            expect(page.get_by_text("Telegram-бот пока не настроен.")).to_be_visible()
            page.get_by_text("Локальный вход администратора").click()
            page.get_by_label("Email администратора").fill("browser@example.test")
            page.get_by_label("Пароль").fill("fixture-local-only")
            page.get_by_role("button", name="Войти", exact=True).click()
            expect(page.get_by_role("heading", name="Как заказать сквозные ссылки")).to_be_visible()
            page.get_by_role("button", name="Авто-подбор", exact=True).click()
            expect(page.get_by_role("heading", name="Автоматический подбор", exact=True)).to_be_visible()
            for label, val in (("Акцептор", "example.org"), ("Анкор", "Тест"), ("Количество ссылок", "4")):
                field = page.get_by_label(label, exact=True)
                field.fill(val)
                with page.expect_response(
                    lambda r: r.url.endswith("/api/cart") and r.request.method == "PATCH"
                ) as pending:
                    field.press("Tab")
                assert pending.value.ok, (label, pending.value.status)
            # A second device signs in independently and sees the committed version over SSE.
            devices = []
            for _ in range(2):
                device = browser.new_context()
                device.route(
                    "**/*",
                    lambda route: (
                        route.continue_() if route.request.url.startswith(origin + "/") else route.abort()
                    ),
                )
                tab = device.new_page()
                tab.goto(origin + "/auto", wait_until="domcontentloaded")
                tab.get_by_text("Локальный вход администратора").click()
                tab.get_by_label("Email администратора").fill("browser@example.test")
                tab.get_by_label("Пароль").fill("fixture-local-only")
                tab.get_by_role("button", name="Войти", exact=True).click()
                expect(tab.get_by_label("Количество ссылок", exact=True)).to_have_value("4")
                devices.append((device, tab))
            qty = page.get_by_label("Количество ссылок", exact=True)
            qty.fill("5")
            qty.press("Tab")
            for _, tab in devices:
                expect(tab.get_by_label("Количество ссылок", exact=True)).to_have_value("5", timeout=5500)
            for _, tab in devices:
                tab.goto(origin + "/cart", wait_until="domcontentloaded")
            page.get_by_role("button", name="В корзину", exact=True).click()
            page.get_by_role("button", name="Купить", exact=True).click()
            expect(page.get_by_role("heading", name="Заказ #1")).to_be_visible()
            for device, tab in devices:
                expect(tab.get_by_role("heading", name="Корзина пуста")).to_be_visible(timeout=5500)
                device.close()
            expect(page.get_by_role("heading", name="Прогресс")).to_be_visible()
            for path, heading in (
                ("/admin/suppliers", "Поставщики"),
                ("/admin/batches", "Пакеты и Google"),
                ("/admin/finance", "Финансы"),
                ("/admin/audit", "Журнал действий"),
                ("/projects", "Мои проекты"),
                ("/payments", "Платежи"),
            ):
                page.goto(origin + path, wait_until="domcontentloaded")
                expect(page.get_by_role("heading", name=heading, exact=True)).to_be_visible()
            assert not page.evaluate("localStorage.length || sessionStorage.length")
            assert not errors, errors
            page.get_by_role("button", name="Выйти").click()
            expect(page.get_by_text("Telegram-бот пока не настроен.")).to_be_visible()
            browser.close()
            print("Chromium: login, auto cart, checkout, progress, operations, cabinet, logout OK")
    finally:
        server.terminate()
        try:
            server.wait(5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
