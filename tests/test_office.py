"""Word, PowerPoint, Excel, CSV, web pages and text."""
import io
import random
import zipfile

import pytest
from make_samples import SERVICE, make_table, make_word
from openpyxl import Workbook

from docassistant import chat, extraction, office, reading


def test_word_with_table_header_and_pages():
    d = reading.read("a.docx", make_word(SERVICE, header="Bright Path Services Ltd"))
    assert d.kind == "text" and len(d.pages) == 2
    assert d.pages[0].text.startswith("Bright Path Services Ltd\nService Agreement")
    assert d.pages[0].tables == [[["Service", "Monthly price"], ["Website hosting", "EUR 45.00"], ["Technical support", "EUR 320.00"], ["Monthly report", "EUR 85.00"]]]
    r = extraction.extract(d)
    found = {x.value: (x.name, x.page) for x in r.details}
    assert r.document_type == "contract" and r.status == "accepted"
    assert found["EUR 450.00"] == ("The monthly fee", 1) and found["1 May 2027"] == ("The service starts", 1)
    assert found["support@example.com"][1] == 2 and found["0117 496 0001"][1] == 2


def test_invoice_written_in_word():
    d = reading.read("a.docx", make_word([["Example Print GmbH", "Rechnungsnummer: R-77", "Rechnungsdatum: 05.03.2026",
        [["Beschreibung", "Menge", "Einzelpreis", "Betrag"], ["Flyer", "2", "100,00", "200,00"], ["Poster", "3", "50,00", "150,00"]],
        [["Nettobetrag", "350,00 €"], ["zzgl. 19 % USt.", "66,50 €"], ["Gesamtbetrag", "416,50 €"]]]]))
    r = extraction.extract(d)
    assert (r.supplier, r.invoice_number, str(r.net), str(r.vat), str(r.total)) == ("Example Print GmbH", "R-77", "350.00", "66.50", "416.50")
    assert len(r.line_items) == 2 and r.status == "accepted", r.issues


def test_excel_totals_are_right():
    data, truth = make_table(random.Random(3))
    d = reading.read("a.xlsx", data)
    assert d.kind == "table" and "calculated by the program" in d.pages[0].text
    assert f"Units: sum {truth['units']:,}" in d.pages[0].text
    assert f"Amount EUR: sum {float(truth['amount']):,.2f}".rstrip("0") in d.pages[0].text
    assert "Date: from 2026-01-" in d.pages[0].text and "Sales 2026, invented example" in d.pages[1].text
    assert extraction.extract(d).document_type == "table"
    answer = chat.search("sum amount", [d])
    assert answer.sources[0].page == 1


def test_long_table_keeps_every_row():
    book = Workbook()
    book.active.append(["Name", "Value"])
    for i in range(950):
        book.active.append([f"Row {i}", i])
    out = io.BytesIO()
    book.save(out)
    d = reading.read("a.xlsx", out.getvalue())
    rows = [r for p in d.pages for t in p.tables for r in t[1:]]
    assert len(rows) == 950 and rows[-1] == ["Row 949", "949"]
    assert "Value: sum 450,775" in d.pages[0].text


@pytest.mark.parametrize("text, total", [
    ("Artikel;Betrag\nA;1.199,60\nB;0,40\n", "sum 1,200.00"), ("Item,Amount\nA,\"1,199.60\"\nB,0.40\n", "sum 1,200.00"), ("Item\tAmount\nA\t5\nB\t-2\n", "sum 3,"),
])
def test_csv_in_different_notations(text, total):
    d = reading.read("a.csv", text.encode("cp1252"))
    assert d.kind == "table" and total in d.pages[0].text


def test_numbers_that_are_no_quantities_are_not_added():
    d = reading.read("a.csv", b"Customer no,Phone,Zip,Mixed\n12,0301234,10115,5\n13,0301235,10117,n/a\n")
    assert "sum" not in d.pages[0].text


def test_unclear_numbers_are_not_added():
    assert "sum" not in reading.read("a.csv", b"Item;Amount\nA;1.234\nB;5.678\n").pages[0].text


def test_slides():
    a = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("ppt/presentation.xml", "<p/>")
        for n in (1, 2, 10):
            z.writestr(f"ppt/slides/slide{n}.xml", f"<s {a}><a:p><a:r><a:t>Slide number {n}</a:t></a:r></a:p></s>")
    assert [p.text for p in reading.read("a.pptx", out.getvalue()).pages] == ["Slide number 1", "Slide number 2", "Slide number 10"]


def test_text_and_web_page():
    assert reading.read("a.txt", "Größe: 5 €".encode("cp1252")).text == "Größe: 5 €"
    assert reading.read("a.txt", "سلام دنیا".encode()).text == "سلام دنیا"
    page = reading.read("a.html", b"<html><style>b{}</style><script>alert(1)</script><p>Hello</p><table><tr><td>A</td><td>B</td></tr></table>")
    assert "Hello" in page.text and "A   B" in page.text and "alert" not in page.text


@pytest.mark.parametrize("data, message", [
    (office.OLD_OFFICE + b"x" * 600, "old Office file"), (b"PK\x03\x04broken", "damaged"), (bytes(range(256)) * 4, "cannot be read"),
])
def test_other_files_give_a_clear_message(data, message):
    with pytest.raises(reading.ReadingError, match=message):
        reading.read("a.bin", data)


def test_packed_and_huge_files(monkeypatch):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("a.txt", "x")
    with pytest.raises(reading.ReadingError, match="packed file"):
        reading.read("a.zip", out.getvalue())
    monkeypatch.setattr(office, "MAX_UNPACKED", 10)
    with pytest.raises(reading.ReadingError, match="too large"):
        reading.read("a.docx", make_word(SERVICE))


def test_ai_does_not_copy_table_rows(fake_ai):
    data, _ = make_table(random.Random(3))
    answer = {"document_type": "table", "summary": "Sales", "line_items": [{"description": "Lamp", "amount": "49.80"}], "details": []}
    r = extraction.extract(reading.read("a.xlsx", data), fake_ai(answer))
    assert r.document_type == "table" and not r.line_items and r.status == "accepted"
