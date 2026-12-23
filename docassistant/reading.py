"""Open a PDF, a picture, or an Office or text file and return its pages with text. The original file is never changed."""
from __future__ import annotations

import hashlib
import io
import re
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw
from PIL import Image, ImageOps, ImageSequence
from pillow_heif import register_heif_opener

from . import ocr, office, settings

register_heif_opener()
Image.MAX_IMAGE_PIXELS = 200_000_000

PDFIUM = threading.RLock()  # PDFium must not be used by two threads at once

PICTURE_FORMATS = {"JPEG", "PNG", "WEBP", "HEIF", "AVIF", "TIFF", "BMP", "GIF", "JPEG2000", "ICO", "TGA", "PPM", "MPO"}


class ReadingError(ValueError):
    """The file cannot be read. The message is written for the user."""


@dataclass
class Page:
    number: int
    text: str
    source: str  # "text" (from the PDF), "ocr", "ai" (a scan that the AI wrote down) or "none"
    confidence: float = 100.0
    words: list[ocr.Word] = field(default_factory=list)
    tables: list[list[list[str]]] = field(default_factory=list)


@dataclass
class Document:
    name: str
    data: bytes
    kind: str  # "pdf", "picture", "text" (Word, slides, text) or "table" (Excel, CSV)
    pages: list[Page]
    fingerprint: str

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages)

    @property
    def scanned(self) -> bool:
        return any(p.source in ("ocr", "ai") for p in self.pages)

    def picture(self, number: int, longest: int = 1600) -> Image.Image:
        """The page as a picture, for the screen and for the AI."""
        if self.kind == "pdf":
            with PDFIUM:
                pdf = pdfium.PdfDocument(self.data)
                try:
                    if pdf.get_formtype():
                        pdf.init_forms()  # otherwise a filled in form looks empty
                    page = pdf[number - 1]
                    return page.render(scale=longest / max(page.get_size())).to_pil().convert("RGB")
                finally:
                    pdf.close()
        image = list(_frames(self.data))[number - 1]
        image.thumbnail((longest, longest))
        return image


def _frames(data: bytes) -> Iterator[Image.Image]:
    with Image.open(io.BytesIO(data)) as image:
        several = image.format == "TIFF"
        for frame in ImageSequence.Iterator(image) if several else [image]:
            frame = ImageOps.exif_transpose(frame)
            if frame.mode in ("RGBA", "LA", "P", "PA"):
                frame = frame.convert("RGBA")
                paper = Image.new("RGBA", frame.size, "white")
                frame = Image.alpha_composite(paper, frame)
            yield frame.convert("RGB")


def _usable(text: str) -> bool:
    """Some PDFs carry no text, or only broken characters. Those pages go through OCR."""
    letters = re.sub(r"\s", "", text)
    if len(letters) < 25:
        return False
    broken = len(re.findall(r"[\ufffd\ue000-\uf8ff\x00-\x08]|\(cid:\d+\)", text))
    return broken / len(letters) < 0.02 and len(re.findall(r"\w", letters)) / len(letters) > 0.5


def _pdf_words(page) -> list[ocr.Word]:
    return [
        ocr.Word(w["text"], 100.0, w["x0"], w["top"], w["x1"] - w["x0"], w["bottom"] - w["top"])
        for w in page.extract_words(keep_blank_chars=False, use_text_flow=False)
    ]


RIGHT_TO_LEFT = re.compile(r"[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")
PICTURE_NOTE = "[Text in a picture on this page]"
MOST_PICTURES = 40


def _fill_in(data: bytes) -> bytes:
    """Make the entries of a form a part of the page, so that they are read like all other text."""
    with PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            if not pdf.get_formtype():
                return data
            pdf.init_forms()
            for number in range(len(pdf)):
                page = pdf[number]
                pdfium_raw.FPDFPage_Flatten(page, pdfium_raw.FLAT_NORMALDISPLAY)
                page.close()
            out = io.BytesIO()
            pdf.save(out)
            return out.getvalue()
        except Exception:
            return data
        finally:
            pdf.close()


