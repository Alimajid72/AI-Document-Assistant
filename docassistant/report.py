"""One report about the documents and the conversation, written as Word or PDF."""
from __future__ import annotations

import io
import re
from datetime import date
from pathlib import Path

from .models import MONEY_TYPES, Record
from .reading import Document

TYPES = {"invoice": "Invoice", "receipt": "Receipt", "credit_note": "Credit note", "bank_statement": "Bank statement", "contract": "Contract",
         "letter": "Letter", "form": "Form", "table": "Table", "picture": "Picture", "other": "Document"}
KINDS = {"important": "Important", "deadline": "Date", "duty": "Duty", "risk": "Take care"}
MOST_ROWS, MOST_COLUMNS = 500, 8
WINDOWS, LINUX = Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype")
FONTS = [  # regular and bold. The first ones that exist are used, for Latin, Arabic and Urdu, and Hindi
    [(WINDOWS / "segoeui.ttf", WINDOWS / "segoeuib.ttf"), (LINUX / "noto/NotoSans-Regular.ttf", LINUX / "noto/NotoSans-Bold.ttf"),
     (LINUX / "dejavu/DejaVuSans.ttf", LINUX / "dejavu/DejaVuSans-Bold.ttf")],
    [(LINUX / "noto/NotoNaskhArabic-Regular.ttf", LINUX / "noto/NotoNaskhArabic-Bold.ttf"), (LINUX / "dejavu/DejaVuSans.ttf", LINUX / "dejavu/DejaVuSans-Bold.ttf")],
    [(WINDOWS / "Nirmala.ttc", WINDOWS / "Nirmala.ttc"), (WINDOWS / "Nirmala.ttf", WINDOWS / "NirmalaB.ttf"),
     (LINUX / "noto/NotoSansDevanagari-Regular.ttf", LINUX / "noto/NotoSansDevanagari-Bold.ttf")],
]


def clean(value) -> str:
    text = "" if value is None else f"{value:,.2f}" if hasattr(value, "as_tuple") else str(value)
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text).replace("\t", "    ")


def right_to_left(text: str) -> bool:
    letter = next((c for c in text if c.isalpha()), "")
    return "\u0590" <= letter <= "\u08ff" or "\ufb1d" <= letter <= "\ufefc"


