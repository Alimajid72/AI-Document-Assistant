import io
from types import SimpleNamespace

import pdfplumber
import pytest
from docx import Document as Word

from docassistant import extraction, reading, report
from docassistant.models import AiExtraction

TEXT = "Rental agreement\nThe monthly rent is GBP 1,480.00.\nNotice period: two months\n<b>&amp; \U0001f600"
ANSWER = {
    "document_type": "contract", "summary": "یہ کرایہ نامہ ہے۔\x07", "details": [{"name": "Rent", "value": "GBP 1,480.00", "page": 1}],
    "key_points": [{"kind": "deadline", "text": "Two months notice.", "quote": "Notice period: two months"},
                   {"kind": "risk", "text": "A penalty of 900.", "quote": "a penalty of GBP 900"}],
    "checklist": [{"item": "Rent", "quote": "The monthly rent is GBP 1,480.00"}, {"item": "Deposit"}, {"item": "Pets", "quote": "Pets are allowed"}],
}
TALK = [{"question": "किराया कितना है?", "documents": [], "reply": {"text": "GBP 1,480.00", "sources": [{"document": "a.txt", "page": 1, "text": "rent"}], "warning": "", "web": None, "advice": "Ask for a receipt."}}]


@pytest.fixture
def read(fake_ai):
    document = reading.read("a.txt", TEXT.encode())
    return extraction.extract(document, fake_ai(ANSWER)), document


def test_points_need_proof_and_missing_things_are_shown(read):
    record, _ = read
    assert [(k.kind, k.page) for k in record.key_points] == [("deadline", 1)]
    assert [(c.item, bool(c.quote)) for c in record.checklist] == [("Rent", True), ("Deposit", False)]  # a wrong quote proves neither


def test_unread_parts_are_never_called_missing(fake_ai, monkeypatch):
    monkeypatch.setattr(extraction, "MAX_CHARACTERS", 60)
    monkeypatch.setattr(extraction.prompt_text, "__defaults__", (60,))
    record = extraction.extract(reading.read("a.txt", TEXT.encode()), fake_ai(ANSWER))
    assert [c.item for c in record.checklist] == ["Rent"]


def test_word_report(read):
    record, document = read
    word = Word(io.BytesIO(report.to_word(report.build([record], [document], TALK, text=True))))
    text = "\n".join(p.text for p in word.paragraphs) + "\n".join(c.text for t in word.tables for r in t.rows for c in r.cells)
    for wanted in ("یہ کرایہ نامہ ہے۔", "Deposit", "Not found", "किराया कितना है?", "Ask for a receipt.", "<b>&amp;", "Two months notice."):
        assert wanted in text


def test_pdf_report(read):
    record, document = read
    data = report.to_pdf(report.build([record], [document], TALK, text=True))
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        text = "\n".join(p.extract_text() for p in pdf.pages)
    for wanted in ("Deposit", "Not found", "GBP 1,480.00", "Two months notice.", "Ask for a receipt."):
        assert wanted in text


def test_long_and_wide_tables_fit():
    rows = [["Name", "Note"], *[[f"Person {i}", "word " * 700 if i == 3 else "x"] for i in range(700)]]
    wide = [[f"C{i}" for i in range(20)]] * 2
    record = SimpleNamespace(file="t.csv", document_type="table", pages=1, issues=[], summary="", key_points=[], line_items=[], transactions=[], details=[], checklist=[])
    document = SimpleNamespace(kind="table", pages=[SimpleNamespace(number=1, text="", tables=[rows, wide])])
    parts = report.build([record], [document])
    assert any("first 500 of 700" in str(p[1]) for p in parts) and any("20 columns" in str(p[1]) for p in parts)
    assert report.to_pdf(parts)[:4] == b"%PDF" and report.to_word(parts)[:2] == b"PK"
