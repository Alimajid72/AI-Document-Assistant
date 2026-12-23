"""Create invented documents together with the correct answers. No real company or person is used.

    python samples/make_samples.py
"""
from __future__ import annotations

import io
import json
import random
import zipfile
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import A4, letter
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
CENT = Decimal("0.01")

SUPPLIERS_DE = ["Nordlicht Bürobedarf GmbH", "Müller & Söhne Elektro KG", "Havelblick Druckerei GmbH",
                "Grünwald Gartenbau e.K.", "Spreetal IT-Service GmbH", "Bäckerei Sonnenkorn OHG"]
SUPPLIERS_EN = ["Bluebird Office Supplies Ltd", "Harbour Light Printing Ltd", "Oakfield Tools Inc.",
                "Silverline Web Services LLC", "Maple Street Catering Ltd", "Granite Peak Hardware Inc."]
ITEMS_DE = ["Kopierpapier A4", "Schreibtischlampe", "Wartung Drucker", "Kabelkanal 2 m", "Ordner breit",
            "Beratung vor Ort", "Druck Flyer DIN lang", "Tonerkartusche schwarz", "Montage Regal"]
ITEMS_EN = ["Copy paper A4", "Desk lamp", "Printer maintenance", "Cable duct 2 m", "Lever arch file",
            "On-site consulting", "Flyer printing", "Black toner cartridge", "Shelf assembly"]


def money(value: Decimal, german: bool) -> str:
    s = f"{value:,.2f}"
    return s.translate(str.maketrans(",.", ".,")) if german else s


