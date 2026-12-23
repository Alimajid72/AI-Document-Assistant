"""Paths and settings. Secrets come only from the private .env file."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
OUTPUT = ROOT / "output"

MAX_FILE_MB = 100
MAX_PAGES = 500

# Online, for each visitor
ONLINE_FILE_MB, ONLINE_PAGES, ONLINE_FILES, ONLINE_TOTAL_MB = 25, 50, 20, 100


def get(name: str, default: str = "") -> str:
    """Read a setting. The .env file is read each time, so a new key works without a restart."""
    value = (dotenv_values(ENV_FILE).get(name) if ENV_FILE.exists() else None) or os.environ.get(name)
    return (value or default).strip()


def number(name: str, default: int) -> int:
    value = get(name)
    return int(value) if value.isdigit() else default


def tesseract_path() -> str | None:
    found = get("TESSERACT_PATH") or shutil.which("tesseract")
    for candidate in (found, r"C:\Program Files\Tesseract-OCR\tesseract.exe"):
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def tessdata_dir() -> Path | None:
    own = ROOT / "tessdata"
    return own if (own / "eng.traineddata").exists() else None
