"""Read-only verifier for a single solidified TRON mainnet transaction."""

import hashlib
import os
import re
from datetime import timezone

import httpx

USDT_CONTRACT = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
TRANSFER = "ddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def base58_address(address):
    if not re.fullmatch(r"[a-fA-F0-9]{40}", address):
        raise ValueError("Invalid address")
    data = bytes.fromhex("41" + address)
    checksum = hashlib.sha256(hashlib.sha256(data).digest()).digest()[:4]
    number = int.from_bytes(data + checksum, "big")
    result = ""
    while number:
        number, idx = divmod(number, 58)
        result = ALPHABET[idx] + result
    return result


def inspect_receipt(receipt, tx, order):
    if not receipt or receipt.get("id") != tx:
        return "unconfirmed"
    if receipt.get("receipt", {}).get("result") != "SUCCESS" or receipt.get("result") == "FAILED":
        return "failed"
    if receipt.get("blockTimeStamp", 0) < order.created_at.replace(tzinfo=timezone.utc).timestamp() * 1000:
        return "too_early"
    events = [e for e in receipt.get("log", []) if (e.get("topics") or [""])[0] == TRANSFER]
    if len(events) != 1:
        return "ambiguous" if events else "wrong_token"
    e = events[0]
    if (
        order.network != "TRC20"
        or base58_address(e["address"]) != order.contract
        or order.contract != USDT_CONTRACT
    ):
        return "wrong_token"
    topics = e["topics"]
    if (
        len(topics) != 3
        or not re.fullmatch("0{24}[0-9a-fA-F]{40}", topics[2])
        or base58_address(topics[2][24:]) != order.wallet
    ):
        return "wrong_recipient"
    if not re.fullmatch("[0-9a-fA-F]{64}", e["data"]) or int(e["data"], 16) != order.pay_amount * 1_000_000:
        return "wrong_amount"
    return "verified"


def verify(tx, order):
    if not order.wallet or os.getenv("TRONGRID_ENABLED") != "1":
        return "not_configured"
    headers = {"TRON-PRO-API-KEY": os.environ["TRONGRID_API_KEY"]} if os.getenv("TRONGRID_API_KEY") else {}
    try:
        r = httpx.post(
            "https://api.trongrid.io/walletsolidity/gettransactioninfobyid",
            json={"value": tx},
            headers=headers,
            timeout=12,
        )
        r.raise_for_status()
        return inspect_receipt(r.json(), tx, order)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return "unavailable"
