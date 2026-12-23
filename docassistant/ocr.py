"""Read text from pictures with Tesseract. Pictures are cleaned up and straightened first."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

import cv2
import numpy as np
import pytesseract
from PIL import Image

from . import settings


class OcrMissing(RuntimeError):
    pass


@dataclass
class Word:
    text: str
    confidence: float  # 0 to 100
    x: float
    y: float
    w: float
    h: float


def _prepare_tesseract() -> None:
    path = settings.tesseract_path()
    if not path:
        raise OcrMissing("Tesseract OCR is not installed. See README, step 1.")
    pytesseract.pytesseract.tesseract_cmd = path
    folder = settings.tessdata_dir()
    if folder:
        os.environ["TESSDATA_PREFIX"] = str(folder)


def find_page(img: np.ndarray) -> np.ndarray:
    """If a photo shows a sheet of paper on a darker background, cut it out and make it flat."""
    h, w = img.shape[:2]
    scale = 800 / max(h, w)
    small = cv2.resize(img, None, fx=scale, fy=scale) if scale < 1 else img.copy()
    scale = min(scale, 1)
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), (7, 7), 0)
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return img
    biggest = max(contours, key=cv2.contourArea)
    share = cv2.contourArea(biggest) / (small.shape[0] * small.shape[1])
    if not 0.25 < share < 0.93:
        return img
    corners = cv2.approxPolyDP(biggest, 0.02 * cv2.arcLength(biggest, True), True)
    if len(corners) != 4 or not cv2.isContourConvex(corners):
        return img
    # A shadow on a scan also has an edge. Only a clearly darker background counts as "not paper".
    inside = np.zeros(gray.shape, np.uint8)
    cv2.fillConvexPoly(inside, corners, 255)
    outside = cv2.bitwise_not(cv2.dilate(inside, np.ones((15, 15), np.uint8)))
    paper, ground = cv2.mean(gray, inside)[0], cv2.mean(gray, outside)[0]
    if ground > 0.7 * paper:
        return img
    pts = corners.reshape(4, 2).astype("float32") / scale
    total, diff = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    box = np.array([pts[total.argmin()], pts[diff.argmin()], pts[total.argmax()], pts[diff.argmax()]], "float32")
    if len({tuple(p) for p in box}) != 4:
        return img
    width = int(max(np.linalg.norm(box[1] - box[0]), np.linalg.norm(box[2] - box[3])))
    height = int(max(np.linalg.norm(box[3] - box[0]), np.linalg.norm(box[2] - box[1])))
    target = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], "float32")
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(box, target), (width, height))


def _skew(gray: np.ndarray, most: int = 8) -> float:
    """Angle in degrees at which the text lines are most level."""
    scale = 900 / max(gray.shape)
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else gray
    ink = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    h, w = ink.shape

    def score(angle: float) -> float:
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
        rows = cv2.warpAffine(ink, m, (w, h), flags=cv2.INTER_NEAREST).sum(axis=1, dtype=np.float64)
        return float(((rows[1:] - rows[:-1]) ** 2).sum())

    best = max(np.arange(-most, most + 0.1, 1.0), key=score)
    best = max(np.arange(best - 0.8, best + 0.81, 0.2), key=score)
    return float(best) if score(best) > score(0) * 1.05 else 0.0


def _turn(gray: np.ndarray) -> np.ndarray:
    """Turn pages that lie on their side or upside down."""
    try:
        osd = pytesseract.image_to_osd(gray, config="--psm 0")
    except pytesseract.TesseractError:
        return gray  # too little text to tell
    angle = int(re.search(r"Rotate: (\d+)", osd)[1])
    sure = float(re.search(r"Orientation confidence: ([\d.]+)", osd)[1])
    if angle and sure > 1.5:
        return np.ascontiguousarray(np.rot90(gray, k=-(angle // 90)))
    return gray


def clean(image: Image.Image, most_tilt: int = 8) -> np.ndarray:
    img = find_page(np.array(image.convert("RGB")))
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    longest = max(gray.shape)
    if longest < 2000:
        gray = cv2.resize(gray, None, fx=min(3.0, 2300 / longest), fy=min(3.0, 2300 / longest), interpolation=cv2.INTER_CUBIC)
    elif longest > 4500:
        gray = cv2.resize(gray, None, fx=4500 / longest, fy=4500 / longest, interpolation=cv2.INTER_AREA)
    if gray.mean() < 100:  # light text on dark, such as a dark-mode screenshot
        gray = 255 - gray
    background = cv2.medianBlur(cv2.dilate(gray, np.ones((15, 15), np.uint8)), 51)
    gray = cv2.divide(gray, background, scale=255)  # removes shadows
    gray = _turn(gray)
    angle = _skew(gray, most_tilt)
    if angle:
        h, w = gray.shape
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
        gray = cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    return gray


def _words(gray: np.ndarray, psm: int) -> list[Word]:
    data = pytesseract.image_to_data(
        gray, lang="deu+eng", config=f"--psm {psm} --dpi 300 -c preserve_interword_spaces=1",
        output_type=pytesseract.Output.DICT, timeout=120,
    )
    return [
        Word(t.strip(), float(c), x, y, w, h)
        for t, c, x, y, w, h in zip(data["text"], data["conf"], data["left"], data["top"], data["width"], data["height"])
        if t.strip() and float(c) >= 0
    ]


def quality(words: list[Word]) -> float:
    letters = sum(len(w.text) for w in words)
    return sum(w.confidence * len(w.text) for w in words) / letters if letters else 0.0


def read_picture(image: Image.Image) -> list[Word]:
    """Return the words of a picture. An empty list means that no text was found."""
    _prepare_tesseract()
    gray = clean(image)
    words = _words(gray, 4)
    if quality(words) < 60 or len(words) < 5:
        other = _words(gray, 11)
        if quality(other) * min(len(other), 50) > quality(words) * min(len(words), 50):
            words = other
    if quality(words) < 60 or len(words) < 5:  # perhaps a photo that was taken at an angle
        other = _words(clean(image, 25), 4)
        if quality(other) > 80 and quality(other) * min(len(other), 50) > quality(words) * min(len(words), 50):
            words = other
    words = [w for w in words if w.confidence >= 20 and re.search(r"\w|[€$£%]", w.text)]
    # Patterns in a photo can look like a few letters. Real text has whole words.
    if quality(words) < 45 or not any(len(re.sub(r"\W", "", w.text)) >= 3 and w.confidence > 55 for w in words):
        return []
    return words


def words_to_lines(words: list[Word]) -> list[list[Word]]:
    """Put words that stand at the same height into one line, so table rows stay together."""
    lines: list[list[Word]] = []
    for word in sorted(words, key=lambda w: w.y + w.h / 2):
        middle = word.y + word.h / 2
        if lines:
            last = lines[-1]
            line_middle = sum(w.y + w.h / 2 for w in last) / len(last)
            height = sorted(w.h for w in last)[len(last) // 2]
            if abs(middle - line_middle) < 0.5 * max(height, min(word.h, height * 1.5)):
                last.append(word)
                continue
        lines.append([word])
    return [sorted(line, key=lambda w: w.x) for line in lines]


def lines_to_text(lines: list[list[Word]]) -> str:
    out = []
    for line in lines:
        text = line[0].text
        for before, word in zip(line, line[1:]):
            gap = word.x - (before.x + before.w)
            text += ("   " if gap > 1.5 * max(before.h, word.h) else " ") + word.text
        out.append(text)
    return "\n".join(out)
