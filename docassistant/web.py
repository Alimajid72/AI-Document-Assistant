"""The web server (FastAPI).

    python -m docassistant.web

Normally it answers only on this computer. It can also run online: APP_HOST is then the
public address (docs.example.com). Every open page gets its own empty workspace, which is deleted
when the page is closed. With APP_PASSWORD, only people who know the password can use it.
An online server must be behind HTTPS, which hosting services provide, and run as one process.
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
import uuid
import webbrowser
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai, chat, checks, export, finder, lookup, report, settings, speech
from .models import MONEY_TYPES
from .numbers import parse_amount, parse_date
from .store import Entry, Store, Workspaces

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
    everything: bool = False  # the whole conversation is on the screen, not only that about these documents
    explain: str = ""  # the answer that should be explained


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
    """Without a host it answers only on this computer. With a host it is online, where limits protect the owner."""
    if password and len(password) < 12:
        raise ValueError("APP_PASSWORD needs at least 12 characters.")
    allowed, wrong_tries, secret = {host} if host else LOCAL, [], secrets.token_hex(32)
    current: ContextVar[Store] = ContextVar("workspace")
    max_mb = settings.ONLINE_FILE_MB if host else settings.MAX_FILE_MB

    @asynccontextmanager
    async def life(app: FastAPI):
        online = {"ai_per_visit": settings.number("AI_PER_VISIT", 40), "ai_per_day": settings.number("AI_PER_DAY", 300)} if host else {}
        app.state.workspaces = Workspaces(folder or settings.ROOT / "data" / "open", **online)
        yield
        app.state.workspaces.close()

    app = FastAPI(title="AI Document Assistant", docs_url=None, redoc_url=None, lifespan=life)

    def store() -> Store:
        return current.get()

    def entry(id_: str, ready: bool = False) -> Entry:
        found = store().entries.get(id_)
        if not found:
            raise HTTPException(404, "This document does not exist any more.")
        if ready and not (found.record and found.document):
            raise HTTPException(409, "This document is not read yet.")
        return found

    def sign(until: str) -> str:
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
        path = request.url.path
        if path.startswith("/api/") and path not in ("/api/login", "/api/logout"):
            if host and password and not signed_in(request):
                return JSONResponse({"detail": "Sign in first."}, 401)
            if host and request.method == "POST":  # refuse a huge file before it is received
                size = request.headers.get("content-length", "")
                if "transfer-encoding" in request.headers or (size and (not size.isdigit() or int(size) > (max_mb + 1) * 1024 * 1024)):
                    return JSONResponse({"detail": f"The file is larger than {max_mb} MB."}, 413)
            if path not in ("/api/workspace", "/api/leave", "/api/alive"):
                found = app.state.workspaces.get(request.headers.get("x-workspace", ""))
                if not found:
                    return JSONResponse({"detail": "This workspace was closed."}, 410)
                current.set(found)
        response = await call_next(request)
        response.headers.update(SAFE_HEADERS)
        return response

    @app.exception_handler(Exception)
    async def unexpected(_: Request, __: Exception):
        return JSONResponse({"detail": "Something went wrong in the program. Please try again."}, 500)

    def short(e: Entry) -> dict:
        r = e.record
        return {
            "id": e.id, "name": e.name, "state": e.state, "askable": bool(e.quick or e.record and e.document), "error": e.error, "progress": e.progress if e.state == "reading" else [0, 0],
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
            "key_points": [k.model_dump() for k in r.key_points], "checklist": [c.model_dump() for c in r.checklist],
            "words": sum(len(p.text.split()) for p in e.document.pages),
            "text": [{"page": p.number, "text": p.text, "source": p.source, "confidence": round(p.confidence), "tables": p.tables if e.document.kind in ("text", "table") else []} for p in e.document.pages],
        }

    # --- sign in (online only)

    @app.post("/api/login")
    def login(body: Password):
        if not (host and password):
            raise HTTPException(404, "Not needed here.")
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

    # --- workspace: one for each open page

    @app.post("/api/workspace")
    def begin():
        name = app.state.workspaces.new()
        if not name:
            raise HTTPException(503, "Too many people are using the program right now. Please try again in a few minutes.")
        return {"workspace": name}

    @app.delete("/api/workspace")
    def end(request: Request):
        app.state.workspaces.delete(request.headers.get("x-workspace", ""))
        return {"ok": True}

    @app.post("/api/leave")
    def leave(request: Request):
        """The page was closed or refreshed: everything is deleted at once."""
        app.state.workspaces.delete(request.headers.get("x-workspace", ""))
        return {"ok": True}

    @app.post("/api/alive")
    def alive(request: Request):
        return {"open": app.state.workspaces.alive(request.headers.get("x-workspace", ""))}

    # --- state and AI

    @app.get("/api/state")
    def state():
        key = bool(settings.get("GEMINI_API_KEY"))
        with store().lock:  # never show a result before its checks are done
            documents = [short(e) for e in store().entries.values()]
        return {"online": bool(host), "password": bool(host and password), "max_mb": max_mb, "has_key": key, "ai": key and store().use_ai, "paid": settings.get("GEMINI_KEY_IS_PAID") == "yes", "web": store().use_web, "web_ready": bool(lookup.contact()), "documents": documents, "asked": len(store().talk)}

    @app.post("/api/key")
    def save_key(body: Key):
        if host:  # visitors must not change the key of the owner
            raise HTTPException(403, "The key can only be changed on the server.")
        file = settings.ENV_FILE
        lines = file.read_text(encoding="utf8").splitlines() if file.exists() else []
        lines = [x for x in lines if not x.startswith("GEMINI_API_KEY=")] + [f"GEMINI_API_KEY={body.key}"]
        file.write_text("\n".join(lines) + "\n", encoding="utf8")
        store().use_ai = True
        return {"ok": True}

    @app.post("/api/ai")
    def switch_ai(body: Switch):
        store().use_ai = body.on
        return {"ok": True}

    @app.post("/api/background")
    def switch_web(body: Switch):
        store().use_web = body.on
        return {"ok": True}

    # --- documents

    def check_room(count: int, size: int) -> None:
        entries = list(store().entries.values())
        if host and (len(entries) + count > settings.ONLINE_FILES or sum(e.size for e in entries) + size > settings.ONLINE_TOTAL_MB * 1024 * 1024):
            raise HTTPException(413, f"There is room for {settings.ONLINE_FILES} documents and {settings.ONLINE_TOTAL_MB} MB. Remove some documents first.")

    @app.post("/api/documents")
    async def upload(files: list[UploadFile]):
        added, limit = [], (settings.ONLINE_FILE_MB if host else settings.MAX_FILE_MB) * 1024 * 1024
        for file in files:
            data = await file.read(limit + 1)
            name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", (file.filename or "document").replace("\\", "/").split("/")[-1])[:150] or "document"
            if len(data) > limit:
                raise HTTPException(413, f"{name} is larger than {limit // 1024 // 1024} MB.")
            check_room(1, len(data))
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
        check_room(len(found), 0)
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
            store().changed()
            return full(e)

    @app.post("/api/documents/{id_}/confirm")
    def confirm(id_: str, body: Switch):
        with store().lock:
            e = entry(id_, ready=True)
            e.record.confirmed = body.on
            store().changed()
            return full(e)

    @app.post("/api/documents/{id_}/read")
    def read_again(id_: str):
        store().read_again(entry(id_))
        return {"ok": True}

    @app.delete("/api/documents/{id_}")
    def remove(id_: str):
        store().remove(entry(id_).id)
        return {"ok": True}

    # --- speech

    @app.post("/api/speech")
    async def spoken(request: Request):
        provider, data = store().provider(), bytearray()
        if not provider:
            raise HTTPException(409, "This needs the AI. Switch it on in Settings, or choose your language in the list.")
        async for part in request.stream():
            data += part
            if len(data) > speech.MOST_BYTES:
                raise HTTPException(413, "The recording is too long. Speak for up to one minute.")
        try:
            return {"text": await run_in_threadpool(speech.write_down, bytes(data), provider)}
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        except ai.AiError as error:
            raise HTTPException(502, str(error)) from None

    # --- conversation

    def about(documents: list[str]) -> list[dict]:
        """The conversation about one document. Without a document, everything."""
        return [t for t in store().talk if not documents or t["documents"] == documents]

    @app.get("/api/chat")
    def conversation(document: str = ""):
        return about([document] if document else [])

    @app.delete("/api/chat")
    def forget(document: str = ""):
        gone = about([document] if document else [])
        store().talk[:] = [t for t in store().talk if t not in gone]
        return {"ok": True}

    @app.post("/api/chat")
    def ask(body: Question):
        documents = store().readable(body.documents)
        if not documents:
            raise HTTPException(409, "Add a document first, and wait until it is read.")
        provider = store().provider()
        question, hint = body.question, ""
        if body.explain:
            earlier = next((t for t in store().talk if t["id"] == body.explain), None)
            if not earlier:
                raise HTTPException(404, "This answer does not exist any more.")
            question = f"Explain more: {earlier['question'].removeprefix('Explain more: ')}"
            hint = ("The user pressed a button under your answer to the last part of this question and wants to understand it better. Speak to the user as you. Explain step by step which passages lead to it, "
                    "with their page, what each term means in plain words, why such a rule is usual, what it means for the user in practice with an example, and what the user can do now. "
                    "Fill general with at least five sentences. Do not repeat the earlier answer. Write in the language of the question after the colon.")
        history = [(t["question"], "\n".join(filter(None, [t["reply"]["text"], t["reply"]["advice"], *(f'(from {s["document"]}, page {s["page"]})' for s in t["reply"]["sources"][:10])]))) for t in about([] if body.everything else body.documents)]
        try:
            reply = chat.ask(question, documents, provider, history, web=store().use_web, hint=hint) if provider else chat.search(question, documents)
        except ai.AiError as error:  # there is always an answer: the passages that the program finds itself
            reply = chat.search(question, documents, problem=str(error))
        finder.add(reply, question, documents)
        if reply.sources and len(documents) > 1:
            reply.without = [d.name for d in documents if d.name not in {s.document for s in reply.sources}]
        ids = {e.name: e.id for e in list(store().entries.values())}
        data = reply.model_dump()
        waiting = sum(e.state in ("waiting", "reading") and e.name not in {d.name for d in documents} for e in list(store().entries.values()) if not body.documents or e.id in body.documents)
        if waiting:
            note = f"{waiting} {'document is' if waiting == 1 else 'documents are'} still being read and could not be searched yet."
            data["warning"] = f"{data['warning']} {note}" if data["warning"] else note
        for source in data["sources"]:
            source["id"] = ids.get(source["document"])
        store().talk.append({"id": uuid.uuid4().hex, "question": question, "documents": body.documents, "reply": data})
        return data

    @app.post("/api/chat/{id_}/web")
    def references(id_: str):
        turn, provider = next((t for t in store().talk if t["id"] == id_), None), store().provider()
        if not turn:
            raise HTTPException(404, "This answer does not exist any more.")
        if not provider or not lookup.contact():
            raise HTTPException(409, "This needs the AI. Switch it on in Settings.")
        try:
            turn["reply"]["web"] = chat.references(turn["question"], turn["reply"]["text"], provider).model_dump()
        except ai.AiError as error:
            raise HTTPException(502, str(error)) from None
        return turn["reply"]

    @app.delete("/api/chat/{id_}")
    def forget_one(id_: str):
        store().talk[:] = [t for t in store().talk if t["id"] != id_]
        return {"ok": True}

    # --- export

    @app.get("/api/layouts")
    def layouts():
        return {"columns": export.COLUMNS, "saved": store().layouts}

    @app.put("/api/layouts/{name}")
    def save_layout(name: str, body: Layout):
        if not name.strip() or set(body.columns) - set(export.COLUMNS) or len(set(body.columns)) != len(body.columns):
            raise HTTPException(422, "Choose a name and at least one column.")
        store().layouts[name.strip()[:60]] = body.model_dump()
        return {"ok": True}

    @app.get("/api/export/{kind}")
    def download(kind: str, layout: str = "", document: str = "", results: bool = True, talk: bool = False, text: bool = False, turn: str = ""):
        ready = store().ready([document] if document else None)
        if not ready and (results or not talk or kind not in ("docx", "pdf")):
            raise HTTPException(409, "There is nothing to export yet.")
        chosen = store().layouts.get(layout, {})
        with store().lock:
            records = [e.record.model_copy(deep=True, update={"file": e.name}) for e in ready]
            failed = {e.name: e.error for e in store().entries.values() if e.state == "failed" and not document}
        columns, names = chosen.get("columns"), chosen.get("names")
        file_name = f"{Path(ready[0].name).stem if document and ready else f'Documents {date.today()}'}.{kind}"
        if kind == "xlsx":
            data, mime = export.to_excel(records, [e.document for e in ready], columns, names, failed), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif kind in ("docx", "pdf"):
            parts = report.build(records, [e.document for e in ready], [t for t in about([document] if document else []) if not turn or t["id"] == turn] if talk else [], text, results)
            data, mime = (report.to_word(parts), "application/vnd.openxmlformats-officedocument.wordprocessingml.document") if kind == "docx" else (report.to_pdf(parts), "application/pdf")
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
        settings.MAX_PAGES = settings.ONLINE_PAGES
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
