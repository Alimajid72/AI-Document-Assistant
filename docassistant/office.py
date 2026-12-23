"""Read Word, PowerPoint, Excel, CSV and text files. Nothing in them is ever run: no macros, formulas or scripts."""
from __future__ import annotations

import csv
import email
import email.policy
import io
import re
import zipfile
from datetime import datetime
from decimal import Decimal
from html.parser import HTMLParser
from xml.etree import ElementTree

from openpyxl import load_workbook

from .numbers import find_date_order, find_decimal_mark, parse_amount, parse_date

MAX_UNPACKED = 500 * 1024 * 1024
ROWS_PER_PAGE, LINES_PER_PAGE = 100, 60
GAP = "   "  # the same gap that separates columns in a PDF
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
OLD_OFFICE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
NOT_A_QUANTITY = re.compile(r"\b(?:id|no|nr|number|nummer|code|year|jahr|zip|plz|postcode|phone|telefon|tel|mobile|iban)\b", re.I)

Table = list[list[str]]
Part = tuple[str, list[Table]]  # text and tables of one page


class Problem(ValueError):
    """A message for the user."""


def read(name: str, data: bytes) -> tuple[str, list[Part]] | None:
    """Return the kind of file ("text" or "table") and its pages, or None if it is something else."""
    if data.startswith(OLD_OFFICE):
        raise Problem(f"{name} is an old Office file or protected with a password. Save it as .docx, .xlsx or .pptx without a password.")
    if data.startswith(b"PK\x03\x04"):
        return _package(name, data)
    return _plain(name, data)