def _logical_text(sheet) -> str:
    """Urdu, Arabic and Hebrew in the order in which they are read. The positions on the page would give them backwards."""
    layer = sheet.get_textpage()
    try:
        return "\n".join(x.strip() for x in layer.get_text_range().replace("\r\n", "\n").split("\n") if x.strip())
    finally:
        layer.close()


def _text_in_pictures(source, words: list[ocr.Word], sheet, known: dict[str, str]) -> list[str]:
    """A table or a stamp can be a picture inside a page of text."""
    found = []
    for box in source.images:
        x0, x1, top, bottom = max(0, box["x0"]), min(source.width, box["x1"]), max(0, box["top"]), min(source.height, box["bottom"])
        if x1 - x0 < 70 or bottom - top < 25 or (x1 - x0) * (bottom - top) < 0.015 * source.width * source.height:
            continue  # a logo or a line
        if sum(x0 <= w.x + w.w / 2 <= x1 and top <= w.y + w.h / 2 <= bottom for w in words) > 2:
            continue  # a background behind the text
        with PDFIUM:
            image = sheet.render(scale=300 / 72, crop=(x0, source.height - bottom, source.width - x1, top)).to_pil()
        key = hashlib.sha256(image.tobytes()).hexdigest()
        if key not in known:
            if len(known) >= MOST_PICTURES:
                continue
            read = ocr.read_picture(image)
            known[key] = ocr.lines_to_text(ocr.words_to_lines(read)) if ocr.quality(read) > 60 else ""
        if known[key]:
            found.append(known[key])
    return found


def _in_columns(words: list[ocr.Word], width: float) -> str | None:
    """Two columns of running text, one after the other. None for every other page, such as one with a table."""
    lines = ocr.words_to_lines(words)

    def block(x: float) -> list[int]:  # the longest run of lines in which no word crosses this place
        best, run = [], []
        for i, line in enumerate(lines):
            run = [*run, i] if not any(w.x - 4 < x < w.x + w.w + 4 for w in line) else []
            best = run if len(run) > len(best) else best
        return best

    middle = max((width * p / 100 for p in range(40, 61, 2)), key=lambda x: len(block(x)))
    run = block(middle)
    inside = [w for i in run for w in lines[i]]
    sides = [ocr.words_to_lines([w for w in inside if (w.x < middle) == left]) for left in (True, False)]
    for side in sides:
        full = [line for line in side if len(line) >= 3 and sum(any(c.isdigit() for c in w.text) for w in line) <= len(line) / 3]
        if len(side) < 6 or len(full) < 0.7 * len(side):
            return None
    parts = [lines[:run[0]], *sides, lines[run[-1] + 1:]]
    return "\n".join(ocr.lines_to_text(p) for p in parts if p)


def _ocr_page(number: int, image: Image.Image) -> Page:
    words = ocr.read_picture(image)
    text = ocr.lines_to_text(ocr.words_to_lines(words)) if words else ""
    return Page(number, text, "ocr" if words else "none", ocr.quality(words), words)


