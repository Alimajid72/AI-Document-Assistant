"""Pages that only the AI can read, filled in forms, and more kinds of files."""
import io
import zipfile

import pytest
from PIL import Image, ImageDraw

from docassistant import office, transcribe
from docassistant.ai import AiError
from docassistant.ocr import Word
from docassistant.reading import Document, Page, _in_columns


@pytest.fixture
def scan(monkeypatch):
    image = Image.new("RGB", (400, 200), "white")
    ImageDraw.Draw(image).rectangle((50, 50, 300, 90), fill="black")
    monkeypatch.setattr(Document, "picture", lambda self, number, size=0: image)
    return Document("scan.png", b"", "image", [Page(1, "@@ 68 xq", "ocr", 40.0)], "")


def test_the_ai_writes_down_a_page_that_cannot_be_read(scan, fake_ai):
    ai = fake_ai({"pages": [{"page": 1, "text": "ماہانہ فیس 68 یورو"}]})
    assert transcribe.improve(scan, transcribe.weak(scan), ai)
    page = scan.pages[0]
    assert (page.text, page.source) == ("ماہانہ فیس 68 یورو", "ai") and scan.scanned and not transcribe.weak(scan)


def test_nothing_is_lost_if_the_ai_fails(scan, fake_ai):
    with pytest.raises(AiError):
        transcribe.improve(scan, scan.pages, fake_ai(AiError("Busy")))
    assert scan.pages[0].text == "@@ 68 xq"
    assert not transcribe.improve(scan, scan.pages, fake_ai({"pages": [{"page": 7, "text": "another page"}]})) and scan.pages[0].source == "ocr"


def test_open_document_rtf_and_mail():
    box = io.BytesIO()
    with zipfile.ZipFile(box, "w") as z:
        z.writestr("content.xml", '<o:c xmlns:o="o" xmlns:t="t"><o:body><o:text><t:p>The rent<t:s t:c="1"/>is 500</t:p></o:text></o:body></o:c>')
    texts = [office.read(name, data)[1][0][0] for name, data in (
        ("a.odt", box.getvalue()), ("a.rtf", rb"{\rtf1{\fonttbl Arial;}The \b rent\b0  is 500\par M\'fcnchen}"),
        ("a.eml", b"From: a@example.com\nSubject: Offer\nContent-Transfer-Encoding: base64\n\nVGhlIHJlbnQgaXMgNTAw"))]
    assert all("500" in t for t in texts) and "Arial" not in texts[1] and "München" in texts[1] and "Subject: Offer" in texts[2]


def _page(left, right):
    return [Word(w, 100.0, x + i * 45, 100 + n * 14, 40, 10) for n, pair in enumerate(zip(left, right)) for x, side in zip((40, 330), pair) for i, w in enumerate(side.split())]


def test_columns_are_read_one_after_the_other_but_tables_are_not():
    left, right = ["the tenant may keep"] * 7 + ["one small dog"], ["the landlord repairs"] * 7 + ["all the windows"]
    text = _in_columns(_page(left, right), 595)
    assert text.index("one small dog") < text.index("the landlord")
    assert _in_columns(_page(["travel insurance for you"] * 8, ["68,50 EUR monthly"] * 8), 595) is not None  # words on both sides
    assert _in_columns(_page(["travel insurance for you"] * 8, ["68,50 EUR"] * 8), 595) is None
    assert _in_columns([], 595) is None
