"""Amounts and dates in German and English notation. Unclear values are reported, not guessed."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

CURRENCIES = {"€": "EUR", "EUR": "EUR", "$": "USD", "USD": "USD", "£": "GBP", "GBP": "GBP", "CHF": "CHF"}

MONTHS = {
    name: number
    for number, names in enumerate(
        [
            "jan january januar jän jänner",
            "feb february februar",
            "mar march mär märz mrz maerz",
            "apr april",
            "may mai",
            "jun june juni",
            "jul july juli",
            "aug august",
            "sep sept september",
            "oct october okt oktober",
            "nov november",
            "dec december dez dezember",
        ],
        start=1,
    )
    for name in names.split()
}


def parse_amount(text: str | None, decimal_mark: str | None = None) -> tuple[Decimal | None, bool]:
    """Return (value, unclear). `decimal_mark` is "," or "." when the rest of the document shows it."""
    if text is None:
        return None, False
    s = str(text).strip().replace("\u2212", "-").replace("\u2013", "-")
    negative = bool(re.match(r"^\(.*\)$", s)) or bool(re.search(r"-\s*\D*$", s)) or bool(re.match(r"^\D*-", s))
    s = re.sub(r"[^\d.,']", "", s.replace("\u00a0", " "))
    s = s.strip(".,'").replace("'", "")
    if not re.search(r"\d", s):
        return None, False
    unclear = False
    marks = [c for c in s if c in ".,"]
    if len(set(marks)) == 2:
        last = marks[-1]
        if marks.count(last) > 1:
            return None, True
        thousands = "." if last == "," else ","
        whole = s.rsplit(last, 1)[0]
        if not re.fullmatch(r"\d{1,3}(?:%s\d{3})+" % re.escape(thousands), whole):
            unclear = True
        s = s.replace(thousands, "").replace(last, ".")
    elif marks:
        mark = marks[0]
        parts = s.split(mark)
        if len(parts) > 2:
            unclear = any(len(p) != 3 for p in parts[1:])
            s = "".join(parts)
        elif len(parts[1]) == 3 and parts[0] != "0":
            # "1.234" can mean 1234 or 1.234
            if decimal_mark is None:
                unclear = True
                s = "".join(parts)
            else:
                s = ".".join(parts) if decimal_mark == mark else "".join(parts)
        else:
            s = ".".join(parts)
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None, True
    return (-value if negative else value), unclear


def find_decimal_mark(text: str) -> str | None:
    """See which decimal mark a document uses, from amounts with two decimals."""
    comma = len(re.findall(r"\d,\d{2}(?![\d.,])", text))
    point = len(re.findall(r"\d\.\d{2}(?![\d.,])", text))
    if comma > point * 2:
        return ","
    if point > comma * 2:
        return "."
    return None


def _make(y: int, m: int, d: int) -> date | None:
    if y < 100:
        y += 2000
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_date(text: str | None, order: str | None = None) -> tuple[date | None, bool]:
    """Return (date, unclear). `order` is "dmy" or "mdy" when the document shows it."""
    if not text:
        return None, False
    s = str(text).strip().lower()
    m = re.search(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b", s)
    if m:
        return _make(int(m[1]), int(m[2]), int(m[3])), False
    m = re.search(r"\b(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4}|\d{2})\b", s)
    if m:
        return _make(int(m[3]), int(m[2]), int(m[1])), False
    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4}|\d{2})\b", s)
    if m:
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        if a > 12:
            return _make(y, b, a), False
        if b > 12:
            return _make(y, a, b), False
        if a == b:
            return _make(y, a, b), False
        if order == "dmy":
            return _make(y, b, a), False
        if order == "mdy":
            return _make(y, a, b), False
        return _make(y, b, a), True
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\.?[\s-]+([a-zäöü]+)\.?,?[\s-]+(\d{4})\b", s)
    if m and m[2] in MONTHS:
        return _make(int(m[3]), MONTHS[m[2]], int(m[1])), False
    m = re.search(r"\b([a-zäöü]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", s)
    if m and m[1] in MONTHS:
        return _make(int(m[3]), MONTHS[m[1]], int(m[2])), False
    return None, False


def find_date_order(text: str) -> str | None:
    """Clear dates such as 25/12/2026 show how the unclear ones in the same document are meant."""
    dmy = mdy = 0
    for a, b in re.findall(r"\b(\d{1,2})/(\d{1,2})/\d{2,4}\b", text):
        dmy += int(a) > 12 >= int(b)
        mdy += int(b) > 12 >= int(a)
    if dmy and not mdy:
        return "dmy"
    if mdy and not dmy:
        return "mdy"
    return None


# How the currencies are written in words, for documents in other scripts.
CURRENCY_WORDS = {
    "EUR": ("euro", "یورو", "يورو", "यूरो", "евро", "ευρώ"), "USD": ("dollar", "ڈالر", "دولار", "डॉलर", "доллар"), "GBP": ("pound", "پاؤنڈ", "جنيه", "पाउंड", "фунт"),
    "CHF": ("franken", "francs", "франк"), "PKR": ("rs", "rupee", "روپے", "روپیہ"), "INR": ("₹", "rs", "rupee", "रुपये", "रुपए"),
    "AED": ("dirham", "درہم", "درهم"), "SAR": ("riyal", "ریال", "ريال"), "RUB": ("₽", "руб"),
}


def find_currency(text: str) -> str | None:
    counts: dict[str, int] = {}
    for sign, code in CURRENCIES.items():
        n = text.count(sign) if len(sign) == 1 else len(re.findall(rf"\b{sign}\b", text))
        if n:
            counts[code] = counts.get(code, 0) + n
    return max(counts, key=counts.get) if counts else None
