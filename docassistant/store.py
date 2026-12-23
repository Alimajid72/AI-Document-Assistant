"""One workspace for each open page. Nothing is kept: closing the page or the program deletes the documents."""
from __future__ import annotations

import secrets
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import ai, checks, extraction, ocr, reading
from .models import Record


@dataclass
class Entry:
    id: str
    name: str
    size: int = 0
    state: str = "waiting"  # waiting, reading, done, failed
    error: str = ""
    record: Record | None = None
    document: reading.Document | None = None  # without the single words, to save memory
    quick: reading.Document | None = None  # the text while the AI still writes the summary
    progress: list[int] = field(default_factory=lambda: [0, 0])


class Budget:
    """Limits the AI use for one workspace and for one day, because every request can cost the owner money."""

    def __init__(self, per_day: int = 0):
        self.per_day, self.lock, self.day, self.used = per_day, threading.Lock(), date.today(), 0

    def take(self) -> None:
        with self.lock:
            if self.day != date.today():
                self.day, self.used = date.today(), 0
            if self.per_day and self.used >= self.per_day:
                raise ai.AiError("The AI limit for today is used up. Reading and searching without AI still work.")
            self.used += 1


class Limited:
    """An AI provider that counts."""

    def __init__(self, provider: ai.Provider, store: Store):
        self.provider, self.store = provider, store

    def ask(self, instructions, prompt, schema, pictures=()):
        with self.store.lock:
            if self.store.ai_limit and self.store.ai_used >= self.store.ai_limit:
                raise ai.AiError("The AI limit for one visit is used up. Reading and searching without AI still work.")
            self.store.ai_used += 1
        self.store.budget.take()
        return self.provider.ask(instructions, prompt, schema, pictures)

    @property
    def helper(self) -> Checker | None:
        second = getattr(self.provider, "helper", None)
        return second and Checker(second, self.store)


class Checker:
    """The second model. It works at most twice for each question, so only the limit of the day counts."""

    def __init__(self, provider: ai.Provider, store: Store):
        self.provider, self.store = provider, store

    def ask(self, instructions, prompt, schema, pictures=()):
        self.store.budget.take()
        return self.provider.ask(instructions, prompt, schema, pictures)


class Store:
    """The documents, answers and choices of one visitor."""

    def __init__(self, folder: Path, readers: threading.Semaphore | None = None, budget: Budget | None = None, ai_limit: int = 0):
        self.files = folder
        self.files.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.entries: dict[str, Entry] = {}
        self.talk: list[dict] = []
        self.layouts: dict[str, dict] = {}
        self.use_ai = self.use_web = True
        self.budget, self.ai_limit, self.ai_used = budget or Budget(), ai_limit, 0
        self.readers = readers or threading.Semaphore(2)  # shared by all visitors, so the computer is not overloaded
        self.pool = ThreadPoolExecutor(2 if readers is None else 1, thread_name_prefix="reader")  # one each, so nobody blocks the others

    def _check(self) -> None:
        checks.check_all([e.record for e in self.entries.values() if e.record])

    def add(self, name: str, data: bytes) -> Entry:
        with self.lock:
            used, stem = {e.name for e in self.entries.values()}, Path(name)
            unique, number = name, 2
            while unique in used:
                unique, number = f"{stem.stem} ({number}){stem.suffix}", number + 1
            entry = Entry(uuid.uuid4().hex, unique, len(data))
            (self.files / entry.id).write_bytes(data)
            self.entries[entry.id] = entry
            self._start(entry)
        return entry

    def _start(self, entry: Entry) -> None:
        self.pool.submit(self._read, entry)

    def _read(self, entry: Entry) -> None:
        with self.readers:
            with self.lock:
                if entry.id not in self.entries:
                    return
                entry.state = "reading"
            document = record = None
            error = ""
            try:
                def progress(done: int, count: int) -> None:
                    if entry.id not in self.entries:
                        raise InterruptedError  # removed, or the visitor left
                    entry.progress = [done, count]

                document = reading.read(entry.name, self.data(entry.id), progress)
                if not any(p.source in ("ocr", "none") for p in document.pages):
                    entry.quick = document  # its text is complete, so questions are possible while the AI writes the summary
                record = extraction.extract(document, self.provider())
                for page in document.pages:
                    page.words = []
                document.data = b""
            except (reading.ReadingError, ocr.OcrMissing) as problem:
                error = str(problem)
            except Exception as problem:  # one bad file must never stop the others
                error = f"{entry.name} could not be read ({type(problem).__name__})."
        with self.lock:
            if entry.id not in self.entries:
                return
            entry.error, entry.state = error, "failed" if error else "done"
            entry.document, entry.record = (None, None) if error else (document, record)
            entry.quick = None
            self._check()

    def read_again(self, entry: Entry) -> None:
        with self.lock:
            if entry.state in ("waiting", "reading"):
                return
            entry.state, entry.error, entry.progress = "waiting", "", [0, 0]
            self._start(entry)

    def changed(self) -> None:
        with self.lock:
            self._check()

    def remove(self, id_: str) -> None:
        with self.lock:
            gone = self.entries.pop(id_)
            self.talk[:] = [t for t in self.talk if id_ not in t["documents"] and gone.name not in {s["document"] for s in t["reply"]["sources"]}
                            and gone.name not in t["reply"]["text"]]  # nothing of a removed document stays in the answers
            (self.files / id_).unlink(missing_ok=True)
            self._check()

    def data(self, id_: str) -> bytes:
        return (self.files / id_).read_bytes()

    def picture(self, entry: Entry, number: int, longest: int):
        return reading.Document(entry.name, self.data(entry.id), entry.document.kind, [], "").picture(number, longest)

    def ready(self, ids: list[str] | None = None) -> list[Entry]:
        with self.lock:
            return [e for e in self.entries.values() if e.record and e.document and (not ids or e.id in ids)]

    def readable(self, ids: list[str] | None = None) -> list[reading.Document]:
        """The documents that can be asked. Their text is complete, but the summary may still be missing."""
        with self.lock:
            return [d for e in self.entries.values() if (not ids or e.id in ids) and (d := e.document if e.record else e.quick)]

    def provider(self) -> ai.Provider | None:
        provider = ai.connect() if self.use_ai else None
        return provider and Limited(provider, self)

    def close(self) -> None:
        with self.lock:
            self.entries.clear()
            self.talk.clear()
        self.pool.shutdown(wait=False, cancel_futures=True)
        shutil.rmtree(self.files, ignore_errors=True)


