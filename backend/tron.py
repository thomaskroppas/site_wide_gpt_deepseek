import os
from decimal import Decimal

import httpx

USDT_CONTRACT = "TR7NHqjeKQxGTCi8q8ZRxKfvMqrRdD3gp6"


def fetch_incoming(wallet: str, min_ts_ms: int) -> list[dict]:
    headers = {"TRON-PRO-API-KEY": k} if (k := os.getenv("TRONGRID_API_KEY")) else {}
    r = httpx.get(
        f"https://api.trongrid.io/v1/accounts/{wallet}/transactions/trc20",
        params={"only_to": "true", "contract_address": USDT_CONTRACT, "min_timestamp": min_ts_ms, "limit": 200},
        headers=headers, timeout=15,
    )
    r.raise_for_status()
    return r.json().get("data", [])


def find_payment(transfers: list[dict], wallet: str, amount: Decimal, min_ts_ms: int, used: set[str]) -> str | None:
    """Ищет перевод ровно на уникальную сумму заказа. Возвращает tx id."""
    want = int(amount * 1_000_000)
    for t in transfers:
        if (t.get("to") == wallet and t.get("token_info", {}).get("address") == USDT_CONTRACT
                and int(t.get("value", 0)) == want and t.get("block_timestamp", 0) >= min_ts_ms
                and t["transaction_id"] not in used):
            return t["transaction_id"]
    return None
