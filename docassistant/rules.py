"""Read the basics of an invoice without AI, from German and English labels."""
from __future__ import annotations

import re
from decimal import Decimal

from .models import LineItem, Record, VatLine
from .numbers import find_currency, find_date_order, find_decimal_mark, parse_amount, parse_date
from .ocr import Word, words_to_lines
from .reading import Document, Page

MONEY = re.compile(r"(?<![\w.,])(?:[-\u2212(]\s?)?(?:[€$£]\s?)?-?(?:\d{1,3}(?:[.,']\d{3})+|\d+)[.,]\d{2}(?![.,]?\d)\)?-?")

NUMBER_LABEL = re.compile(
    r"(?:rechnungs?-?\s?(?:nummer|nr)\.?|beleg-?\s?(?:nummer|nr)\.?|rechnung\s+nr\.?|gutschrift-?s?-?\s?(?:nummer|nr)\.?"
    r"|invoice\s*(?:number|no\.?|num\.?|#)|credit\s+note\s*(?:number|no\.?|#)|receipt\s*(?:number|no\.?|#))\s*[:.]?\s*(\S+)",
    re.I,
)
DATE_LABEL = re.compile(
    r"(?:rechnungsdatum|belegdatum|ausstellungsdatum|invoice\s+date|date\s+of\s+issue|issue\s+date|(?<!\w)datum|(?<!due )(?<!\w)date)"
    r"\s*[:.]?\s*(.+)", re.I,
)
NET_LABEL = re.compile(r"nettobetrag|netto(?:summe)?\b|zwischensumme|summe\s+netto|sub-?\s?total|net\s+(?:amount|total)|total\s+net", re.I)
VAT_LABEL = re.compile(r"\b(?:ust|mwst|umsatzsteuer|mehrwertsteuer|vat|sales\s+tax|tax)\b", re.I)
TOTAL_LABEL = re.compile(
    r"gesamtbetrag|rechnungsbetrag|gesamtsumme|bruttobetrag|endbetrag|zu\s+zahlen|summe\s+brutto|zahlbetrag"
    r"|grand\s+total|amount\s+due|total\s+due|balance\s+due|invoice\s+total|(?<!sub)(?<!sub )(?<!sub-)\btotal\b|\bgesamt\b", re.I,
)
VAT_ID = re.compile(r"(?:ust|vat|tax)[\s.-]*(?:id|reg|no|nr|nummer|number)", re.I)
COMPANY = re.compile(r"\b(?:GmbH|AG|KG|OHG|UG|GbR|e\.\s?K\.|e\.\s?V\.|Ltd\.?|Limited|LLC|Inc\.?|PLC|Corp\.?)(?!\w)")
ADDRESSED_TO = re.compile(r"^(?:rechnung an|rechnungsempfänger|kunde|an:|bill(?:ed)? to|customer|ship to|to:)", re.I)


def guess_type(text: str) -> str:
    low = text.lower()
    if re.search(r"kontoauszug|bank statement|account statement|statement of account", low):
        return "bank_statement"
    if re.search(r"gutschrift\b|stornorechnung|credit note", low):
        return "credit_note"
    label = re.search(r"\brechnung(?:s|\b)|\binvoice\b", low)
    if label and TOTAL_LABEL.search(text) and MONEY.search(text):
        return "invoice"
    if re.search(r"kassenbon|quittung|\breceipt\b", low) and MONEY.search(text):
        return "receipt"
    if re.search(r"\bvertrag\b|\bagreement\b|\bcontract\b", low):
        return "contract"
    return "other"


def _segments(line: str) -> list[str]:
    return [s.strip() for s in re.split(r"\s{3,}", line) if s.strip()]


def _supplier(page: Page) -> str | None:
    skip = 0
    for line in page.text.split("\n")[:25]:
        parts = _segments(line)
        if any(ADDRESSED_TO.search(p) for p in parts):
            skip = 2  # the next lines are the customer
            continue
        for part in parts:
            if COMPANY.search(part) and not skip:
                # A heading such as "Rechnung" can stand on the same line
                return re.sub(r"^(?:rechnung|invoice|gutschrift|credit note)\s+", "", part, flags=re.I).strip(" ,;|")
        skip = max(0, skip - 1)
    return None


def _money_in(line: str) -> list[str]:
    return [m.group().strip() for m in MONEY.finditer(line)]


def _line_items(page: Page, mark: str | None) -> tuple[list[LineItem], bool]:
    """Rows below the table heading: description, quantity, unit price and amount."""
    heading = re.compile(r"\b(menge|anzahl|qty|quantity)\b", re.I)
    items: list[LineItem] = []
    inside = unclear = False
    for words in words_to_lines(page.words):
        line = " ".join(w.text for w in words)
        if not inside:
            inside = bool(heading.search(line)) and bool(re.search(r"betrag|preis|gesamt|amount|price|total", line, re.I))
            continue
        if NET_LABEL.search(line) or TOTAL_LABEL.search(line) or VAT_LABEL.search(line):
            break
        money = [i for i, w in enumerate(words) if MONEY.fullmatch(w.text.strip("€$£|"))]
        if len(money) < 2:
            if money:
                unclear = True
            continue
        price, amount = money[-2], money[-1]
        before = words[:price]
        quantity = next((i for i in range(len(before) - 1, 0, -1) if re.fullmatch(r"\d+(?:[.,]\d+)?", before[i].text)), None)
        name: list[Word] = before[:quantity] if quantity is not None else before
        q = parse_amount(words[quantity].text, mark)[0] if quantity is not None else None
        items.append(LineItem(description=" ".join(w.text for w in name).strip("| "), quantity=q,
                              unit_price=parse_amount(words[price].text, mark)[0], amount=parse_amount(words[amount].text, mark)[0]))
    return items, unclear