@dataclass
class Workspace:
    store: Store
    seen: float
    heard: float = 0.0


class Workspaces:
    SILENT = 15 * 60  # seconds. An open page gives a sign every 30 seconds. Without one, the browser crashed or the phone stopped it
    IDLE = 60 * 60  # a page that was left open without being used
    MOST = 200

    def __init__(self, folder: Path, ai_per_visit: int = 0, ai_per_day: int = 0):
        self.folder, self.ai_per_visit, self.budget = folder, ai_per_visit, Budget(ai_per_day)
        shutil.rmtree(folder, ignore_errors=True)  # left over if the computer went off
        folder.mkdir(parents=True, exist_ok=True)
        self.lock, self.readers = threading.Lock(), threading.Semaphore(2)
        self.open: dict[str, Workspace] = {}
        self.stopped = threading.Event()
        threading.Thread(target=self._clean, daemon=True).start()

    def new(self) -> str | None:
        """The secret name of a new, empty workspace, or None if too many are open."""
        self.sweep()
        with self.lock:
            if len(self.open) >= self.MOST:
                return None
            name = secrets.token_urlsafe(32)
            store = Store(self.folder / uuid.uuid4().hex, self.readers, self.budget, self.ai_per_visit)
            self.open[name] = Workspace(store, time.monotonic())
            return name

    def get(self, name: str) -> Store | None:
        with self.lock:
            found = self.open.get(name)
            if not found:
                return None
            found.seen = time.monotonic()
            return found.store

    def alive(self, name: str) -> bool:
        """The page is still open. This does not count as using it."""
        with self.lock:
            if name in self.open:
                self.open[name].heard = time.monotonic()
            return name in self.open

    def delete(self, name: str) -> None:
        with self.lock:
            found = self.open.pop(name, None)
        if found:
            found.store.close()

    def sweep(self) -> None:
        now = time.monotonic()
        with self.lock:
            old = [n for n, w in self.open.items() if now - w.seen > self.IDLE or now - max(w.seen, w.heard) > self.SILENT]
        for name in old:
            self.delete(name)

    def _clean(self) -> None:
        while not self.stopped.wait(15):
            self.sweep()

    def close(self) -> None:
        self.stopped.set()
        for name in list(self.open):
            self.delete(name)
        shutil.rmtree(self.folder, ignore_errors=True)
