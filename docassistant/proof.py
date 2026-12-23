"""Does it really stand in the documents? What the user sees as proof is always the text of the document, never that of the AI."""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from functools import lru_cache
from decimal import Decimal
from difflib import SequenceMatcher

from pydantic import BaseModel, Field

from .numbers import CURRENCIES, MONTHS, parse_amount, parse_date
from .reading import Document, Page


class Quote(BaseModel):
    document: str = Field(description="File name")
    page: int
    text: str = Field(description="Short passage copied exactly from that page, one line or sentence")


class Source(BaseModel):
    document: str
    page: int
    text: str


TOKEN = re.compile(r"\d[\d.,']*\d|\w+")
DATE = re.compile(r"\b(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}(?:[/-]|\.\s?)\d{1,2}(?:[/-]|\.\s?)(?:\d{4}|\d{2})"
                  rf"|\d{{1,2}}(?:st|nd|rd|th)?\.?[\s-]+(?:{'|'.join(MONTHS)})\.?,?[\s-]+\d{{4}}"
                  rf"|(?:{'|'.join(MONTHS)})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}})\b", re.I)
SIGNS = {c.lower() for c in CURRENCIES}


def _same(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower()


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", _same(text))


def _in_order(wanted: list[str], text: str) -> str | None:
    """The passage that holds all these words in this order. In tables and columns other words can stand between them."""
    tokens = [(_same(m.group()), m.start(), m.end()) for m in TOKEN.finditer(text)]
    longest, best = 3 * len(wanted) + 12, None
    for i, (token, *_) in enumerate(tokens):
        if token != wanted[0]:
            continue
        at = i
        for word in wanted[1:]:
            at = next((j for j in range(at + 1, min(len(tokens), i + longest)) if tokens[j][0] == word), None)
            if at is None:
                break
        if at is not None and (best is None or at - i < best[1] - best[0]):
            best = i, at
    if not best:
        return None
    a, b = tokens[best[0]][1], tokens[best[1]][2]
    start, end = text.rfind("\n", 0, a) + 1, text.find("\n", b)
    lines = text[start:end if end >= 0 else None]  # whole lines, so that no part of a table row is cut off
    return "\n".join(" ".join(x.split()) for x in (lines if len(lines) < 400 else text[a:b]).split("\n") if x.strip())


def prove(quote: Quote, documents: list[Document]) -> Source | None:
    """Find the quote. A wrong page or file is put right, an invented quote is dropped."""
    wanted = _plain(quote.text)
    if len(wanted) < 2:
        return None
    pages = [(d, p) for d in documents for p in d.pages]
    pages.sort(key=lambda x: (x[0].name != quote.document, x[1].number != quote.page))
    for d, p in pages:
        if wanted in _plain(p.text):
            return Source(document=d.name, page=p.number, text=quote.text)
    words = [w for w in map(_same, TOKEN.findall(quote.text)) if w not in SIGNS]
    if len(words) > 1:
        for d, p in pages:
            if passage := _in_order(words, p.text):
                return Source(document=d.name, page=p.number, text=passage)
    for d, p in pages[:1]:  # OCR text can differ by a letter
        text = _plain(p.text)
        if p.source == "ocr" and len(wanted) > 15:
            m = SequenceMatcher(None, text, wanted, autojunk=False)
            if sum(b.size for b in m.get_matching_blocks() if b.size > 3) / len(wanted) > 0.92:
                return Source(document=d.name, page=p.number, text=quote.text)
    return None


@lru_cache(maxsize=5000)  # the same pages are needed for every question
def facts(text: str) -> list[tuple[str, set]]:
    """The dates and numbers of a text, each with every value that it can mean: 01-09-2026 and 1 September 2026 are the same day."""
    found: list[tuple[str, set]] = []

    def day(m: re.Match) -> str:
        values: set[date | None] = {parse_date(m.group(), order)[0] for order in ("dmy", "mdy")} - {None}
        if values:
            found.append((m.group(), values))
        return " " * len(m.group()) if values else m.group()

    for m in re.finditer(r"\d[\d.,']*\d|\d", DATE.sub(day, text)):
        found.append((m.group(), {v for mark in ",." if (v := parse_amount(m.group(), mark)[0]) is not None}))
    return found


def _weighty(raw: str) -> bool:
    return sum(c.isdigit() for c in raw) > 2


def unknown(answer: str, documents: list[Document], allowed: str = "") -> list[str]:
    """Dates and larger numbers of the answer that stand neither in the documents nor in the question."""
    for d in documents:
        answer = answer.replace(d.name, " ")
    texts = [allowed, *(p.text for d in documents for p in d.pages)]
    values: set[date | Decimal] = set().union(*(v for t in texts for _, v in facts(t)))
    values |= {Decimal(v.year) for v in values if isinstance(v, date)}
    digits = " ".join(re.sub(r"\D", "", t) for t in texts)
    return [raw for raw, v in facts(answer) if _weighty(raw) and v and not v & values
            and not (len(only := re.sub(r"\D", "", raw)) > 5 and only in digits and not DATE.fullmatch(raw))]


def evidence(question: str, answer: str, documents: list[Document], most: int = 4) -> list[Source]:
    """If the AI gave no usable quote: the lines that hold the dates and numbers of its answer."""
    for d in documents:
        answer = answer.replace(d.name, " ")
    words = {w for w in map(_same, TOKEN.findall(f"{question} {answer}")) if len(w) > 3}
    lines = []
    for d in documents:
        for p in d.pages:
            rows = [r for r in p.text.split("\n") if r.strip()]
            for i, row in enumerate(rows):
                if any(c.isdigit() for c in row) and (values := set().union(*(v for _, v in facts(row)))):
                    passage = "\n".join(rows[max(0, i - 1): i + 1])  # the line above often holds the name of the value
                    lines.append((values, len(words & set(map(_same, TOKEN.findall(passage)))), Source(document=d.name, page=p.number, text=passage)))
    sources: list[Source] = []
    for raw, values in facts(answer):
        fitting = [x for x in lines if _weighty(raw) and values & x[0]]
        if fitting and (best := max(fitting, key=lambda x: x[1])[2]) not in sources:
            sources.append(best)
    return sources[:most]