def rounded(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def make_invoice(rng: random.Random, number: int, layout: int, german: bool) -> tuple[bytes, dict]:
    supplier = rng.choice(SUPPLIERS_DE if german else SUPPLIERS_EN)
    day = date(2026, 1, 5) + timedelta(days=rng.randrange(330))
    prefix = rng.choice(["RE-2026-", "R2026/", "2026-"]) if german else rng.choice(["INV-", "INV-2026-", "A"])
    invoice_number = f"{prefix}{number:04d}"
    currency = "EUR" if german else rng.choice(["EUR", "GBP", "USD"])
    sign = {"EUR": "€", "GBP": "£", "USD": "$"}[currency]
    rates = [Decimal(19), Decimal(7)] if german else [Decimal(20)]
    two_rates = german and rng.random() < 0.25
    items = []
    for name in rng.sample(ITEMS_DE if german else ITEMS_EN, rng.randint(1, 6)):
        quantity = Decimal(rng.choice([1, 2, 3, 5, 10, 12, 25]))
        price = Decimal(rng.randrange(150, 42000)) / 100
        rate = rng.choice(rates) if two_rates else rates[0]
        items.append((name, quantity, price, rounded(quantity * price), rate))
    net_by_rate: dict[Decimal, Decimal] = {}
    for item in items:
        net_by_rate[item[4]] = net_by_rate.get(item[4], Decimal(0)) + item[3]
    vat_by_rate = {rate: rounded(net * rate / 100) for rate, net in net_by_rate.items()}
    net, vat = sum(net_by_rate.values()), sum(vat_by_rate.values())
    total = net + vat

    if german:
        shown_date = day.strftime("%d.%m.%Y")
    elif currency == "USD":
        shown_date = day.strftime(rng.choice(["%B %d, %Y", "%Y-%m-%d"]))
    else:
        shown_date = day.strftime("%d %B %Y")
    due = day + timedelta(days=14)
    shown_due = due.strftime("%d.%m.%Y") if german else due.strftime("%d %B %Y")
    t = (
        dict(invoice="Rechnung", number="Rechnungsnummer", date="Rechnungsdatum", due="Zahlbar bis", to="Rechnung an",
             item="Beschreibung", qty="Menge", price="Einzelpreis", amount="Betrag", net="Nettobetrag",
             vat="zzgl. {r} % USt.", total="Gesamtbetrag", thanks="Vielen Dank für Ihren Auftrag.",
             customer=["Beispiel Handel GmbH", "Lindenweg 4", "10115 Berlin"])
        if german else
        dict(invoice="Invoice", number="Invoice number", date="Invoice date", due="Payment due", to="Bill to",
             item="Description", qty="Qty", price="Unit price", amount="Amount", net="Subtotal",
             vat="VAT {r}%", total="Total", thanks="Thank you for your business.",
             customer=["Example Trading Ltd", "4 Linden Road", "London E1 1AA"])
    )
    if layout == 3:  # other wording on purpose
        t |= dict(number="Beleg-Nr.", date="Datum", total="Rechnungsbetrag") if german else dict(
            number="Invoice No.", date="Date", total="Amount due")

    size = letter if currency == "USD" else A4
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=size, invariant=1)
    w, h = size
    body, bold = [("Helvetica", "Helvetica-Bold"), ("Times-Roman", "Times-Bold"), ("Helvetica", "Helvetica-Bold"),
                  ("Courier", "Courier-Bold")][layout]
    right = w - 50

    def put(x, y, text, font=body, points=10, align="left"):
        c.setFont(font, points)
        (c.drawRightString if align == "right" else c.drawString)(x, y, text)

    def pair(y, label, value):
        if layout == 1:
            put(right, y, f"{label}: {value}", align="right")
        elif layout == 3:
            put(50, y, f"{label}: {value}")
        else:
            put(330, y, label, bold)
            put(right, y, value, align="right")

    if layout == 2:
        c.setFillGray(0.92)
        c.rect(0, h - 90, w, 90, stroke=0, fill=1)
        c.setFillGray(0)
    if layout == 1:
        put(right, h - 55, supplier, bold, 15, "right")
        put(50, h - 55, t["invoice"], bold, 20)
    else:
        put(50, h - 55, supplier, bold, 15)
        put(50, h - 72, "Musterstraße 12, 14467 Potsdam" if german else "12 Sample Street, Bristol BS1 4XX", body, 9)
        put(50, h - 215, t["invoice"], bold, 18)
    top = h - (92 if layout == 3 else 110)
    pair(top, t["number"], invoice_number)
    pair(top - 16, t["date"], shown_date)
    pair(top - 32, t["due"], shown_due)
    for i, line in enumerate([t["to"], *t["customer"]]):
        put(50, h - (118 if layout == 1 else 150) - 13 * i, line, bold if i == 0 else body)

    y = h - 250
    columns = (50, 330, 430, right)
    for x, label, align in zip(columns, (t["item"], t["qty"], t["price"], t["amount"]), ("left", "right", "right", "right")):
        put(x, y, label, bold, 10, align)
    c.line(50, y - 5, right, y - 5)
    for name, quantity, price, amount, rate in items:
        y -= 20
        put(50, y, name)
        put(330, y, f"{quantity}", align="right")
        put(430, y, money(price, german), align="right")
        put(right, y, money(amount, german), align="right")
        if layout in (0, 2):
            c.setLineWidth(0.3)
            c.line(50, y - 6, right, y - 6)
    y -= 34

    def amount(value):
        return f"{money(value, german)} {sign}" if german else f"{sign}{money(value, german)}"

    put(430, y, t["net"], align="right")
    put(right, y, amount(net), align="right")
    for rate, value in vat_by_rate.items():
        y -= 16
        put(430, y, t["vat"].format(r=rate), align="right")
        put(right, y, amount(value), align="right")
    y -= 20
    put(430, y, t["total"], bold, 11, "right")
    put(right, y, amount(total), bold, 11, "right")
    put(50, 70, t["thanks"], body, 9)
    put(50, 56, "IBAN DE00 0000 0000 0000 0000 00" if german else "Company number 00000000", body, 8)
    c.save()
    truth = {
        "type": "invoice", "supplier": supplier, "invoice_number": invoice_number, "date": day.isoformat(),
        "currency": currency, "net": str(net), "vat": str(vat), "total": str(total),
        "items": [[n, str(q), str(p), str(a)] for n, q, p, a, _ in items], "layout": layout,
        "language": "de" if german else "en",
    }
    return buffer.getvalue(), truth


def as_picture(pdf: bytes, dpi: int = 200, page: int = 0) -> Image.Image:
    document = pdfium.PdfDocument(pdf)
    image = document[page].render(scale=dpi / 72).to_pil().convert("RGB")
    document.close()
    return image


