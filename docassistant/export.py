"""Write the results to Excel, CSV and JSON. Existing files are never overwritten."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import MONEY_TYPES, Record
from .reading import Document

COLUMNS = {
    "file": "File", "status": "Status", "document_type": "Type", "supplier": "Supplier", "invoice_number": "Invoice number",
    "invoice_date": "Invoice date", "currency": "Currency", "net": "Net", "vat": "VAT", "total": "Total",
    "page": "Page of the total", "issues": "To check", "corrected": "Changed by hand",
}
GREEN, ORANGE = PatternFill("solid", fgColor="DDF3E4"), PatternFill("solid", fgColor="FFE8CC")
HEAD = PatternFill("solid", fgColor="1F3A5F")


def value_of(record: Record, column: str):
    if column == "issues":
        return "; ".join(record.issues)
    if column == "corrected":
        return ", ".join(record.corrected + ["confirmed by a person"] * record.confirmed)
    if column == "page":
        return record.source_pages.get("total")
    return getattr(record, column)


def _write(cell, value) -> None:
    if isinstance(value, str):
        value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", value)[:32000]
        cell.value = value
        if value[:1] in "=+-@" and value:
            cell.data_type = "s"  # text from a document must never run as a formula
            cell.quotePrefix = True
    else:
        cell.value = value
        if isinstance(value, Decimal):
            cell.number_format = "#,##0.00"
        elif isinstance(value, date):
            cell.number_format = "yyyy-mm-dd"


def _sheet(book: Workbook, title: str, headings: list[str], rows: list[list], colours: list | None = None) -> None:
    sheet = book.create_sheet(title)
    for c, heading in enumerate(headings, start=1):
        cell = sheet.cell(1, c)
        _write(cell, heading)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), HEAD
    for r, row in enumerate(rows, start=2):
        for c, value in enumerate(row, start=1):
            cell = sheet.cell(r, c)
            _write(cell, value)
            cell.alignment = Alignment(vertical="top", wrap_text=isinstance(value, str) and len(value) > 40)
            if colours:
                cell.fill = colours[r - 2]
    for c in range(1, len(headings) + 1):
        longest = max([len(str(headings[c - 1]))] + [len(str(row[c - 1] or "")) for row in rows[:200] if len(row) >= c])
        sheet.column_dimensions[get_column_letter(c)].width = min(60, max(10, longest + 3))
    sheet.freeze_panes = "A2"
    if rows and headings:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(headings))}{len(rows) + 1}"


def to_excel(records: list[Record], documents: list[Document] = (), columns: list[str] | None = None,
             names: dict[str, str] | None = None, failed: dict[str, str] | None = None) -> bytes:
    columns, names, failed = columns or list(COLUMNS), names or {}, failed or {}
    book = Workbook()
    book.remove(book.active)
    accepted = [r for r in records if r.status == "accepted"]
    review = [r for r in records if r.status == "review"]
    totals: dict[str, Decimal] = {}
    for r in accepted:
        if r.document_type in MONEY_TYPES and r.total is not None and r.currency:
            # A credit note lowers the sum, whether or not its total is printed with a minus
            totals[r.currency] = totals.get(r.currency, Decimal(0)) + (-abs(r.total) if r.document_type == "credit_note" else r.total)
    summary = [["Documents", len(records) + len(failed)], ["Accepted", len(accepted)], ["To review", len(review)], ["Not readable", len(failed)]]
    summary += [[f"Sum of accepted invoices, {code}", value] for code, value in totals.items()]
    summary += [["", ""], ["Accepted means: all automatic checks passed, or a person confirmed the document. It is not a guarantee.", ""]]
    _sheet(book, "Summary", ["Job report", "Value"], summary)
    invoices = [r for r in records if r.document_type in MONEY_TYPES]
    _sheet(book, "Invoices", [names.get(c, COLUMNS[c]) for c in columns], [[value_of(r, c) for c in columns] for r in invoices],
           [GREEN if r.status == "accepted" else ORANGE for r in invoices])
    _sheet(book, "Review", ["File", "What to check"],
           [[r.file, i] for r in review for i in r.issues] + [[n, t] for n, t in failed.items()])
    _sheet(book, "Line items", ["File", "Invoice number", "Description", "Quantity", "Unit price", "Amount"],
           [[r.file, r.invoice_number, i.description, i.quantity, i.unit_price, i.amount] for r in records for i in r.line_items])
    rows = [[r.file, t.date, t.description, t.amount, t.balance] for r in records for t in r.transactions]
    if rows:
        _sheet(book, "Bank transactions", ["File", "Date", "Description", "Amount", "Balance"], rows)
    _sheet(book, "Details", ["File", "Type", "Detail", "Value", "Page"],
           [[r.file, r.document_type, "Summary", r.summary, None] for r in records if r.summary]
           + [[r.file, r.document_type, d.name, d.value, d.page] for r in records for d in r.details])
    points = [[r.file, k.kind, k.text, k.page] for r in records for k in r.key_points]
    points += [[r.file, "contained" if c.quote else "not found", f"{c.item}: {c.quote}" if c.quote else c.item, c.page] for r in records for c in r.checklist]
    if points:
        _sheet(book, "Key points", ["File", "Kind", "Point", "Page"], points)
    tables = [[d.name, p.number, *row] for d in documents for p in d.pages for t in p.tables for row in t]
    if tables:
        width = max(map(len, tables))
        _sheet(book, "Tables", ["File", "Page", *[f"Column {i}" for i in range(1, width - 1)]], [t + [""] * (width - len(t)) for t in tables])
    _sheet(book, "Text", ["File", "Page", "Text", "Read by", "Confidence %"],
           [[d.name, p.number, p.text, {"text": "PDF text", "ocr": "OCR", "none": "no text"}[p.source], round(p.confidence)]
            for d in documents for p in d.pages])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def to_csv(records: list[Record], columns: list[str] | None = None, names: dict[str, str] | None = None) -> bytes:
    columns, names = columns or list(COLUMNS), names or {}
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow([names.get(c, COLUMNS[c]) for c in columns])
    for record in records:
        row = []
        for column in columns:
            value = value_of(record, column)
            if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
                value = "'" + value
            row.append("" if value is None else value)
        writer.writerow(row)
    return out.getvalue().encode("utf-8-sig")


def to_json(records: list[Record]) -> bytes:
    data = [r.model_dump(mode="json", exclude={"fingerprint", "problem_fields", "reading_problems"}) | {"status": r.status} for r in records]
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf8")


def free_name(folder: Path, name: str) -> Path:
    """A file name that is not used yet: result.xlsx, result (2).xlsx, ..."""
    path, number = folder / name, 2
    while path.exists():
        path = folder / f"{Path(name).stem} ({number}){Path(name).suffix}"
        number += 1
    return path