def _read_pdf(name: str, data: bytes, progress: Callable[[int, int], None] | None) -> list[Page]:
    try:
        data = _fill_in(data)
        with PDFIUM:
            rendered = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as error:
        if "password" in str(error).lower():
            raise ReadingError(f"{name} is protected with a password. Remove the password and try again.") from None
        raise ReadingError(f"{name} is damaged and cannot be opened.") from None
    pages: list[Page] = []
    pictures: dict[str, str] = {}
    try:
        with PDFIUM:
            count = len(rendered)
        if count == 0:
            raise ReadingError(f"{name} has no pages.")
        if count > settings.MAX_PAGES:
            raise ReadingError(f"{name} has {count} pages. The limit is {settings.MAX_PAGES}. Split the file first.")
        try:
            plumber = pdfplumber.open(io.BytesIO(data))
        except Exception:
            plumber = None  # the page pictures can still be read with OCR
        for index in range(count):
            page = None
            if plumber:
                try:
                    source = plumber.pages[index]
                    words = _pdf_words(source)
                    text = ocr.lines_to_text(ocr.words_to_lines(words)) if words else ""
                    picture_area = sum(abs(i["width"] * i["height"]) for i in source.images)
                    mostly_picture = picture_area > 0.6 * source.width * source.height
                    if _usable(text) and not (mostly_picture and len(text) < 200):
                        tables = [[[c or "" for c in row] for row in t] for t in source.extract_tables() if len(t) > 1]
                        if not tables:
                            text = _in_columns(words, source.width) or text
                        if RIGHT_TO_LEFT.search(text):
                            with PDFIUM:
                                text = _logical_text(rendered[index]) or text
                        if source.images:
                            with PDFIUM:
                                sheet = rendered[index]
                            for more in _text_in_pictures(source, words, sheet, pictures):
                                text += f"\n{PICTURE_NOTE}\n{more}"
                        page = Page(index + 1, text, "text", 100.0, words, tables)
                    source.close()
                except Exception:
                    page = None
            if page is None:
                image = None
                with PDFIUM:
                    sheet = rendered[index]
                    if next(iter(sheet.get_objects(max_depth=2)), None) is not None:
                        image = sheet.render(scale=min(300 / 72, 4000 / max(sheet.get_size()))).to_pil()
                    sheet.close()
                page = _ocr_page(index + 1, image) if image else Page(index + 1, "", "none", 0.0)
            pages.append(page)
            if progress:
                progress(index + 1, count)
        if plumber:
            plumber.close()
    finally:
        with PDFIUM:
            rendered.close()
    return pages


def _text_words(text: str) -> list[ocr.Word]:
    """Give the words of a text file a place on the page, so that the same rules can read its tables."""
    return [ocr.Word(m.group(), 100.0, m.start() * 6, line * 14, len(m.group()) * 6, 10)
            for line, content in enumerate(text.split("\n")) for m in re.finditer(r"\S+", content)]


def _read_office(name: str, data: bytes, fingerprint: str) -> Document | None:
    try:
        found = office.read(name, data)
    except office.Problem as error:
        raise ReadingError(str(error)) from None
    if not found:
        return None
    kind, parts = found
    if len(parts) > settings.MAX_PAGES:
        raise ReadingError(f"{name} is too long. The limit is {settings.MAX_PAGES} pages, or about {settings.MAX_PAGES * office.ROWS_PER_PAGE:,} rows.")
    if not any(text.strip() for text, _ in parts):
        raise ReadingError(f"{name} contains no text. If it holds pictures, upload them as PDF or JPG.")
    pages = [Page(n, text, "text", 100.0, _text_words(text), tables) for n, (text, tables) in enumerate(parts, start=1)]
    return Document(name, data, kind, pages, fingerprint)


def read(name: str, data: bytes, progress: Callable[[int, int], None] | None = None) -> Document:
    """Read a file by its content. The name and extension do not matter."""
    if not data:
        raise ReadingError(f"{name} is empty.")
    if len(data) > settings.MAX_FILE_MB * 1024 * 1024:
        raise ReadingError(f"{name} is larger than {settings.MAX_FILE_MB} MB.")
    fingerprint = hashlib.sha256(data).hexdigest()
    if b"%PDF-" in data[:1024]:
        return Document(name, data, "pdf", _read_pdf(name, data, progress), fingerprint)
    if data.startswith((b"PK\x03\x04", office.OLD_OFFICE)):
        return _read_office(name, data, fingerprint)
    try:
        with Image.open(io.BytesIO(data)) as image:
            known = image.format in PICTURE_FORMATS
        if not known:
            raise ReadingError(f"{name}: this picture format is not supported.")
        frames = list(_frames(data))
    except ReadingError:
        raise
    except Image.DecompressionBombError:
        raise ReadingError(f"{name}: this picture is too large.") from None
    except Exception:
        document = _read_office(name, data, fingerprint)
        if document:
            return document
        raise ReadingError(f"{name} is a kind of file that cannot be read, or it is damaged.") from None
    pages = []
    for number, frame in enumerate(frames, start=1):
        pages.append(_ocr_page(number, frame))
        if progress:
            progress(number, len(frames))
    return Document(name, data, "picture", pages, fingerprint)


def read_file(path: str | Path) -> Document:
    path = Path(path)
    return read(path.name, path.read_bytes())