def build(records: list[Record], documents: list[Document], talk: list[dict] = (), text: bool = False, results: bool = True) -> list[tuple]:
    """The report as simple parts, the same for Word and PDF."""
    one = records[0].file if len(records) == 1 else ""
    out: list[tuple] = [("title", one or (f"{len(records)} documents" if results else "Questions and answers")),
                        ("small", f"{'Report' if results else 'Questions and answers'} from {date.today():%d %B %Y}, made with AI Document Assistant")]
    for record, document in zip(records, documents) if results else ():
        if not one:
            out.append(("title", record.file))
        out.append(("small", f"{TYPES[record.document_type]}, {record.pages} {'page' if record.pages == 1 else 'pages'}"))
        if record.issues:
            out += [("heading", "Please check"), ("list", record.issues)]
        if record.summary:
            out += [("heading", "Summary"), ("text", record.summary)]
        if record.key_points:
            out += [("heading", "Key points"), ("table", ["", "Point", "Page"], [[KINDS[k.kind], k.text, k.page] for k in record.key_points])]
        if record.checklist:
            out += [("heading", "What is there and what is missing"),
                    ("table", ["Usual content", "In this document", "Page"], [[c.item, c.quote or "Not found", c.page or ""] for c in sorted(record.checklist, key=lambda c: bool(c.quote))]),
                    ("small", "The AI chose what is usual for this kind of document. Look yourself before you rely on “Not found”.")]
        if record.document_type in MONEY_TYPES:
            names = {"supplier": "Supplier", "invoice_number": "Invoice number", "invoice_date": "Date", "currency": "Currency", "net": "Net amount", "vat": "VAT", "total": "Total"}
            out += [("heading", "Main data"), ("table", ["Detail", "Value", "Page"], [[label, clean(getattr(record, n)) or "Not found", record.source_pages.get(n)] for n, label in names.items()])]
        if record.line_items:
            out += [("heading", "Items"), ("table", ["Description", "Quantity", "Price", "Amount"], [[i.description, i.quantity and f"{i.quantity:f}", i.unit_price, i.amount] for i in record.line_items])]
        if record.transactions:
            out += [("heading", "Bank transactions"), ("table", ["Date", "Description", "Amount", "Balance"], [[t.date, t.description, t.amount, t.balance] for t in record.transactions])]
        if record.details:
            out += [("heading", "Details"), ("table", ["Detail", "Value", "Page"], [[d.name, d.value, d.page] for d in record.details])]
        if document.kind == "table":
            overview = [line.split(": ", 1) for p in document.pages if not p.tables for line in p.text.split("\n") if ": " in line and ": overview," not in line]
            if overview:
                out += [("heading", "Overview, calculated by the program"), ("table", ["Column", "Values"], overview)]
        for page in document.pages if document.kind == "table" or text else ():
            for table in page.tables if document.kind == "table" else ():
                out.append(("heading", "Table"))
                if max(map(len, table)) > MOST_COLUMNS:
                    out.append(("small", f"This table has {max(map(len, table))} columns and does not fit on a page. Save it as Excel."))
                    continue
                out.append(("table", table[0], table[1:MOST_ROWS + 1]))
                if len(table) > MOST_ROWS + 1:
                    out.append(("small", f"The first {MOST_ROWS} of {len(table) - 1} rows. Excel holds all of them."))
        if text and document.kind != "table":
            out.append(("heading", "Complete text"))
            for page in document.pages:
                out += [("small", f"Page {page.number}"), ("text", page.text or "No text found")]
    if talk:
        if results:
            out.append(("title", "Questions and answers"))
        for turn in talk:
            reply = turn["reply"]
            out += [("heading", turn["question"]), ("text", reply["text"])]
            out += [("small", f"{s['document']}, page {s['page']}: “{s['text']}”") for s in reply["sources"]]
            if reply["warning"]:
                out.append(("small", f"Note: {reply['warning']}"))
            if reply.get("web"):
                out += [("bold", "References from Wikipedia, not from your documents"), ("text", reply["web"]["text"])]
                out += [("small", f"{s['title']}: {s['url']} (CC BY-SA 4.0)") for s in reply["web"]["sources"]]
            if reply["advice"]:
                out += [("bold", "Explained by the AI, not from your documents"), ("text", reply["advice"])]
    return out


def to_word(parts: list[tuple]) -> bytes:
    from docx import Document as Word
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    word = Word()
    word.styles["Normal"].font.name, word.styles["Normal"].font.size = "Segoe UI", Pt(10.5)

    def write(paragraph, value, small: bool = False, bold: bool = False) -> None:
        value = clean(value)
        run = paragraph.add_run(value)
        run.bold = bold or None
        if small:
            run.font.size, run.font.color.rgb = Pt(9), RGBColor(0x56, 0x67, 0x66)
        if right_to_left(value):
            paragraph._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
            run._r.get_or_add_rPr().append(OxmlElement("w:rtl"))
            paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT  # in a right-to-left paragraph this is the right side

    for kind, *content in parts:
        if kind in ("title", "heading"):
            write(word.add_heading(level=1 if kind == "title" else 2), content[0])
        elif kind == "list":
            for item in content[0]:
                write(word.add_paragraph(style="List Bullet"), item)
        elif kind == "table":
            head, rows = content
            table = word.add_table(rows=1, cols=len(head), style="Light Grid Accent 1")
            repeat = OxmlElement("w:tblHeader")
            repeat.set(qn("w:val"), "true")
            table.rows[0]._tr.get_or_add_trPr().append(repeat)
            for r, row in enumerate([head, *rows]):
                cells = table.rows[0].cells if r == 0 else table.add_row().cells
                for c in range(len(head)):
                    write(cells[c].paragraphs[0], row[c] if c < len(row) else "", bold=r == 0)
            word.add_paragraph()
        else:
            for line in clean(content[0]).split("\n"):
                write(word.add_paragraph(), line, small=kind == "small", bold=kind == "bold")
    out = io.BytesIO()
    word.save(out)
    return out.getvalue()


