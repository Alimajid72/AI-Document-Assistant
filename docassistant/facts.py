"""Collect the plain facts of any document without AI: labelled values, dates, amounts and contacts, each with its page."""
from __future__ import annotations

import re

from .models import MONEY_TYPES, AiDetail, Record
from .numbers import parse_date
from .reading import Document
from .rules import MONEY, NET_LABEL, TOTAL_LABEL, VAT_ID, VAT_LABEL

LIMIT = 80
MONTH = (r"(?:jan(?:uary|uar)?|feb(?:ruary|ruar)?|mar(?:ch)?|mär(?:z)?|apr(?:il)?|may|mai|june?|juni|july?|juli|aug(?:ust)?|sept?(?:ember)?"
         r"|oct(?:ober)?|okt(?:ober)?|nov(?:ember)?|dec(?:ember)?|dez(?:ember)?)")
DATE = re.compile(rf"(?<![\d.,/-])(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}\.\d{{1,2}}\.\d{{4}}|\d{{1,2}}/\d{{1,2}}/\d{{4}}"
                  rf"|\d{{1,2}}(?:st|nd|rd|th)?\.?\s{MONTH}\.?,?\s\d{{4}}|{MONTH}\.?\s\d{{1,2}},?\s\d{{4}})(?![\d/-])", re.I)
AMOUNT = re.compile(rf"(?:\b(?:EUR|USD|GBP|CHF)\s?|[€$£]\s?)?(?:{MONEY.pattern})(?:\s?(?:€|EUR\b|USD\b|GBP\b|CHF\b))?")
CONTACTS = {
    "Email": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    "Website": re.compile(r"(?<![@\w.])(?:https?://|www\.)[\w./?=&%-]*[\w/]", re.I),
    "IBAN": re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,3})?\b"),
    "Phone": re.compile(r"(?:(?<=tel\.)|(?<=tel:)|(?<=phone)|(?<=telefon)|(?<=mobile)|(?<=mobil)|(?=\+\d{2}))\s*:?\s*(\+?\(?\d[\d ()/-]{6,18}\d)", re.I),
}
LABELLED = re.compile(r"^([^\W\d][^:]{1,38}?)\s*:\s+(\S.*)$|^([^\W\d][^:]{1,38}?)\s{3,}(\S.*)$")


def _before(line: str, start: int, fallback: str) -> str:
    """The words before a value name it: 'The monthly rent is GBP 1,480.00' gives 'The monthly rent'."""
    words = re.split(r"(?<=[.;:!?])\s|\s{3,}", line[:start])[-1]
    words = re.sub(r"^\d+[.)]\s*", "", words)
    words = re.sub(r"[\s,:(]*(?:\b(?:is|are|was|up|of|on|at|to|by|from|a|the|and|ist|am|vom|von|zum|bis|und|beträgt)\b[\s,:(]*)*$", "", words, flags=re.I)
    return words[-60:].strip() if len(words) <= 60 else fallback


def collect(document: Document, record: Record) -> list[AiDetail]:
    if document.kind == "table":
        return []  # the table itself is the data
    found: list[AiDetail] = []
    seen: set[str] = set()
    money = record.document_type in MONEY_TYPES
    # What the program shows elsewhere is not repeated here.
    known = {re.sub(r"\W", "", str(v)).lower() for v in (record.supplier, record.invoice_number) if v}

    def add(name: str, value: str, page: int) -> None:
        value, plain = value.strip(" ,;"), re.sub(r"\W", "", value).lower()
        if plain and plain not in seen and plain not in known and len(value) <= 200 and len(found) < LIMIT:
            seen.add(plain)
            found.append(AiDetail(name=name.strip() or "Detail", value=value, page=page))

    for page in document.pages:
        for line in (x.strip() for x in page.text.split("\n")):
            if not line or (money and (NET_LABEL.search(line) or TOTAL_LABEL.search(line) or VAT_LABEL.search(line)) and not VAT_ID.search(line)):
                continue
            for name, pattern in CONTACTS.items():
                for m in pattern.finditer(line):
                    add(name, m.group(m.lastindex or 0), page.number)
            pair = LABELLED.match(line)
            if pair:
                name, value = (pair[1], pair[2]) if pair[1] else (pair[3], pair[4])
                day = parse_date(value)[0] if DATE.fullmatch(value.strip()) else None
                if not re.search(r"\s{3,}", value) and (pair[1] or re.search(r"\d", value)) and not (day and day == record.invoice_date):
                    add(name, value, page.number)
                continue
            if record.document_type == "bank_statement" or money:
                continue  # their dates and amounts are in the tables
            for m in DATE.finditer(line):
                add(_before(line, m.start(), "Date") or "Date", m.group(), page.number)
            for m in AMOUNT.finditer(line):
                add(_before(line, m.start(), "Amount") or "Amount", m.group(), page.number)
    return found
