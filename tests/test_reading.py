import io
from decimal import Decimal

import numpy as np
import pypdfium2 as pdfium
import pytest
from make_samples import CONTRACT, picture_to_pdf, text_pdf
from PIL import Image, ImageDraw, ImageFilter

from docassistant import extraction, reading


def saved(image, format_, **options):
    out = io.BytesIO()
    image.save(out, format_, **options)
    return out.getvalue()


def total_is_right(data, truth, name="x"):
    record = extraction.extract(reading.read(name, data))
    assert record.total == Decimal(truth["total"]), record
    return record


@pytest.mark.parametrize("format_", ["JPEG", "PNG", "WEBP", "HEIF", "AVIF", "TIFF", "BMP", "GIF", "JPEG2000", "TGA", "PPM"])
def test_every_picture_format(format_, picture, invoice):
    total_is_right(saved(picture, format_), invoice[1], "no_extension")


def test_icon_opens():
    assert reading.read("a.ico", saved(Image.new("RGB", (64, 64), "red"), "ICO")).pages[0].source == "none"


@pytest.mark.parametrize("angle", [90, 180, 270])
def test_turned_scan(angle, picture, invoice):
    total_is_right(saved(picture.rotate(angle, expand=True), "PNG"), invoice[1])


def test_phone_rotation_tag(picture, invoice):
    exif = Image.Exif()
    exif[274] = 6
    total_is_right(saved(picture.rotate(90, expand=True), "JPEG", exif=exif), invoice[1])


def test_photo_at_an_angle(picture, invoice):
    import cv2

    h, w = picture.height, picture.width
    target = np.array([[260, 200], [w + 180, 260], [w + 260, h + 160], [170, h + 210]], "float32")
    matrix = cv2.getPerspectiveTransform(np.array([[0, 0], [w, 0], [w, h], [0, h]], "float32"), target)
    photo = cv2.warpPerspective(np.array(picture), matrix, (w + 420, h + 400), borderValue=(70, 50, 40))
    total_is_right(saved(Image.fromarray(photo), "JPEG", quality=88), invoice[1])


def test_tiff_with_several_pages(picture):
    data = saved(picture, "TIFF", save_all=True, append_images=[picture.rotate(180)])
    document = reading.read("fax.tif", data)
    assert len(document.pages) == 2 and all("Rechnung" in p.text for p in document.pages)
    assert document.picture(2).width > 100


def test_mixed_pdf_reads_each_page_the_right_way(invoice, picture):
    book = pdfium.PdfDocument.new()
    for part in (invoice[0], picture_to_pdf([picture])):
        book.import_pages(pdfium.PdfDocument(part))
    out = io.BytesIO()
    book.save(out)
    assert [p.source for p in reading.read("mixed.pdf", out.getvalue()).pages] == ["text", "ocr"]


def test_text_pdf_has_all_pages():
    document = reading.read("contract.pdf", text_pdf(CONTRACT))
    assert len(document.pages) == 3 and "caretaker" in document.pages[2].text


def test_picture_without_text_is_not_given_invented_text():
    y, x = np.mgrid[0:900, 0:1400]
    sky = np.dstack([90 + y / 9, 140 + y / 12, 230 - y / 9]).astype("uint8")
    image = Image.fromarray(sky)
    draw = ImageDraw.Draw(image)
    draw.polygon([(0, 900), (400, 350), (800, 900)], fill=(70, 90, 60))
    draw.ellipse((1050, 90, 1200, 240), fill=(255, 230, 120))
    document = reading.read("landscape.jpg", saved(image, "JPEG"))
    assert document.text == ""
    record = extraction.extract(document)
    assert record.summary == "No text found." and record.status == "review"


def test_blurred_scan_is_never_accepted_with_a_wrong_total(picture, invoice):
    record = extraction.extract(reading.read("blur.jpg", saved(picture.filter(ImageFilter.GaussianBlur(5)), "JPEG")))
    assert record.total == Decimal(invoice[1]["total"]) or record.status == "review"


def test_blank_pdf_page_goes_to_review():
    book = pdfium.PdfDocument.new()
    book.new_page(595, 842)
    out = io.BytesIO()
    book.save(out)
    assert extraction.extract(reading.read("blank.pdf", out.getvalue())).status == "review"


def locked_pdf():
    from reportlab.lib.pdfencrypt import StandardEncryption
    from reportlab.pdfgen import canvas

    out = io.BytesIO()
    c = canvas.Canvas(out, encrypt=StandardEncryption("secret", canPrint=0))
    c.drawString(50, 700, "private")
    c.save()
    return out.getvalue()


@pytest.mark.parametrize("data, message", [
    (b"", "empty"), (b"%PDF-1.7 broken", "damaged"), (b"hello, I am a text", "not a PDF or picture"), (b"\x89PNG\r\n\x1a\nbroken", "damaged"),
    (locked_pdf(), "password"),
])
def test_bad_files_give_a_clear_message(data, message):
    with pytest.raises(reading.ReadingError, match=message):
        reading.read("bad.pdf", data)


def test_too_large(monkeypatch):
    monkeypatch.setattr(reading.settings, "MAX_FILE_MB", 0)
    with pytest.raises(reading.ReadingError, match="larger"):
        reading.read("big.pdf", b"x")
