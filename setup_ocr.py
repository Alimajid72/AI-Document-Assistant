"""Download the most accurate OCR language files (German and English) once."""
import urllib.request
from pathlib import Path

FOLDER = Path(__file__).resolve().parent / "tessdata"
FILES = {
    "deu": "https://github.com/tesseract-ocr/tessdata_best/raw/main/deu.traineddata",
    "eng": "https://github.com/tesseract-ocr/tessdata_best/raw/main/eng.traineddata",
    "osd": "https://github.com/tesseract-ocr/tessdata/raw/main/osd.traineddata",
}

FOLDER.mkdir(exist_ok=True)
for name, address in FILES.items():
    target = FOLDER / f"{name}.traineddata"
    if not target.exists():
        print(f"Downloading {name} ...")
        part = target.with_suffix(".part")
        urllib.request.urlretrieve(address, part)
        part.replace(target)