def extract(document: Document) -> Record:
    text = document.text
    record = Record(file=document.name, document_type=guess_type(text), pages=len(document.pages),
                    scanned=document.scanned, fingerprint=document.fingerprint)
    if not text.strip():
        record.document_type = "picture"
        record.summary = "No text found."
        return record
    if document.kind == "table":  # a data table can have a column "Invoice" without being one
        record.document_type = "table"
        return record
    if record.document_type == "other" and re.search(r"\brechnung|\binvoice\b|gutschrift", text, re.I) and MONEY.search(text):
        record.reading_problems.append("This may be an invoice, but it could not be read completely")
    if record.document_type == "bank_statement":
        _bank_statement(document, record)
        return record
    if record.document_type not in {"invoice", "receipt", "credit_note"}:
        return record

    mark, order = find_decimal_mark(text), find_date_order(text)
    record.currency = find_currency(text)
    pages = record.source_pages
    vat_lines: list[VatLine] = []
    for page in document.pages:
        if not record.supplier and (name := _supplier(page)):
            record.supplier, pages["supplier"] = name, page.number
        for line in page.text.split("\n"):
            if not record.invoice_number and (m := NUMBER_LABEL.search(line)):
                value = m[1].strip(".,;:|")
                if re.search(r"\d", value):
                    record.invoice_number, pages["invoice_number"] = value, page.number
            if not record.invoice_date and (m := DATE_LABEL.search(line)):
                value, unclear = parse_date(m[1], order)
                if value:
                    record.invoice_date, pages["invoice_date"] = value, page.number
                    if unclear:
                        record.problem_fields["invoice_date"] = "The date can be read in two ways (day or month first)"
            money = _money_in(line)
            if not money:
                continue
            value, unclear = parse_amount(money[-1], mark)
            if NET_LABEL.search(line):
                field = "net"
            elif VAT_LABEL.search(line) and not VAT_ID.search(line) and not TOTAL_LABEL.search(line):
                rate = re.search(r"(\d{1,2}(?:[.,]\d{1,2})?)\s?%", line)
                if value is not None:
                    vat_lines.append(VatLine(rate=Decimal(rate[1].replace(",", ".")) if rate else Decimal(-1), amount=value))
                    pages.setdefault("vat", page.number)
                continue
            elif TOTAL_LABEL.search(line):
                field = "total"
            else:
                continue
            if value is not None and (field == "total" or getattr(record, field) is None):
                old = getattr(record, field)
                if field == "total" and old is not None and old != value:
                    record.problem_fields["total"] = "Two different totals were found"
                setattr(record, field, value)
                pages[field] = page.number
                if unclear:
                    record.problem_fields[field] = "The amount can be read in two ways"
        items, unclear = _line_items(page, mark)
        record.line_items += items
        if unclear:
            record.reading_problems.append(f"A line item on page {page.number} could not be read completely")
    if vat_lines:
        record.vat = sum((v.amount for v in vat_lines), Decimal(0))
        record.vat_lines = [v for v in vat_lines if v.rate >= 0]
    return record


def _bank_statement(document: Document, record: Record) -> None:
    from .models import Transaction

    text = document.text
    mark, order = find_decimal_mark(text), find_date_order(text)
    record.currency = find_currency(text)
    for page in document.pages:
        for line in page.text.split("\n"):
            money = _money_in(line)
            if not money:
                continue
            low = line.lower()
            if re.search(r"anfangssaldo|alter (?:konto)?(?:saldo|stand)|opening balance|previous balance|balance brought forward", low):
                record.opening_balance = parse_amount(money[-1], mark)[0]
                record.source_pages["opening_balance"] = page.number
            elif re.search(r"endsaldo|neuer (?:konto)?(?:saldo|stand)|closing balance|new balance|balance carried forward", low):
                record.closing_balance = parse_amount(money[-1], mark)[0]
                record.source_pages["closing_balance"] = page.number
            else:
                m = re.match(r"\s*(\d{1,4}[./-]\d{1,2}[./-]\d{0,4}|\d{1,2} \w+ \d{4})\s+(.*)", line)
                if not m:
                    continue
                first = MONEY.search(m[2])
                if not first:
                    continue
                money = _money_in(m[2])
                record.transactions.append(Transaction(
                    date=parse_date(m[1], order)[0], description=re.sub(r"\s+", " ", m[2][: first.start()]).strip(),
                    amount=parse_amount(money[0], mark)[0],
                    balance=parse_amount(money[1], mark)[0] if len(money) > 1 else None))
