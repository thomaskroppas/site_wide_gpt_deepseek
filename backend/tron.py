import os
from decimal import Decimal

import logging

import httpx

log = logging.getLogger("tron")

USDT_CONTRACT = "TR7NHqjeKQxGTCi8q8ZRxKfvMqrRdD3gp6"


def fetch_incoming(wallet: str, min_ts_ms: int) -> list[dict]:
    """Все входящие USDT с min_ts_ms. Листаем по fingerprint: спам-переводы легко вытесняют нужный за пределы 200."""
    headers = {"TRON-PRO-API-KEY": k} if (k := os.getenv("TRONGRID_API_KEY")) else {}
    params = {"only_to": "true", "only_confirmed": "true", "contract_address": USDT_CONTRACT,
              "min_timestamp": min_ts_ms, "limit": 200}
    out = []
    for _ in range(25):  # предохранитель от бесконечного цикла: до 5000 переводов за окно
        r = httpx.get(f"https://api.trongrid.io/v1/accounts/{wallet}/transactions/trc20",
                      params=params, headers=headers, timeout=15)
        r.raise_for_status()
        body = r.json()
        out += body.get("data", [])
        if not (fp := body.get("meta", {}).get("fingerprint")):
            return out
        params["fingerprint"] = fp
    log.warning("trongrid: больше 5000 переводов в окне, часть не проверена")
    return out


def find_payment(transfers: list[dict], wallet: str, amount: Decimal, min_ts_ms: int, used: set[str]) -> str | None:
    """Ищет перевод ровно на уникальную сумму заказа. Возвращает tx id."""
    want = int(amount * 1_000_000)
    for t in transfers:
        if (t.get("to") == wallet and t.get("token_info", {}).get("address") == USDT_CONTRACT
                and str(t.get("value")) == str(want) and t.get("block_timestamp", 0) >= min_ts_ms
                and t.get("transaction_id") and t["transaction_id"] not in used):
            return t["transaction_id"]
    return None
