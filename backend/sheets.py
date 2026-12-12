import json
import os
import secrets
from collections import Counter
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from authentication import ORIGIN, SESSION, admin_user, digest
from db import (
    AssignmentHistory,
    Assignment,
    Batch,
    Integration,
    Job,
    Order,
    OrderItem,
    User,
    audit,
    get_db,
    now,
)
from jobs import admin_notice, enqueue, order_notice

router = APIRouter(prefix="/api/admin/google", dependencies=[Depends(admin_user)])
HEADERS = ["website", "anchor", "URL", "Date", "Status"]
SCOPE = "https://www.googleapis.com/auth/drive.file"
REDIRECT = ORIGIN + "/api/admin/google/callback"
DRIVE = "https://www.googleapis.com/drive/v3"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
TOKEN = "https://oauth2.googleapis.com/token"


def configured():
    return all(os.getenv(k) for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_ENCRYPTION_KEY"))


def connection(db):
    c = db.get(Integration, "google")
    if not c:
        c = Integration(key="google")
        db.add(c)
        db.flush()
    return c


def credentials():
    return {"client_id": os.environ["GOOGLE_CLIENT_ID"], "client_secret": os.environ["GOOGLE_CLIENT_SECRET"]}


def cipher():
    return Fernet(os.environ["GOOGLE_ENCRYPTION_KEY"].encode())


@router.get("/status")
def status(db: Session = Depends(get_db)):
    c = db.get(Integration, "google")
    return {"configured": bool(configured()), "connected": bool(configured() and c and c.encrypted_token)}


@router.post("/connect")
def connect(request: Request, db: Session = Depends(get_db)):
    if not configured():
        raise HTTPException(503, "Google не настроен")
    state = secrets.token_urlsafe(32)
    c = connection(db)
    c.state_hash, c.state_session, c.state_expires = (
        digest(state),
        digest(request.cookies[SESSION]),
        now() + timedelta(minutes=10),
    )
    db.commit()
    params = {
        "client_id": os.environ["GOOGLE_CLIENT_ID"],
        "response_type": "code",
        "redirect_uri": REDIRECT,
        "scope": SCOPE,
        "state": state,
        "access_type": "offline",
        "prompt": "consent",
    }
    return {"url": "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)}


@router.get("/callback")
def callback(
    request: Request,
    state: str = "",
    code: str = "",
    user: User = Depends(admin_user),
    db: Session = Depends(get_db),
):
    changed = (
        db.query(Integration)
        .filter(
            Integration.key == "google",
            Integration.state_hash == digest(state),
            Integration.state_session == digest(request.cookies[SESSION]),
            Integration.state_expires > now(),
        )
        .update({"state_hash": None})
    )
    if not changed:
        raise HTTPException(403, "Запрос подключения истёк")
    db.commit()
    try:
        r = httpx.post(
            TOKEN,
            data={
                **credentials(),
                "code": code,
                "redirect_uri": REDIRECT,
                "grant_type": "authorization_code",
            },
            timeout=15,
        )
        r.raise_for_status()
        connection(db).encrypted_token = cipher().encrypt(r.json()["refresh_token"].encode()).decode()
    except Exception:
        raise HTTPException(503, "Google не подтвердил подключение")
    audit(db, user.id, "google.connect", "google")
    db.query(Job).filter_by(kind="sheet", state="queued").update({"due": now()})
    db.commit()
    return RedirectResponse("/admin/batches", 303)


@router.post("/disconnect")
def disconnect(user: User = Depends(admin_user), db: Session = Depends(get_db)):
    c = connection(db)
    if c.encrypted_token:
        try:
            r = httpx.post(
                "https://oauth2.googleapis.com/revoke",
                data={"token": cipher().decrypt(c.encrypted_token).decode()},
                timeout=15,
            )
            if r.status_code != 200 and not (
                r.status_code == 400 and r.json().get("error") == "invalid_token"
            ):
                r.raise_for_status()
        except Exception:
            raise HTTPException(503, "Не удалось отозвать доступ Google. Повторите попытку")
    c.encrypted_token, c.state_hash = None, None
    audit(db, user.id, "google.disconnect", "google")
    db.commit()
    return {"connected": False}


class Google:
    def __init__(self, db):
        c = db.get(Integration, "google")
        if not c or not c.encrypted_token or not configured():
            raise RuntimeError("google_unconfigured")
        r = httpx.post(
            TOKEN,
            data={
                **credentials(),
                "refresh_token": cipher().decrypt(c.encrypted_token).decode(),
                "grant_type": "refresh_token",
            },
            timeout=20,
        )
        if r.status_code != 200:
            raise RuntimeError("google_authorization")
        self.headers = {"Authorization": "Bearer " + r.json()["access_token"]}

    def request(self, method, url, **options):
        r = httpx.request(method, url, headers=self.headers, timeout=40, **options)
        if r.status_code >= 400:
            raise RuntimeError("google_api")
        return r.json()

    def find(self, key):
        result = self.request(
            "GET",
            DRIVE + "/files",
            params={
                "q": "trashed = false and appProperties has { key='sitewide' and value='" + key + "' }",
                "fields": "files(id),nextPageToken",
                "spaces": "drive",
            },
        )
        files = result["files"]
        if len(files) > 1 or result.get("nextPageToken"):
            raise RuntimeError("duplicate_google_files")
        return files[0]["id"] if files else None

    def folder(self, path):
        parent = None
        for i, name in enumerate(["Sitewide Orders", *path.split("/")]):
            key = "folder-" + ("-".join(path.split("/")[:i]) or "root")
            found = self.find(key)
            if not found:
                found = self.request(
                    "POST",
                    DRIVE + "/files",
                    json={
                        "name": name,
                        "mimeType": "application/vnd.google-apps.folder",
                        "appProperties": {"sitewide": key},
                        **({"parents": [parent]} if parent else {}),
                    },
                )["id"]
            parent = found
        return parent

    def create(self, batch, parent):
        return self.request(
            "POST",
            DRIVE + "/files",
            json={
                "name": batch.title,
                "mimeType": "application/vnd.google-apps.spreadsheet",
                "parents": [parent],
                "appProperties": {"sitewide": batch.id},
            },
        )["id"]

    def initialize(self, b, assignments):
        url = SHEETS + "/" + b.file_id
        sheets = self.request("GET", url, params={"fields": "sheets(properties(sheetId,gridProperties))"})[
            "sheets"
        ]
        if len(sheets) != 1:
            raise RuntimeError("sheet_structure")
        sid = sheets[0]["properties"]["sheetId"]

        # The marker is written atomically with the data. A lost response can be reconciled by reading metadata.
        def markers(key):
            response = self.request(
                "POST",
                url + "/developerMetadata:search",
                json={
                    "dataFilters": [
                        {"developerMetadataLookup": {"metadataKey": key, "visibility": "PROJECT"}}
                    ]
                },
            )
            return {
                r["developerMetadata"].get("metadataValue")
                for r in response.get("matchedDeveloperMetadata", [])
            }

        def marker(key, value):
            return {
                "createDeveloperMetadata": {
                    "developerMetadata": {
                        "metadataKey": key,
                        "metadataValue": value,
                        "visibility": "PROJECT",
                        "location": {"spreadsheet": True},
                    }
                }
            }

        if markers("sitewide_initialized"):
            return sid
        completed = markers("sitewide_chunk")
        rows = [HEADERS] + [a.original for a in assignments]
        for offset in range(0, len(rows), 400):
            key = str(offset)
            if key in completed:
                continue
            chunk = rows[offset : offset + 400]
            requests = []
            if offset == 0:
                requests.append(
                    {
                        "updateSheetProperties": {
                            "properties": {
                                "sheetId": sid,
                                "gridProperties": {"rowCount": max(1000, len(rows)), "columnCount": 5},
                            },
                            "fields": "gridProperties(rowCount,columnCount)",
                        }
                    }
                )
            requests.append(
                {
                    "updateCells": {
                        "start": {"sheetId": sid, "rowIndex": offset, "columnIndex": 0},
                        "fields": "userEnteredValue",
                        "rows": [
                            {"values": [{"userEnteredValue": {"stringValue": str(v)}} for v in row]}
                            for row in chunk
                        ],
                    }
                }
            )
            for j in range(max(offset, 1), offset + len(chunk)):
                a = assignments[j - 1]
                requests.append(
                    {
                        "createDeveloperMetadata": {
                            "developerMetadata": {
                                "metadataKey": "sitewide_row",
                                "metadataValue": a.row_key,
                                "visibility": "PROJECT",
                                "location": {
                                    "dimensionRange": {
                                        "sheetId": sid,
                                        "dimension": "ROWS",
                                        "startIndex": j,
                                        "endIndex": j + 1,
                                    }
                                },
                            }
                        }
                    }
                )
            requests.append(marker("sitewide_chunk", key))
            self.request("POST", url + ":batchUpdate", json={"requests": requests})
        self.request("POST", url + ":batchUpdate", json={"requests": [marker("sitewide_initialized", "1")]})
        return sid

    def read(self, b):
        doc = self.request(
            "GET",
            SHEETS + "/" + b.file_id,
            params={
                "includeGridData": "true",
                "fields": "sheets(properties(sheetId),data(rowData(values(userEnteredValue)),rowMetadata(developerMetadata(metadataKey,metadataValue))))",
            },
        )
        sheet = next((s for s in doc["sheets"] if s["properties"]["sheetId"] == b.sheet_id), None)
        if sheet is None:
            raise RuntimeError("sheet_missing")
        grid = sheet["data"][0]
        rows = []
        metadata = grid.get("rowMetadata", [])
        for i, r in enumerate(grid.get("rowData", [])):
            cells = []
            for v in r.get("values", [])[:5]:
                val = v.get("userEnteredValue", {})
                cells.append(
                    {"formula": val["formulaValue"]}
                    if "formulaValue" in val
                    else next(iter(val.values()), "")
                )
            keys = [
                m.get("metadataValue")
                for m in (metadata[i] if i < len(metadata) else {}).get("developerMetadata", [])
                if m.get("metadataKey") == "sitewide_row"
            ]
            rows.append((keys, (cells + [""] * 5)[:5]))
        return rows


def prepare(db, bid):
    b = db.get(Batch, bid)
    if b.initialized:
        return
    google = Google(db)
    if not b.file_id:
        fid = google.find(b.id)
        if not fid:
            if b.create_attempted:
                raise RuntimeError("awaiting_reconciliation")
            parent = google.folder(b.folder)
            b.create_attempted = True
            db.commit()
            fid = google.create(b, parent)
        b.file_id = fid
        db.commit()
    rows = db.query(Assignment).filter_by(batch_id=bid).order_by(Assignment.row_no).all()
    rows.extend(db.query(AssignmentHistory).filter_by(batch_id=bid).all())
    rows.sort(key=lambda a: a.row_no)
    b.sheet_id = google.initialize(b, rows)
    b.initialized, b.sheet_state = True, "ready"
    b.structure = {"header": HEADERS, "order": [a.row_key for a in rows], "extra": []}
    audit(db, None, "sheet.ready", bid)
    admin_notice(db, f"Файл заказа #{b.order_id} подготовлен. Откройте пакет в админке.", "ready:" + bid)
    enqueue(db, "sync:" + bid, "sync", {"batch": bid})


def apply_observations(db, b, rows):
    assignments = db.query(Assignment).filter_by(batch_id=b.id).order_by(Assignment.row_no).all()
    by_key = {a.row_key: a for a in assignments}
    keys = [key for tags, _ in rows[1:] for key in tags if key in by_key]
    counts = Counter(keys)
    unique = {}
    extras = []
    retired = {k for k, in db.query(AssignmentHistory.row_key).filter_by(batch_id=b.id)}
    for tags, cells in rows[1:]:
        if len(tags) == 1 and tags[0] in retired:
            continue
        if len(tags) == 1 and counts[tags[0]] == 1 and tags[0] in by_key:
            unique[tags[0]] = cells
        elif tags or any(cells[1:]):
            extras.append(cells)
    structure = {"header": rows[0][1] if rows else [], "order": keys, "extra": extras}
    changes = 0
    if b.structure != structure:
        audit(db, None, "sheet.structure", b.id, json.dumps([b.structure, structure], ensure_ascii=False))
        b.structure = structure
        changes += 1
    structural = structure["header"] != HEADERS
    any_done = False
    for a in assignments:
        item = db.get(OrderItem, a.item_id)
        cells = unique.get(a.row_key)
        if cells != a.observed and a.reported_at and cells and str(cells[4]).strip().lower() != "done":
            a.status_review = True
        if cells and str(cells[4]).strip().lower() == "done":
            a.status_review = False
        if cells != a.observed:
            audit(db, None, "sheet.row", a.item_id, json.dumps([a.observed, cells], ensure_ascii=False))
            a.observed = cells
            changes += 1
        a.disputed = bool(
            a.status_review
            or structural
            or not cells
            or cells[:4] != [a.approved_domain, *a.original[1:3], str(a.agreed_date or a.original[3])]
            or str(cells[4]).strip().lower() not in ("", "done")
        )
        placed = not a.disputed and str(cells[4]).strip().lower() == "done"
        if item.status != "unavailable":
            if placed:
                if item.status != "placed":
                    a.reported_at = now()
                item.status = "placed"
                any_done = True
            elif item.status == "placed":
                item.status = "pending"
                a.disputed = True
    if changes:
        admin_notice(db, f"Изменения строк заказа #{b.order_id}: {changes}. Подробности в журнале.")
    db.flush()
    order = db.get(Order, b.order_id)
    if any_done and order.status == "paid":
        order.status = "in_progress"
        order_notice(db, order, f"Заказ #{order.id} в работе.")
    total = (
        db.query(Assignment)
        .join(OrderItem)
        .filter(OrderItem.order_id == order.id, Assignment.disputed.is_(False), OrderItem.status == "placed")
        .count()
    )
    unresolved = any(
        (batch.structure or {}).get("extra") for batch in db.query(Batch).filter_by(order_id=order.id)
    )
    if total == order.links_count and not unresolved and order.status != "done":
        order.status = "done"
        audit(db, None, "order.done", order.id)
        order_notice(db, order, f"По заказу #{order.id} все размещения отмечены выполненными.")
    b.synced_at = now()
    b.sheet_state = "ready"


def sync(db, bid):
    b = db.get(Batch, bid)
    if not b.initialized:
        raise RuntimeError("sheet_not_ready")
    rows = Google(db).read(b)
    apply_observations(db, b, rows)


@router.post("/batches/{bid}/refresh")
def refresh(bid: str, db: Session = Depends(get_db)):
    b = db.get(Batch, bid)
    if not b:
        raise HTTPException(404)
    job = db.get(Job, ("sync:" if b.initialized else "sheet:") + bid)
    if job and job.state != "running":
        job.due, job.state = now(), "queued"
    db.commit()
    return {"queued": True}


def apply_date(db, p):
    from datetime import date

    b = db.get(Batch, p["batch"])
    a = db.query(Assignment).filter_by(row_key=p["key"], batch_id=b.id).first()
    if not a:
        return
    g = Google(db)
    rows = g.read(b)
    matches = [cells for keys, cells in rows if keys == [a.row_key]]
    if (
        len(matches) != 1
        or rows[0][1] != HEADERS
        or matches[0][:3] != [a.approved_domain, *a.original[1:3]]
        or matches[0][3] not in {p["before"], p["after"]}
    ):
        audit(db, p["actor"], "date.conflict", a.item_id)
        admin_notice(db, f"Проверьте конфликт даты позиции {a.item_id}.")
        return
    if matches[0][3] != p["after"]:
        lookup = {
            "developerMetadataLookup": {
                "metadataKey": "sitewide_row",
                "metadataValue": a.row_key,
                "visibility": "PROJECT",
            }
        }
        g.request(
            "POST",
            SHEETS + "/" + b.file_id + "/values:batchUpdateByDataFilter",
            json={
                "valueInputOption": "RAW",
                "data": [{"dataFilter": lookup, "values": [[None, None, None, p["after"]]]}],
            },
        )
    a.agreed_date = date.fromisoformat(p["after"])
    db.get(OrderItem, a.item_id).scheduled_date = a.agreed_date
    audit(db, p["actor"], "item.date", a.item_id, json.dumps([p["before"], p["after"]]))
    apply_observations(db, b, g.read(b))


@router.post("/batches/{bid}/reconcile")
def reconcile(bid: str, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Owner explicitly checked Drive after an ambiguous create. Search once more before allowing a retry."""
    from fulfillment import batch_for_update

    b = batch_for_update(db, bid)
    if b.file_id or b.sheet_state != "awaiting_reconciliation":
        raise HTTPException(409, "Сверка больше не требуется")
    try:
        found = Google(db).find(b.id)
    except Exception:
        raise HTTPException(503, "Поиск в Drive недоступен")
    if found:
        b.file_id = found
    else:
        b.create_attempted = False
    b.sheet_state = "queued"
    job = db.get(Job, "sheet:" + bid)
    job.due, job.state = now(), "queued"
    audit(db, user.id, "sheet.reconcile", bid, "found" if found else "owner_confirmed_absence")
    db.commit()
    return {"ok": True}