def _package(name: str, data: bytes) -> tuple[str, list[Part]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            files = set(package.namelist())
            if sum(i.file_size for i in package.infolist()) > MAX_UNPACKED:
                raise Problem(f"{name} is too large when unpacked.")
            if "word/document.xml" in files:
                return "text", _word(package, files)
            if "ppt/presentation.xml" in files:
                return "text", _slides(package, files)
            if "content.xml" in files:
                return _open_document(ElementTree.fromstring(package.read("content.xml")))
        if "xl/workbook.xml" in files:
            return "table", _excel(data)
    except Problem:
        raise
    except Exception:
        raise Problem(f"{name} is damaged and cannot be opened.") from None
    raise Problem(f"{name} is a packed file. Unpack it and upload the documents inside.")


# --- Word and PowerPoint

def _run_text(node) -> str:
    out = []
    for child in node:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "t":
            out.append(child.text or "")
        elif tag == "tab":
            out.append(GAP)
        elif tag in ("br", "cr"):
            out.append("\f" if child.get(f"{W}type") == "page" else "\n")
        elif tag == "lastRenderedPageBreak":
            out.append("\f")
        elif tag not in ("Fallback", "delText", "instrText", "pPr", "rPr"):  # Fallback repeats the same text for old programs
            out.append(_run_text(child))
            if tag == "p":  # a text box inside a paragraph
                out.append("\n")
    return "".join(out)


def _word_blocks(body) -> list[str | Table]:
    blocks: list[str | Table] = []
    for node in body:
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "p":
            blocks.append(_run_text(node))
        elif tag == "tbl":
            blocks.append([[re.sub(r"\s+", " ", " ".join(_run_text(p) for p in cell.iter(f"{W}p"))).strip() for cell in row.findall(f"{W}tc")]
                           for row in node.iter(f"{W}tr")])
        elif tag in ("sdt", "sdtContent"):
            blocks += _word_blocks(node)
    return blocks


def _word(package: zipfile.ZipFile, files: set[str]) -> list[Part]:
    def root(path):
        return ElementTree.fromstring(package.read(path))

    pages: list[tuple[list[str], list[Table]]] = [([], [])]
    around = {kind: [t for p in sorted(files) if re.fullmatch(rf"word/{kind}\d*\.xml", p)
                     for b in _word_blocks(root(p)) for t in ([b] if isinstance(b, str) else [GAP.join(r) for r in b]) if t.strip()]
              for kind in ("header", "footer", "footnotes")}
    pages[0][0].extend(dict.fromkeys(around["header"]))
    for block in _word_blocks(root("word/document.xml").find(f"{W}body")):
        if isinstance(block, str):
            first, *rest = block.split("\f")
            pages[-1][0].append(first)
            for text in rest:
                if any(t.strip() for t in pages[-1][0]):
                    pages.append(([], []))
                pages[-1][0].append(text)
        elif block:
            pages[-1][1].append(block)
            pages[-1][0].extend(GAP.join(r) for r in block)
    pages[-1][0].extend(dict.fromkeys(around["footnotes"] + around["footer"]))
    return [(_tidy("\n".join(lines)), tables) for lines, tables in pages]


def _slides(package: zipfile.ZipFile, files: set[str]) -> list[Part]:
    numbers = sorted(int(m[1]) for f in files if (m := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", f)))
    pages = []
    for number in numbers:
        root = ElementTree.fromstring(package.read(f"ppt/slides/slide{number}.xml"))
        tables = [[[" ".join(_run_text(p) for p in c.iter(f"{A}p")).strip() for c in row.findall(f"{A}tc")] for row in t.iter(f"{A}tr")]
                  for t in root.iter(f"{A}tbl")]
        in_tables = {id(p) for t in root.iter(f"{A}tbl") for p in t.iter(f"{A}p")}
        lines = [_run_text(p) for p in root.iter(f"{A}p") if id(p) not in in_tables] + [GAP.join(r) for t in tables for r in t]
        pages.append((_tidy("\n".join(lines)), tables))
    return pages


# --- OpenOffice and LibreOffice

def _open_text(node) -> str:
    out = [node.text or ""]
    for child in node:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "s":
            out.append(" " * min(50, int(next((v for k, v in child.attrib.items() if k.endswith("}c")), "1"))))
        elif tag == "tab":
            out.append(GAP)
        elif tag == "line-break":
            out.append("\n")
        elif tag != "annotation":
            out.append(_open_text(child))
        out.append(child.tail or "")
    return "".join(out)


def _open_rows(table) -> Table:
    rows: Table = []

    def times(node, kind: str) -> int:
        return int(next((v for k, v in node.attrib.items() if k.endswith(f"}}number-{kind}-repeated")), "1"))

    for row in (n for n in table.iter() if n.tag.endswith("}table-row")):
        cells: list[str] = []
        for cell in row:
            if cell.tag.endswith(("}table-cell", "}covered-table-cell")):
                text = _cell(" ".join(_open_text(p) for p in cell if p.tag.endswith("}p")))
                cells += [text] * (min(times(cell, "columns"), 200) if text else min(times(cell, "columns"), 50))
        rows += [cells] * (min(times(row, "rows"), 1000) if any(cells) else 1)
    return rows


def _open_document(root) -> tuple[str, list[Part]]:
    body = next(n for n in root if n.tag.endswith("}body"))[0]
    kind = body.tag.rsplit("}", 1)[-1]
    if kind == "spreadsheet":
        name = lambda t: next((v for k, v in t.attrib.items() if k.endswith("}name")), "")  # noqa: E731
        return "table", [p for t in body if t.tag.endswith("}table") for p in _table_pages(_open_rows(t), f"Sheet {name(t)}", None)]

    def blocks(node) -> tuple[list[str], list[Table]]:
        lines, tables = [], []
        for child in node:
            tag = child.tag.rsplit("}", 1)[-1]
            if tag in ("p", "h"):
                lines.append(_open_text(child))
            elif tag == "table":
                rows = _open_rows(child)
                tables.append(rows)
                lines += [GAP.join(r) for r in rows]
            elif tag not in ("tracked-changes", "notes"):
                more = blocks(child)
                lines += more[0]
                tables += more[1]
        return lines, tables

    if kind == "presentation":
        parts = [blocks(page) for page in body if page.tag.endswith("}page")]
        return "text", [(_tidy("\n".join(lines)), tables) for lines, tables in parts]
    lines, tables = blocks(body)
    text = _tidy("\n".join(lines)).split("\n")
    return "text", [("\n".join(text[i:i + LINES_PER_PAGE]), tables if i == 0 else []) for i in range(0, len(text), LINES_PER_PAGE)]


def _tidy(text: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", "\n".join(x.rstrip() for x in text.replace("\u00a0", " ").split("\n"))).strip()


# --- Excel, CSV

def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() else value.isoformat(" ", "minutes")
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        value = round(value, 10)
        return str(int(value)) if value.is_integer() and abs(value) < 1e15 else str(value)
    return re.sub(r"\s+", " ", str(value)).strip()


def _excel(data: bytes) -> list[Part]:
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    pages: list[Part] = []
    try:
        for sheet in book.worksheets:
            pages += _table_pages([[_cell(v) for v in row] for row in sheet.iter_rows(values_only=True)], f"Sheet {sheet.title}", ".")
    finally:
        book.close()
    return pages


def _table_pages(rows: Table, title: str, mark: str | None) -> list[Part]:
    rows = [r for r in rows if any(r)]
    if not rows:
        return []
    width = max(max(i for i, c in enumerate(r) if c) + 1 for r in rows)
    rows = [(r + [""] * width)[:width] for r in rows]
    # The heading is the first row in which most cells are filled.
    start = next((i for i, r in enumerate(rows[:15]) if sum(map(bool, r)) >= max(2, 0.6 * width)), 0)
    heading, body = rows[start], rows[start + 1:]
    pages = [(f"{title}: overview, calculated by the program\n" + "\n".join(_overview(heading, body, mark)), [])] if width > 1 and len(body) > 1 else []
    above = [GAP.join(filter(None, r)) for r in rows[:start]]
    for i in range(0, max(len(body), 1), ROWS_PER_PAGE):
        table = [heading, *body[i:i + ROWS_PER_PAGE]]
        pages.append(("\n".join([title, *(above if i == 0 else []), *(GAP.join(r) for r in table)]), [table]))
    return pages


def _overview(heading: list[str], body: Table, mark: str | None) -> list[str]:
    """Totals that the program calculates itself, so that nobody has to trust an AI with arithmetic."""
    lines = [f"Rows: {len(body)}", f"Columns: {', '.join(h or f'Column {i}' for i, h in enumerate(heading, 1))}"]
    for column, name in enumerate(heading):
        cells = [r[column] for r in body if r[column]]
        if not name or len(cells) < 2:
            continue
        order = find_date_order(" ".join(cells))
        days = [parse_date(c, order) for c in cells]
        if all(d and not unclear for d, unclear in days):
            lines.append(f"{name}: from {min(d for d, _ in days)} to {max(d for d, _ in days)}")
            continue
        number = r"[-+(]?\s*(?:[€$£]|EUR|USD|GBP|CHF)?\s*-?\d[\d.,']*\s*(?:€|\$|£|EUR|USD|GBP|CHF)?\)?"
        if NOT_A_QUANTITY.search(name) or not all(re.fullmatch(number, c) for c in cells) or any(re.match(r"0\d", c) for c in cells):
            continue
        values = [parse_amount(c, mark or find_decimal_mark(" ".join(cells))) for c in cells]
        if any(v is None or unclear for v, unclear in values):
            continue
        amounts = [v for v, _ in values]
        total = sum(amounts, Decimal(0))
        lines.append(f"{name}: sum {total:,f}, average {total / len(amounts):,.2f}, lowest {min(amounts):,f}, highest {max(amounts):,f}, {len(amounts)} values")
    return lines


# --- text files

class _Html(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in ("script", "style", "template")
        self.parts.append(GAP if tag in ("td", "th") else "\n" if tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "table", "section") else "")

    def handle_endtag(self, tag):
        self.hidden = max(0, self.hidden - (tag in ("script", "style", "template")))

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def _rich_text(text: str) -> str:
    """The words of an RTF file, without its commands."""
    out, stack, skip, after = [], [], False, 0
    for m in re.finditer(r"\\([a-z]{1,32})(-?\d{1,10})? ?|\\'([0-9a-f]{2})|\\([^a-z])|([{}])|[\r\n]+|(.)", text, re.I | re.S):
        word, number, code, sign, brace, letter = m.groups()
        if brace == "{":
            stack.append(skip)
        elif brace == "}":
            skip = stack.pop() if stack else False
        elif sign == "*" or word in ("fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer", "fldinst", "themedata"):
            skip = True
        elif skip:
            continue
        elif word in ("par", "line", "row", "sect", "page"):
            out.append("\n")
        elif word in ("tab", "cell"):
            out.append(GAP)
        elif word == "u":
            out.append(chr(int(number) % 65536))
            after = 1  # the next sign is only for old programs
        elif code or letter or sign in ("\\", "{", "}", "~"):
            if after:
                after = 0
            else:
                out.append(bytes([int(code, 16)]).decode("cp1252", "replace") if code else letter or (" " if sign == "~" else sign))
    return "".join(out).encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _mail(data: bytes) -> str:
    message = email.message_from_bytes(data, policy=email.policy.default)
    body = message.get_body(("plain", "html"))
    text = body.get_content() if body else ""
    if body and body.get_content_type() == "text/html":
        reader = _Html()
        reader.feed(text)
        text = "".join(reader.parts)
    added = [a.get_filename() for a in message.iter_attachments() if a.get_filename()]
    head = [f"{n}: {message[n]}" for n in ("From", "To", "Cc", "Date", "Subject") if message[n]]
    return "\n".join([*head, *([f"Attached files, not read here: {', '.join(added)}"] if added else []), "", text])


def _decode(data: bytes) -> str | None:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            return None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    strange = len(re.findall(r"[\x00-\x08\x0e-\x1f\x7f\ufffd]", text))
    return None if "\x00" in text or strange > len(text) * 0.01 else text


def _plain(name: str, data: bytes) -> tuple[str, list[Part]] | None:
    text = _decode(data)
    if text is None or not text.strip():
        return None
    ending = name.lower().rsplit(".", 1)[-1]
    if text.startswith("{\\rtf"):
        text = _rich_text(text)
    elif ending == "eml":
        text = _mail(data)
    if ending in ("csv", "tsv"):
        try:
            split = csv.Sniffer().sniff("\n".join(text.splitlines()[:30]), ",;\t|").delimiter
        except csv.Error:
            split = "\t" if ending == "tsv" else ";" if text.count(";") > text.count(",") else ","
        csv.field_size_limit(10_000_000)
        rows = [[_cell(c) for c in row] for row in csv.reader(io.StringIO(text), delimiter=split)]
        return "table", _table_pages(rows, "Table", None)
    if ending in ("html", "htm") or re.match(r"\s*(?:<!doctype html|<html)", text, re.I):
        reader = _Html()
        reader.feed(text)
        text = "\n".join(x.strip() if GAP not in x else x.strip(" ") for x in "".join(reader.parts).split("\n"))
    lines = _tidy(text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", GAP)).split("\n")
    return "text", [("\n".join(lines[i:i + LINES_PER_PAGE]), []) for i in range(0, len(lines), LINES_PER_PAGE)]
