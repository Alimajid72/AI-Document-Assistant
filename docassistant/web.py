"""The web server (FastAPI).

    python -m docassistant.web

Normally it answers only on this computer. It can also run online for one owner:
APP_HOST is then the public address (docs.example.com) and APP_PASSWORD the password.
An online server must be behind HTTPS, which hosting services provide.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import re
import secrets
import socket
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai, chat, checks, export, settings
from .models import MONEY_TYPES
from .numbers import parse_amount, parse_date
from .store import Entry, Store

HOST, PORT = "127.0.0.1", 8620
PAGES = Path(__file__).resolve().parent / "static"
SAMPLES = settings.ROOT / "samples" / "documents"
SAMPLE_FILES = ("invoice_04.pdf", "invoice_33.jpg", "office_rental_agreement.pdf", "bank_statement.pdf",
                "sales_2026.xlsx", "service_agreement.docx")
LOCAL = {"127.0.0.1", "localhost"}
COOKIE, STAY = "__Host-session", 30 * 24 * 3600
MAX_WRONG, WRONG_TIME = 20, 15 * 60
SAFE_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
}


class Fields(BaseModel):
    values: dict[str, str]


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    documents: list[str] = []


class Key(BaseModel):
    key: str = Field(min_length=10, max_length=300, pattern=r"^[\w.\-]+$")


class Password(BaseModel):
    password: str = Field(max_length=300)


class Switch(BaseModel):
    on: bool


class Layout(BaseModel):
    columns: list[str] = Field(min_length=1)
    names: dict[str, str] = {}


def create_app(folder: Path | None = None, host: str = "", password: str = "") -> FastAPI:
    """Without a host it is private to this computer. With a host, everything needs the password."""
    if host and len(password) < 12:
        raise ValueError("Online use needs an APP_PASSWORD with at least 12 characters.")
    allowed, wrong_tries = {host} if host else LOCAL, []

    @asynccontextmanager
    async def life(app: FastAPI):
        app.state.store = Store(folder or settings.ROOT / "data")
        yield
        app.state.store.close()

    app = FastAPI(title="AI Document Assistant", docs_url=None, redoc_url=None, lifespan=life)

    def store() -> Store:
        return app.state.store

    def entry(id_: str, ready: bool = False) -> Entry:
        found = store().entries.get(id_)
        if not found:
            raise HTTPException(404, "This document does not exist any more.")
        if ready and not (found.record and found.document):
            raise HTTPException(409, "This document is not read yet.")
        return found

    def sign(until: str) -> str:
        secret = store().option("session_secret", "")
        if not secret:
            secret = secrets.token_hex(32)
            store().set_option("session_secret", secret)
        return hmac.new(f"{secret}{password}".encode(), until.encode(), hashlib.sha256).hexdigest()

    def signed_in(request: Request) -> bool:
        until, _, signature = request.cookies.get(COOKIE, "").partition(".")
        return until.isascii() and until.isdigit() and int(until) > time.time() and hmac.compare_digest(signature.encode(), sign(until).encode())

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Another website open in the same browser must not be able to read or change anything here.
        if (request.url.hostname or "") not in allowed:
            return JSONResponse({"detail": "Wrong address."}, 403)
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and (
            (origin and urlsplit(origin).netloc != request.headers.get("host")) or request.headers.get("x-app") != "docassistant"
        ):
            return JSONResponse({"detail": "Not allowed."}, 403)
        if host and request.url.path.startswith("/api/") and request.url.path != "/api/login" and not signed_in(request):
            return JSONResponse({"detail": "Sign in first."}, 401)
        response = await call_next(request)
        response.headers.update(SAFE_HEADERS)
        return response

    @app.exception_handler(Exception)
    async def unexpected(_: Request, __: Exception):
        return JSONResponse({"detail": "Something went wrong in the program. Your documents are safe."}, 500)

    def short(e: Entry) -> dict:
        r = e.record
        return {
            "id": e.id, "name": e.name, "added": e.added, "state": e.state, "error": e.error, "progress": e.progress if e.state == "reading" else [0, 0],
            "status": r.status if r else None, "type": r.document_type if r else None, "supplier": r.supplier if r else None,
            "total": f"{r.total:,.2f}" if r and r.total is not None else None, "currency": r.currency if r else None,
            "pages": r.pages if r else 0, "kind": e.document.kind if e.document else None, "method": r.method if r else None,
        }

    def full(e: Entry) -> dict:
        r = e.record
        show = lambda v: "" if v is None else f"{v:,.2f}" if isinstance(v, Decimal) else str(v)  # noqa: E731
        fields = [{"name": n, "label": label, "value": show(getattr(r, n)), "page": r.source_pages.get(n),
                   "problem": n in r.problem_fields and n not in r.corrected, "corrected": n in r.corrected} for n, label in checks.NAMES.items()]
        return short(e) | {
            "issues": r.issues, "summary": r.summary, "confirmed": r.confirmed, "scanned": r.scanned,
            "fields": fields if r.document_type in MONEY_TYPES else [],
            "line_items": [[i.description, "" if i.quantity is None else f"{i.quantity.normalize():f}", show(i.unit_price), show(i.amount)] for i in r.line_items],
            "transactions": [[show(t.date), t.description, show(t.amount), show(t.balance)] for t in r.transactions],
            "balances": [show(r.opening_balance), show(r.closing_balance)] if r.document_type == "bank_statement" else None,
            "details": [d.model_dump() for d in r.details],
            "text": [{"page": p.number, "text": p.text, "source": p.source, "confidence": round(p.confidence), "tables": p.tables if e.document.kind in ("text", "table") else []} for p in e.document.pages],
        }

    # --- sign in (online only)

    @app.post("/api/login")
    def login(body: Password):
        if not host:
            raise HTTPException(404, "Not needed on this computer.")
        now = time.time()
        wrong_tries[:] = [t for t in wrong_tries if t > now - WRONG_TIME]
        if len(wrong_tries) >= MAX_WRONG:
            raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.")
        if not hmac.compare_digest(body.password.encode(), password.encode()):
            wrong_tries.append(now)
            raise HTTPException(403, "This password is not right.")
        until = str(int(now) + STAY)
        reply = JSONResponse({"ok": True})
        reply.set_cookie(COOKIE, f"{until}.{sign(until)}", max_age=STAY, path="/", secure=True, httponly=True, samesite="strict")
        return reply

    @app.post("/api/logout")
    def logout():
        reply = JSONResponse({"ok": True})
        reply.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
        return reply

    # --- state and AI

    @app.get("/api/state")
    def state():
        key = bool(settings.get("GEMINI_API_KEY"))
        with store().lock:  # never show a result before its checks are done
            documents = [short(e) for e in store().entries.values()]
        return {"online": bool(host), "has_key": key, "ai": key and store().option("use_ai", True), "documents": documents}

    @app.post("/api/key")
    def save_key(body: Key):
        file = settings.ENV_FILE
        lines = file.read_text(encoding="utf8").splitlines() if file.exists() else []
        lines = [x for x in lines if not x.startswith("GEMINI_API_KEY=")] + [f"GEMINI_API_KEY={body.key}"]
        file.write_text("\n".join(lines) + "\n", encoding="utf8")
        store().set_option("use_ai", True)
        return {"ok": True}

    @app.post("/api/ai")
    def switch_ai(body: Switch):
        store().set_option("use_ai", body.on)
        return {"ok": True}

    # --- documents

    @app.post("/api/documents")
    async def upload(files: list[UploadFile]):
        added, limit = [], settings.MAX_FILE_MB * 1024 * 1024
        for file in files:
            data = await file.read(limit + 1)
            name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", (file.filename or "document").replace("\\", "/").split("/")[-1])[:150] or "document"
            if len(data) > limit:
                raise HTTPException(413, f"{name} is larger than {settings.MAX_FILE_MB} MB.")
            added.append(short(await run_in_threadpool(store().add, name, data)))
        return added

    @app.get("/api/documents/{id_}")
    def one(id_: str):
        with store().lock:
            return full(entry(id_, ready=True))

    @app.get("/api/documents/{id_}/pages/{number}")
    def page(id_: str, number: int, size: int = 1500):
        e = entry(id_, ready=True)
        if not 1 <= number <= len(e.document.pages):
            raise HTTPException(404, "This page does not exist.")
        if e.document.kind not in ("pdf", "picture"):
            raise HTTPException(404, "This file has no page picture.")
        out = io.BytesIO()
        store().picture(e, number, min(max(size, 100), 3000)).save(out, "JPEG", quality=88)
        return Response(out.getvalue(), media_type="image/jpeg")

    @app.get("/api/documents/{id_}/file")
    def original(id_: str):
        e = entry(id_)
        # Always a download: a file from somewhere else must never open as a page of this program.
        return Response(store().data(id_), media_type="application/octet-stream",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(e.name)}"})

    @app.post("/api/samples")
    def samples():
        found = [SAMPLES / n for n in SAMPLE_FILES if (SAMPLES / n).exists()]
        if not found:
            raise HTTPException(404, "The sample documents are missing.")
        return [short(store().add(f"Sample {f.name}", f.read_bytes())) for f in found]

    @app.patch("/api/documents/{id_}")
    def correct(id_: str, body: Fields):
        with store().lock:
            e = entry(id_, ready=True)
            new, wrong = {}, []
            for name, text in body.values.items():
                text = text.strip()
                if name not in checks.NAMES:
                    raise HTTPException(422, "Unknown field.")
                value, unclear = (text or None), False
                if text and name == "invoice_date":
                    value, unclear = parse_date(text)
                    hint = "Write the date as 2026-12-31."
                elif text and name in ("net", "vat", "total"):
                    value, unclear = parse_amount(text) if re.search(r"^[-\d.,' ]+$", text) else (None, True)
                    hint = f"{checks.NAMES[name]}: write the amount as 1234.50."
                if text and (value is None or unclear):
                    wrong.append(hint)
                new[name] = value
            if wrong:
                raise HTTPException(422, " ".join(wrong))
            for name, value in new.items():
                setattr(e.record, name, value)
                if name == "vat":
                    e.record.vat_lines = []
                if name not in e.record.corrected:
                    e.record.corrected.append(name)
            e.record.confirmed = False
            store().change(e)
            return full(e)

    @app.post("/api/documents/{id_}/confirm")
    def confirm(id_: str, body: Switch):
        with store().lock:
            e = entry(id_, ready=True)
            e.record.confirmed = body.on
            store().change(e)
            return full(e)

    @app.post("/api/documents/{id_}/read")
    def read_again(id_: str):
        store().read_again(entry(id_))
        return {"ok": True}

    @app.delete("/api/documents/{id_}")
    def remove(id_: str):
        store().remove(entry(id_).id)
        return {"ok": True}

    # --- conversation

    @app.get("/api/chat")
    def conversation():
        return store().talk()

    @app.delete("/api/chat")
    def forget():
        store().clear_talk()
        return {"ok": True}

    @app.post("/api/chat")
    def ask(body: Question):
        documents = [e.document for e in store().ready(body.documents)]
        if not documents:
            raise HTTPException(409, "Add a document first, and wait until it is read.")
        provider = store().provider()
        history = [(t["question"], t["reply"]["text"]) for t in store().talk()]
        try:
            reply = chat.ask(body.question, documents, provider, history) if provider else chat.search(body.question, documents)
        except ai.AiError as error:
            raise HTTPException(502, str(error)) from None
        ids = {e.name: e.id for e in store().ready()}
        data = reply.model_dump()
        waiting = sum(e.state in ("waiting", "reading") for e in list(store().entries.values()) if not body.documents or e.id in body.documents)
        if waiting:
            note = f"{waiting} {'document is' if waiting == 1 else 'documents are'} still being read and could not be searched yet."
            data["warning"] = f"{data['warning']} {note}" if data["warning"] else note
        for source in data["sources"]:
            source["id"] = ids.get(source["document"])
        store().add_talk(body.question, data)
        return data

    # --- export

    @app.get("/api/layouts")
    def layouts():
        return {"columns": export.COLUMNS, "saved": store().option("layouts", {})}

    @app.put("/api/layouts/{name}")
    def save_layout(name: str, body: Layout):
        if not name.strip() or set(body.columns) - set(export.COLUMNS) or len(set(body.columns)) != len(body.columns):
            raise HTTPException(422, "Choose a name and at least one column.")
        saved = store().option("layouts", {})
        saved[name.strip()[:60]] = body.model_dump()
        store().set_option("layouts", saved)
        return {"ok": True}

    @app.get("/api/export/{kind}")
    def download(kind: str, layout: str = "", document: str = ""):
        ready = store().ready([document] if document else None)
        if not ready:
            raise HTTPException(409, "There is nothing to export yet.")
        chosen = store().option("layouts", {}).get(layout, {})
        with store().lock:
            records = [e.record.model_copy(deep=True, update={"file": e.name}) for e in ready]
            failed = {e.name: e.error for e in store().entries.values() if e.state == "failed" and not document}
        columns, names = chosen.get("columns"), chosen.get("names")
        file_name = f"{Path(ready[0].name).stem if document else f'Documents {date.today()}'}.{kind}"
        if kind == "xlsx":
            data, mime = export.to_excel(records, [e.document for e in ready], columns, names, failed), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif kind == "csv":
            data, mime = export.to_csv(records, columns, names), "text/csv; charset=utf-8"
        elif kind == "json":
            data, mime = export.to_json(records), "application/json"
        else:
            raise HTTPException(404, "Unknown format.")
        return Response(data, media_type=mime, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(file_name)}"})

    @app.get("/")
    def start_page():
        return FileResponse(PAGES / "index.html")

    app.mount("/static", StaticFiles(directory=PAGES), name="static")
    return app


def main() -> None:
    import uvicorn

    public = settings.get("APP_HOST")
    if public:
        app = create_app(host=public, password=settings.get("APP_PASSWORD"))
        uvicorn.run(app, host="0.0.0.0", port=int(settings.get("PORT", str(PORT))), log_level="warning")
        return
    address = f"http://{HOST}:{PORT}"
    with socket.socket() as test:
        running = test.connect_ex((HOST, PORT)) == 0
    if running:
        print("The program is already running. Opening it in the browser.")
        webbrowser.open(address)
        return
    if settings.get("OPEN_BROWSER", "yes") == "yes":
        threading.Timer(1.5, webbrowser.open, [address]).start()
    print(f"AI Document Assistant: {address}\nClose this window to stop the program.")
    uvicorn.run(create_app(), host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
