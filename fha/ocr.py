from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from . import config

try:
    import pdfplumber
except ImportError:
    pdfplumber = None


def _cache_path(pdf: Path) -> Path:
    key = hashlib.sha1(pdf.read_bytes()).hexdigest()[:16]
    d = config.VAR_DIR / "ocr_cache"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{pdf.stem}.{key}.json"
    shipped = config.ROOT / "var" / "ocr_cache" / p.name
    if not p.exists() and shipped.exists():
        p.write_bytes(shipped.read_bytes())
    return p


def _render(pdf: Path, page_no: int, dpi: int = 250):
    with pdfplumber.open(str(pdf)) as doc:
        return doc.pages[page_no].to_image(resolution=dpi).original.convert("RGB")


def _deskew(img):
    import numpy as np
    import cv2
    a = np.array(img.convert("L"))
    th = cv2.threshold(a, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    coords = np.column_stack(np.where(th > 0))
    if len(coords) < 50:
        return img
    angle = cv2.minAreaRect(coords.astype("float32"))[-1]
    if angle > 45:
        angle -= 90
    if abs(angle) < 0.3 or abs(angle) > 15:
        return img
    from PIL import Image
    return img.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor="white")


def _prep(img, mode: str):
    import numpy as np
    import cv2
    from PIL import Image
    a = np.array(img.convert("L"))
    if mode == "clahe":
        a = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(a)
        a = cv2.threshold(a, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    elif mode == "denoise":
        a = cv2.GaussianBlur(cv2.medianBlur(a, 5), (0, 0), 1.5)
        a = cv2.divide(a, cv2.medianBlur(a, 51), scale=255)
    elif mode == "adaptive":
        a = cv2.adaptiveThreshold(a, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)
    return Image.fromarray(a)


def _ocr_once(img):
    import pytesseract
    data = pytesseract.image_to_data(img, config="--psm 3", output_type=pytesseract.Output.DICT)
    words = [(t, float(c)) for t, c in zip(data["text"], data["conf"]) if t.strip() and float(c) >= 0]
    good = [c for t, c in words if len(t) > 1]
    conf = sum(good) / len(good) if good else 0.0
    score = conf * min(1.0, len(good) / 40)
    return score, conf


def ocr_image(img) -> dict:
    import pytesseract
    if config.TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD
    small = img.copy()
    small.thumbnail((1100, 1100))
    best = (-1.0, 0, "plain", 0.0)
    for mode in ("plain", "clahe", "denoise", "adaptive"):
        base = small if mode == "plain" else _prep(small, mode)
        for rot in (0, 90, 180, 270):
            score, conf = _ocr_once(base.rotate(-rot, expand=True, fillcolor="white") if rot else base)
            if score > best[0]:
                best = (score, rot, mode, conf)
        if best[3] >= 70:
            break
    _, rotation, mode, _ = best
    full = img if mode == "plain" else _prep(img, mode)
    if rotation:
        full = full.rotate(-rotation, expand=True, fillcolor="white")
    full = _deskew(full)
    data = pytesseract.image_to_data(full, config="--psm 3", output_type=pytesseract.Output.DICT)
    confs = [float(c) for c, t in zip(data["conf"], data["text"]) if t.strip() and float(c) >= 0]
    text = pytesseract.image_to_string(full, config="--psm 3")
    return {"text": text, "rotation": rotation, "preprocess": mode,
            "confidence": round(sum(confs) / len(confs), 1) if confs else 0.0}


def read_pdf(pdf: Path, use_cache: bool = True) -> list[dict]:
    pdf = Path(pdf)
    cp = _cache_path(pdf)
    if use_cache and cp.exists():
        return json.loads(cp.read_text(encoding="utf-8"))
    pages = []
    with pdfplumber.open(str(pdf)) as doc:
        n = len(doc.pages)
        texts = [(p.extract_text() or "") for p in doc.pages]
    for i in range(n):
        t = texts[i]
        if len(t.split()) >= 15:
            pages.append({"page": i + 1, "text": t, "method": "text", "rotation": 0, "confidence": 100.0})
        else:
            r = ocr_image(_render(pdf, i))
            pages.append({"page": i + 1, "text": r["text"], "method": "ocr", "rotation": r["rotation"],
                          "preprocess": r["preprocess"], "confidence": r["confidence"]})
    cp.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
    return pages


if __name__ == "__main__":
    import sys
    from concurrent.futures import ProcessPoolExecutor
    files = sorted(config.DOCS_DIR.glob("*.pdf"))
    if len(sys.argv) > 1:
        files = [f for f in files if any(a in f.name for a in sys.argv[1:])]
    with ProcessPoolExecutor(max_workers=max(1, (os.cpu_count() or 2))) as ex:
        for f, pages in zip(files, ex.map(read_pdf, files)):
            print(f.name, len(pages), [p["method"] for p in pages])
