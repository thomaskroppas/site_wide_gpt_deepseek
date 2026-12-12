import hashlib
import hmac
import os
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import update
from sqlalchemy.orm import Session

from db import Challenge, LoginSession, User, get_db, now

LOCAL = os.getenv("APP_ENV") == "development"
ORIGIN = os.getenv("SITE_URL", "http://localhost:8710" if LOCAL else "").rstrip("/")
SESSION = "sitewide_session"
BROWSER = "sitewide_browser"
IDLE = timedelta(days=int(os.getenv("SESSION_IDLE_DAYS", "7")))
ABSOLUTE = timedelta(days=int(os.getenv("SESSION_MAX_DAYS", "30")))


def validate_config():
    url = urlsplit(ORIGIN)
    if not url.hostname or url.path or url.query or url.fragment or url.username or url.password:
        raise RuntimeError("SITE_URL должен содержать origin приложения")
    if url.scheme != "https" and not (
        LOCAL and url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")
    ):
        raise RuntimeError("Для production требуется HTTPS")
    if not LOCAL and any(os.getenv(k) == "1" for k in ("DEV_ADMIN_LOGIN", "SEED_DEMO", "ENABLE_EMAIL_LOGIN")):
        raise RuntimeError("Отключите dev-флаги для production")
    if not timedelta(0) < IDLE <= ABSOLUTE:
        raise RuntimeError("Проверьте сроки действия сессий")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def csrf(value):
    return hmac.new(os.environ["SECRET_KEY"].encode(), ("csrf:" + value).encode(), hashlib.sha256).hexdigest()


def cookie(response, name, value, seconds):
    response.set_cookie(
        name,
        value,
        max_age=int(seconds),
        httponly=True,
        secure=not ORIGIN.startswith("http:"),
        samesite="lax",
        path="/",
    )


def browser_token(request: Request, response: Response):
    value = request.cookies.get(SESSION) or request.cookies.get(BROWSER)
    if not value:
        value = secrets.token_urlsafe(32)
        cookie(response, BROWSER, value, 3600)
    return csrf(value)


def csrf_valid(request):
    value = request.cookies.get(SESSION) or request.cookies.get(BROWSER)
    return (
        request.headers.get("origin") == ORIGIN
        and value
        and hmac.compare_digest(csrf(value).encode(), request.headers.get("x-csrf-token", "").encode())
    )


def user_out(u):
    return {
        "id": u.id,
        "email": u.email,
        "display_name": u.display_name,
        "telegram_username": u.telegram_username,
        "is_admin": is_admin(u),
        "theme": u.theme,
        "reminders": u.reminders,
        "avatar": bool(u.avatar_data),
    }


def is_admin(user):
    if user.telegram_id:
        return user.telegram_id == os.getenv("ADMIN_TG_USER_ID")
    return (
        LOCAL
        and os.getenv("DEV_ADMIN_LOGIN") == "1"
        and user.is_admin
        and user.email == os.getenv("ADMIN_EMAIL", "").lower()
    )


def valid_session(db, token):
    t = now()
    return (
        db.query(LoginSession)
        .filter(
            LoginSession.token_hash == digest(token),
            LoginSession.revoked_at.is_(None),
            LoginSession.expires_at > t,
            LoginSession.last_active > t - IDLE,
        )
        .first()
    )


def current_user(request: Request, db: Session = Depends(get_db)):
    s = valid_session(db, request.cookies.get(SESSION, ""))
    if not s:
        raise HTTPException(401, "Не авторизован")
    if s.last_active < now() - timedelta(minutes=1):
        s.last_active = now()
        db.commit()
    return db.get(User, s.user_id)


def admin_user(user: User = Depends(current_user)):
    if not is_admin(user):
        raise HTTPException(403, "Только для администратора")
    return user


def issue(db, user, request, response):
    revoke(db, request)
    token = secrets.token_urlsafe(32)
    user.last_login = now()
    db.flush()
    db.add(LoginSession(token_hash=digest(token), user_id=user.id, expires_at=now() + ABSOLUTE))
    db.commit()
    cookie(response, SESSION, token, ABSOLUTE.total_seconds())
    response.delete_cookie(BROWSER, path="/")
    return {"user": user_out(user), "csrf": csrf(token)}


def revoke(db, request):
    db.execute(
        update(LoginSession)
        .where(
            LoginSession.token_hash == digest(request.cookies.get(SESSION, "")),
            LoginSession.revoked_at.is_(None),
        )
        .values(revoked_at=now())
    )


def bind_challenge(token, identity, confirm=False):
    """Called exclusively from Telegram updates received by the bot."""
    from db import SessionLocal

    uid = str(identity["id"])
    with SessionLocal.begin() as db:
        q = update(Challenge).where(Challenge.token_hash == digest(token), Challenge.expires_at > now())
        if confirm:
            q = q.where(Challenge.state == "bound", Challenge.telegram_id == uid).values(state="confirmed")
        else:
            name = " ".join(filter(None, [identity.get("first_name"), identity.get("last_name")]))
            q = q.where(Challenge.state == "new").values(
                state="bound", telegram_id=uid, username=identity.get("username"), display_name=name[:255]
            )
        return db.execute(q).rowcount == 1