def as_scan(pdf: bytes, rng: random.Random, dpi: int = 200) -> Image.Image:
    """Make a page look scanned: slightly turned, a little soft, with noise and a shadow."""
    image = as_picture(pdf, dpi).rotate(rng.uniform(-2, 2), Image.BICUBIC, fillcolor="white")
    image = image.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 0.8)))
    pixels = np.asarray(image).astype("float32")
    noise = np.random.default_rng(rng.randrange(10**6)).normal(0, rng.uniform(4, 10), pixels.shape[:2])
    shade = np.linspace(1, rng.uniform(0.82, 0.97), pixels.shape[1])[None, :]
    pixels = (pixels + noise[..., None]) * shade[..., None]
    return Image.fromarray(pixels.clip(0, 255).astype("uint8"))


def picture_to_pdf(images: list[Image.Image]) -> bytes:
    out = io.BytesIO()
    images[0].save(out, "PDF", save_all=True, append_images=images[1:], resolution=200, quality=80)
    return out.getvalue()


def text_pdf(pages: list[list[str]], title: str = "") -> bytes:
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4, invariant=1)
    for lines in pages:
        y = A4[1] - 60
        for i, line in enumerate(lines):
            c.setFont("Helvetica-Bold" if i == 0 else "Helvetica", 15 if i == 0 else 10.5)
            c.drawString(55, y, line)
            y -= 26 if i == 0 else 17
        c.showPage()
    c.save()
    return out.getvalue()


def make_statement() -> tuple[bytes, dict]:
    rows = [("02.11.2026", "Miete November", Decimal("-850.00")), ("05.11.2026", "Gehalt", Decimal("2450.00")),
            ("09.11.2026", "Supermarkt", Decimal("-63.47")), ("16.11.2026", "Stromabschlag", Decimal("-74.00")),
            ("23.11.2026", "Erstattung", Decimal("19.99"))]
    opening = balance = Decimal("1204.55")
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4, invariant=1)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(50, 780, "Musterbank Potsdam")
    c.setFont("Helvetica", 11)
    c.drawString(50, 760, "Kontoauszug November 2026")
    c.drawString(50, 730, "Anfangssaldo")
    c.drawRightString(540, 730, money(opening, True) + " €")
    y = 700
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Datum"); c.drawString(130, y, "Verwendungszweck")
    c.drawRightString(430, y, "Betrag"); c.drawRightString(540, y, "Saldo")
    c.setFont("Helvetica", 10)
    listed = []
    for day, text, amount in rows:
        y -= 20
        balance += amount
        c.drawString(50, y, day); c.drawString(130, y, text)
        c.drawRightString(430, y, money(amount, True)); c.drawRightString(540, y, money(balance, True))
        listed.append([day, text, str(amount), str(balance)])
    c.setFont("Helvetica", 11)
    c.drawString(50, y - 30, "Endsaldo")
    c.drawRightString(540, y - 30, money(balance, True) + " €")
    c.save()
    return out.getvalue(), {"type": "bank_statement", "opening": str(opening), "closing": str(balance), "rows": listed}


CONTRACT = [
    ["Rental Agreement for Office Space", "Between Example Trading Ltd (tenant) and Hillside Property Ltd (landlord).",
     "1. The landlord rents out office unit 7B, 84 square metres, at 20 River Walk, Bristol.",
     "2. The rental period starts on 1 March 2027 and runs for three years.",
     "3. The monthly rent is GBP 1,480.00, payable by the third working day of each month.",
     "4. The tenant pays a deposit of GBP 4,440.00 before moving in."],
    ["Further terms", "5. Either party may end this agreement with six months' written notice.",
     "6. Pets are not allowed in the building, with the exception of assistance dogs.",
     "7. The tenant may use two parking spaces, numbers 14 and 15.",
     "8. Repairs up to GBP 150.00 per case are paid by the tenant."],
    ["House rules and contacts", "The building is open from 06:30 to 22:00 on working days.",
     "The caretaker is Tom Example, telephone 0117 496 0000.",
     "Waste is collected every Tuesday. Paper is collected every second Friday.",
     "The fire assembly point is the car park behind the building."],
]


