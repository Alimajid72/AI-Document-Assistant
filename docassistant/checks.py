"""Decide whether the data can be accepted or whether a person must look at it."""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal

from .models import MONEY_TYPES, Record
from .reading import Document

TOLERANCE = Decimal("0.02")
MIN_CONFIDENCE = 70

NAMES = {"supplier": "Supplier", "invoice_number": "Invoice number", "invoice_date": "Invoice date", "currency": "Currency",
         "net": "Net amount", "vat": "VAT", "total": "Total"}


def _squeeze(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).lower()


def _different(a: Decimal, b: Decimal, tolerance: Decimal = TOLERANCE) -> bool:
    return abs(a - b) > tolerance


def unread_pages(document: Document) -> list[str]:
    """A page that is not clearly read must never pass unnoticed."""
    problems = []
    for page in document.pages:
        if page.source == "none":
            problems.append(f"Page {page.number}: no readable text. If text should be there, use a sharper scan or photo")
        elif page.source == "ocr" and page.confidence < MIN_CONFIDENCE:
            problems.append(f"Page {page.number} is hard to read")
    written = [str(p.number) for p in document.pages if p.source == "ai"]
    if written:
        problems.append(f"The AI wrote down page {', '.join(written)} from the picture. Compare important names, dates and amounts")
    return problems


def low_confidence(record: Record, document: Document) -> list[tuple[str, str]]:
    """Important values that the OCR was not sure about."""
    problems = []
    words = [w for p in document.pages if p.source == "ocr" for w in p.words]
    if not words:
        return problems

    def weak(value: str) -> bool:
        wanted = _squeeze(value)
        found = [w.confidence for w in words if _squeeze(w.text) and _squeeze(w.text) == wanted]
        return bool(found) and max(found) < MIN_CONFIDENCE

    for name in ("invoice_number", "supplier"):
        value = getattr(record, name)
        if value and any(weak(part) for part in [value, *value.split()] if len(part) > 2):
            problems.append((name, "The scan is hard to read here"))
    for name in ("net", "vat", "total"):
        value = getattr(record, name)
        if value is not None and weak(f"{abs(value):.2f}"):
            problems.append((name, "The scan is hard to read here"))
    return problems


def check(record: Record, today: date | None = None) -> list[str]:
    """Fill record.issues. An empty list means accepted."""
    today = today or date.today()
    issues = list(record.reading_problems)
    issues += [f"{NAMES.get(name, name)}: {text}" for name, text in record.problem_fields.items() if name not in record.corrected]

    if record.document_type in MONEY_TYPES:
        needed = ["supplier", "invoice_date", "currency", "total"]
        if record.document_type != "receipt":
            needed.append("invoice_number")
        issues += [f"{NAMES[name]} is missing" for name in needed if getattr(record, name) in (None, "")]
        if record.invoice_date:
            if record.invoice_date > today + timedelta(days=1):
                issues.append("The invoice date is in the future")
            elif record.invoice_date.year < 2000:
                issues.append("The invoice date is very old")
        net, vat, total = record.net, record.vat, record.total
        if net is not None and total is not None:
            if _different(net + (vat or Decimal(0)), total):
                issues.append("Net amount plus VAT does not equal the total" if vat is not None
                              else "Net amount and total differ, but no VAT was found")
        elif total is not None and record.document_type != "receipt":
            issues.append("Net amount is missing, so the total could not be checked")
        amounts = [i.amount for i in record.line_items]
        if amounts and None not in amounts:
            items = sum(amounts, Decimal(0))
            targets = [t for t in (net, total) if t is not None]
            if targets and all(_different(items, t) for t in targets):
                issues.append("The line items do not add up to the net amount")
        elif amounts:
            issues.append("A line item has no amount")
        for item in record.line_items:
            if None not in (item.quantity, item.unit_price, item.amount) and _different(item.quantity * item.unit_price, item.amount):
                issues.append(f"Quantity times price does not fit: {item.description[:40]}")
        rates = record.vat_lines
        if len(rates) == 1 and net is not None and vat is not None and _different(net * rates[0].rate / 100, vat):
            issues.append(f"The VAT amount does not fit {rates[0].rate} %")
        elif len(rates) > 1 and net is not None and all(r.rate > 0 for r in rates):
            base = sum((r.amount * 100 / r.rate for r in rates), Decimal(0))
            if _different(base, net, Decimal("0.02") + sum((Decimal("0.6") / r.rate for r in rates), Decimal(0))):
                issues.append("The VAT amounts do not fit their rates")
        if record.document_type != "credit_note" and total is not None and total < 0:
            issues.append("The total is negative, but this is not marked as a credit note")

    elif record.document_type == "bank_statement":
        rows = record.transactions
        if record.opening_balance is None or record.closing_balance is None:
            issues.append("Opening or closing balance is missing")
        if not rows:
            issues.append("No transactions were found")
        if any(r.amount is None or r.date is None for r in rows):
            issues.append("A transaction has no readable date or amount")
        elif rows and record.opening_balance is not None:
            balance = record.opening_balance
            for number, row in enumerate(rows, start=1):
                balance += row.amount
                if row.balance is not None and _different(balance, row.balance):
                    issues.append(f"The running balance does not fit in row {number}")
                    break
            else:
                if record.closing_balance is not None and _different(balance, record.closing_balance):
                    issues.append("The transactions do not lead to the closing balance")
    record.issues = list(dict.fromkeys(issues))
    return record.issues


def check_all(records: list[Record], today: date | None = None) -> None:
    """Check every record, then look for duplicates between them."""
    seen: dict[tuple, str] = {}
    for record in records:
        check(record, today)
        if record.confirmed:
            record.issues = []
        keys = [("file", record.fingerprint)] if record.fingerprint else []
        if record.document_type in MONEY_TYPES and record.supplier and record.invoice_number:
            keys.append(("invoice", _squeeze(record.supplier), _squeeze(record.invoice_number)))
        for key in keys:
            if key in seen and not record.confirmed:
                record.issues.append(f"Possible duplicate of {seen[key]}")
                break
        for key in keys:
            seen.setdefault(key, record.file)
