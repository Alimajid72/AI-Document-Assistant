"""Keeps documents and results in a private folder on this computer, so they survive a restart."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import ai, checks, extraction, facts, ocr, reading
from .models import Record


@dataclass
class Entry:
    id: str
    name: str
    state: str = "waiting"  # waiting, reading, done, failed
    error: str = ""
    added: str = ""
    record: Record | None = None
    document: reading.Document | None = None  # without the single words, to save memory
    progress: list[int] = field(default_factory=lambda: [0, 0])


class Store:
    def __init__(self, folder: Path, workers: int = 2):
        self.files = folder / "files"
        self.files.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(folder / "documents.db", check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, number INTEGER, name TEXT, state TEXT, error TEXT,"
                        " added TEXT, record TEXT, kind TEXT, pages TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS talk (number INTEGER PRIMARY KEY, question TEXT, reply TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS options (name TEXT PRIMARY KEY, value TEXT)")
        self.db.commit()
        self.entries: dict[str, Entry] = {}
        self.pool = ThreadPoolExecutor(workers, thread_name_prefix="reader")
        self._load()

    # --- documents

    def _load(self) -> None:
        rows = self.db.execute("SELECT id, name, state, error, added, record, kind, pages FROM documents ORDER BY number").fetchall()
        for id_, name, state, error, added, record, kind, pages in rows:
            entry = Entry(id_, name, state, error, added)
            if record:
                entry.record = Record.model_validate_json(record)
                entry.document = reading.Document(name, b"", kind, [reading.Page(**p) for p in json.loads(pages)], entry.record.fingerprint)
                if entry.record.method == "rules" and not entry.record.details:  # read by an older version
                    entry.record.details = facts.collect(entry.document, entry.record)
            self.entries[id_] = entry
        self._check()
        for entry in self.entries.values():  # the program was closed while reading
            if entry.state in ("waiting", "reading"):
                self._start(entry)

    def _save(self, entry: Entry) -> None:
        pages = entry.document and json.dumps([
            {"number": p.number, "text": p.text, "source": p.source, "confidence": p.confidence, "tables": p.tables} for p in entry.document.pages])
        self.db.execute("UPDATE documents SET state=?, error=?, record=?, kind=?, pages=? WHERE id=?", (
            entry.state, entry.error, entry.record and entry.record.model_dump_json(), entry.document and entry.document.kind, pages, entry.id))
        self.db.commit()

    def _check(self) -> None:
        checks.check_all([e.record for e in self.entries.values() if e.record])

    def add(self, name: str, data: bytes) -> Entry:
        with self.lock:
            used, stem = {e.name for e in self.entries.values()}, Path(name)
            unique, number = name, 2
            while unique in used:
                unique, number = f"{stem.stem} ({number}){stem.suffix}", number + 1
            entry = Entry(uuid.uuid4().hex, unique, added=datetime.now().isoformat(timespec="seconds"))
            (self.files / entry.id).write_bytes(data)
            self.db.execute("INSERT INTO documents (id, number, name, state, error, added) VALUES (?, (SELECT COALESCE(MAX(number), 0) + 1 FROM documents), ?, ?, '', ?)",
                            (entry.id, unique, entry.state, entry.added))
            self.db.commit()
            self.entries[entry.id] = entry
        self._start(entry)
        return entry

    def _start(self, entry: Entry) -> None:
        self.pool.submit(self._read, entry)

    def _read(self, entry: Entry) -> None:
        with self.lock:
            if entry.id not in self.entries:
                return
            entry.state = "reading"
        document = record = None
        error = ""
        try:
            def progress(done: int, count: int) -> None:
                entry.progress = [done, count]

            document = reading.read(entry.name, self.data(entry.id), progress)
            record = extraction.extract(document, self.provider())
            for page in document.pages:
                page.words = []
            document.data = b""
        except (reading.ReadingError, ocr.OcrMissing) as problem:
            error = str(problem)
        except Exception as problem:  # one bad file must never stop the others
            error = f"{entry.name} could not be read ({type(problem).__name__})."
        with self.lock:
            if entry.id not in self.entries:  # removed while it was being read
                return
            entry.error, entry.state = error, "failed" if error else "done"
            entry.document, entry.record = (None, None) if error else (document, record)
            self._save(entry)
            self._check()

    def read_again(self, entry: Entry) -> None:
        with self.lock:
            if entry.state in ("waiting", "reading"):
                return
            entry.state, entry.error, entry.progress = "waiting", "", [0, 0]
            self._save(entry)
        self._start(entry)

    def change(self, entry: Entry) -> None:
        with self.lock:
            self._save(entry)
            self._check()

    def remove(self, id_: str) -> None:
        with self.lock:
            self.entries.pop(id_)
            self.db.execute("DELETE FROM documents WHERE id=?", (id_,))
            self.db.commit()
            (self.files / id_).unlink(missing_ok=True)
            self._check()

    def data(self, id_: str) -> bytes:
        return (self.files / id_).read_bytes()

    def picture(self, entry: Entry, number: int, longest: int):
        return reading.Document(entry.name, self.data(entry.id), entry.document.kind, [], "").picture(number, longest)

    def ready(self, ids: list[str] | None = None) -> list[Entry]:
        with self.lock:
            return [e for e in self.entries.values() if e.record and e.document and (not ids or e.id in ids)]

    # --- options, conversation, AI

    def option(self, name: str, default):
        with self.lock:
            row = self.db.execute("SELECT value FROM options WHERE name=?", (name,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_option(self, name: str, value) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO options VALUES (?, ?)", (name, json.dumps(value)))
            self.db.commit()

    def provider(self) -> ai.Provider | None:
        return ai.connect() if self.option("use_ai", True) else None

    def talk(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT question, reply FROM talk ORDER BY number").fetchall()
        return [{"question": q, "reply": json.loads(r)} for q, r in rows]

    def add_talk(self, question: str, reply: dict) -> None:
        with self.lock:
            self.db.execute("INSERT INTO talk (question, reply) VALUES (?, ?)", (question, json.dumps(reply)))
            self.db.commit()

    def clear_talk(self) -> None:
        with self.lock:
            self.db.execute("DELETE FROM talk")
            self.db.commit()

    def close(self) -> None:
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.db.close()