def make_table(rng: random.Random) -> tuple[bytes, dict]:
    """A sales list in Excel, with its correct totals."""
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Sales"
    sheet.append(["Sales 2026, invented example"])
    sheet.append(["Date", "Product", "City", "Units", "Amount EUR"])
    prices = {"Desk lamp": Decimal("24.90"), "Office chair": Decimal("189.00"), "Bookshelf": Decimal("74.50"), "Notebook set": Decimal("12.40")}
    units, amount = 0, Decimal(0)
    for i in range(24):
        product, n = rng.choice(list(prices)), rng.randint(1, 12)
        sheet.append([datetime(2026, i // 2 + 1, rng.randint(1, 28)), product, rng.choice(["Berlin", "Bristol", "Hamburg"]), n, prices[product] * n])
        units, amount = units + n, amount + prices[product] * n
    for row in sheet.iter_rows(min_row=3):
        row[0].number_format, row[4].number_format = "yyyy-mm-dd", "#,##0.00"
    sheet.column_dimensions["A"].width = sheet.column_dimensions["B"].width = 16
    out = io.BytesIO()
    book.save(out)
    return out.getvalue(), {"units": units, "amount": str(amount)}


def make_word(pages: list[list[str | list[list[str]]]], header: str = "") -> bytes:
    """A small Word file. A list of rows becomes a table."""
    space = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    kind = "application/vnd.openxmlformats-officedocument.wordprocessingml"

    def paragraph(text):
        return f"<w:p><w:r><w:t xml:space=\"preserve\">{escape(text)}</w:t></w:r></w:p>"

    body = []
    for number, blocks in enumerate(pages):
        if number:
            body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        for block in blocks:
            body.append(paragraph(block) if isinstance(block, str) else "<w:tbl><w:tblPr/>" + "".join(
                "<w:tr>" + "".join(f"<w:tc>{paragraph(c)}</w:tc>" for c in row) + "</w:tr>" for row in block) + "</w:tbl>")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   f'<Override PartName="/word/document.xml" ContentType="{kind}.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document {space}><w:body>{"".join(body)}</w:body></w:document>')
        if header:
            z.writestr("word/header1.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:hdr {space}>{paragraph(header)}</w:hdr>')
    return out.getvalue()


SERVICE = [
    ["Service Agreement", "Between Example Trading Ltd (client) and Bright Path Services Ltd (provider).", "The service starts on 1 May 2027 and can be ended with three months' notice.",
     [["Service", "Monthly price"], ["Website hosting", "EUR 45.00"], ["Technical support", "EUR 320.00"], ["Monthly report", "EUR 85.00"]],
     "The monthly fee is EUR 450.00."],
    ["Contact", "Support is open on working days from 09:00 to 17:00.", "Email: support@example.com", "Telephone: 0117 496 0001"],
]


def build(folder: Path = HERE / "documents", count: int = 60, seed: int = 2026) -> dict:
    """Two of three invoices are digital, one of three is a scan. The last 20 are the held-back set."""
    folder.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    answers: dict[str, dict] = {}
    for i in range(1, count + 1):
        german = i % 2 == 0
        data, truth = make_invoice(rng, 1000 + i * 7, rng.randrange(4), german)
        truth["scanned"] = i % 3 == 0
        truth["held_back"] = i > count - 20
        if not truth["scanned"]:
            name = f"invoice_{i:02d}.pdf"
            (folder / name).write_bytes(data)
        elif i % 6 == 3:
            name = f"invoice_{i:02d}.jpg"
            as_scan(data, rng).save(folder / name, quality=80)
        else:
            name = f"invoice_{i:02d}_scan.pdf"
            (folder / name).write_bytes(picture_to_pdf([as_scan(data, rng)]))
        answers[name] = truth
    data, truth = make_statement()
    (folder / "bank_statement.pdf").write_bytes(data)
    answers["bank_statement.pdf"] = truth
    (folder / "office_rental_agreement.pdf").write_bytes(text_pdf(CONTRACT))
    answers["office_rental_agreement.pdf"] = {"type": "contract"}
    (folder / "service_agreement.docx").write_bytes(make_word(SERVICE))
    (folder / "sales_2026.xlsx").write_bytes(make_table(random.Random(7))[0])
    (HERE / "answers.json").write_text(json.dumps(answers, indent=1, ensure_ascii=False), encoding="utf8")
    return answers


if __name__ == "__main__":
    made = build()
    print(f"{len(made)} documents created in {HERE / 'documents'}")
