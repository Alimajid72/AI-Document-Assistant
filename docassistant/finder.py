"""Where do these words stand? The program looks in every page itself, so nothing depends on the AI alone."""
from __future__ import annotations

import re

from .chat import Reply, Source
from .reading import Document

AROUND, MOST, SHORT = 80, 30, 5
SAME = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ة": "ہ", "ه": "ہ", "ۂ": "ہ", "أ": "ا", "إ": "ا", "’": "'", "‘": "'", "“": '"', "”": '"'})


def _fold(text: str) -> str:
    """Capital letters and different forms of the same letter count as equal. The length stays the same."""
    return "".join(low if len(low := c.lower()) == 1 else c for c in text.translate(SAME))


def words(request: str, documents: list[Document]) -> list[Source]:
    """Every page that contains the request as it is written."""
    wanted = _fold(" ".join(request.split())).strip(" .?!،؟।\"'")
    if not wanted:
        return []
    start = r"(?<![\w.,])" if wanted[0].isdigit() else r"(?<!\w)" if wanted[0].isalnum() and wanted[0] < "\u0e00" else ""  # Thai or Chinese has no spaces
    end = r"(?![.,]?\d)" if wanted[-1].isdigit() else ""
    pattern, places = re.compile(start + re.escape(wanted) + end), []
    for document in documents:
        for page in document.pages:
            text = " ".join(page.text.split())
            hits = list(pattern.finditer(_fold(text)))
            if hits:
                a, b = max(0, hits[0].start() - AROUND), min(len(text), hits[0].end() + AROUND)
                a, b = (text.find(" ", a) + 1 if a else 0), (max(text.rfind(" ", 0, b), hits[0].end()) if b < len(text) else b)
                a = min(a, hits[0].start())
                places.append(Source(document=document.name, page=page.number, text=f"{'… ' * (a > 0)}{text[a:b]}{' …' * (b < len(text))}"))
    return places


def add(reply: Reply, request: str, documents: list[Document]) -> None:
    """For a word or a short phrase, add the pages that hold it and that the answer did not name."""
    if len(request.split()) > SHORT:
        return
    named = {(s.document, s.page) for s in reply.sources}
    more = [s for s in words(request, documents) if (s.document, s.page) not in named]
    if more and not reply.found:
        reply.warning = " ".join(filter(None, [reply.warning, "But these pages hold the words themselves."]))
    reply.sources += more[:MOST]
