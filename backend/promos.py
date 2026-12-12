import os
from decimal import Decimal
from db import PromoCode, Redemption, now


def possible_discount(db, code, uid, total, enabled=None):
    if enabled is None:
        enabled = os.getenv("ENABLE_PROMO_CODES", "0") == "1"
    if not enabled:
        return Decimal(0)
    p = db.get(PromoCode, code)
    if not p or not p.active or (p.expires_at and p.expires_at <= now()) or db.get(Redemption, (code, uid)):
        return Decimal(0)
    if db.query(Redemption).filter_by(code=code).count() >= p.max_uses:
        return Decimal(0)
    value = total * p.value / 100 if p.percentage else p.value
    return max(Decimal(0), min(total, value, p.cap if p.cap is not None else total)).quantize(Decimal(".01"))