def to_pdf(parts: list[tuple]) -> bytes:
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos
    from fpdf.fonts import FontFace

    class Paper(FPDF):
        def footer(self):
            self.set_y(-13)
            self.set_font("F0", size=8)
            self.set_text_color(86, 103, 102)
            self.cell(0, 6, f"{self.page_no()}", align="C")

    pdf = Paper()
    pdf.set_margins(18, 16)
    pdf.set_auto_page_break(True, 18)
    known: set[int] = set()
    names = []
    for i, choices in enumerate(FONTS):
        pair = next((p for p in choices if p[0].exists() and p[1].exists()), None)
        if pair:
            name = f"F{len(names)}"
            for style, file in zip(("", "B"), pair):
                number = 1 if style and file.suffix == ".ttc" else 0
                pdf.add_font(name, style, file, collection_font_number=number)
            known |= set(pdf.fonts[name.lower()].cmap)
            names.append(name)
    if not names:
        raise RuntimeError("No font was found on this computer. Save it as Word.")
    pdf.set_fallback_fonts(names[1:], exact_match=False)
    pdf.set_text_shaping(True)
    lost = False

    def fit(value) -> str:
        nonlocal lost
        text = clean(value).replace("\r", "")
        shown = "".join(c if c == "\n" or ord(c) in known else "" if ord(c) >= 0x1F000 or c in "\u200b\u200c\u200d\u200e\u200f\ufe0f\ufeff" else "□" for c in text)
        lost = lost or "□" in shown and "□" not in text
        return shown

    def write(text: str, size: float, bold: bool = False, colour: tuple = (16, 32, 31), after: float = 2) -> None:
        pdf.set_font(names[0], "B" if bold else "", size)
        pdf.set_text_color(*colour)
        for line in fit(text).split("\n"):
            pdf.multi_cell(0, size * 0.52, line or " ", align="R" if right_to_left(line) else "L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(after)

    pdf.add_page()
    for kind, *content in parts:
        if kind == "title":
            write(content[0], 18, True, (11, 107, 93))
        elif kind == "heading":
            if pdf.will_page_break(24):
                pdf.add_page()
            pdf.ln(2)
            write(content[0], 12.5, True)
        elif kind == "list":
            for item in content[0]:
                write(f"• {item}", 10, after=0.5)
        elif kind == "table":
            head, rows = content
            pdf.set_font(names[0], "", 9)
            pdf.set_text_color(16, 32, 31)
            pdf.set_draw_color(221, 229, 230)
            cells = [[fit(row[c] if c < len(row) else "") for c in range(len(head))] for row in [head, *rows]]
            cells = [[c if len(c) <= 1500 else c[:1500] + " … (complete in Word)" for c in row] for row in cells]
            longest = [min(60, max(8, *(len(row[c]) for row in cells[:200]))) for c in range(len(head))]
            with pdf.table(borders_layout="HORIZONTAL_LINES", col_widths=longest, line_height=4.8, padding=(1.2, 1.5),
                           headings_style=FontFace(emphasis="BOLD", fill_color=(223, 243, 238)), text_align="LEFT") as table:
                for row in cells:
                    line = table.row()
                    for cell in row:
                        line.cell(cell, align="RIGHT" if right_to_left(cell) else "LEFT")
            pdf.ln(3)
        else:
            write(content[0], 8.5 if kind == "small" else 10, kind == "bold", (86, 103, 102) if kind == "small" else (16, 32, 31), after=1 if kind == "small" else 2)
    if lost:
        write("Some characters cannot be shown in this PDF and stand here as □. The Word file holds them.", 8.5)
    return bytes(pdf.output())
