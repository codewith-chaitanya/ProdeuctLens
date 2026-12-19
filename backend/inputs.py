"""Input identification, GS1 check digits and offline label reading."""

import io
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageOps, UnidentifiedImageError

from .barcodes import read_codes

MAX_PHOTO = 8 * 1024 * 1024
MAX_PIXELS = 20_000_000


@dataclass
class Input:
    kind: str
    text: str
    query: str = ""
    gtin: str = ""
    url: str = ""
    ocr_status: str = ""
    thumbnail: bytes = field(default=b"", repr=False)


def valid_gtin(s: str) -> bool:
    if len(s) not in (8, 12, 13, 14) or not s.isascii() or not s.isdigit() or not int(s):
        return False
    return sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(s[::-1])) % 10 == 0


def query_from(text: str) -> str:
    # Send just identifying words, leaving long descriptions and contact data local.
    text = re.sub(r"https?://\S+|\S+@\S+", " ", text, flags=re.I)
    text = re.split(r"\b(?:ingredients?|directions|nutrition facts|manufactured by|mrp)\s*[:\-]", text, flags=re.I)[0]
    words = re.findall(r"[\w][\w+./%-]*", text, re.UNICODE)
    return " ".join(dict.fromkeys(words[:14]))[:150].strip()


def detect(text: str) -> Input:
    s = text.strip()
    if not s or len(s) > 6000:
        raise ValueError("Supply between 1 and 6000 characters")
    if re.match(r"^(?:[a-z][\w+.-]*://|www\.)", s, re.I) or re.fullmatch(
        r"[\w-]+(?:\.[\w-]+)*\.[a-zA-Z]{2,}(?:/\S*)?", s
    ):
        url = s if "://" in s else "https://" + s
        if urlsplit(url).scheme not in ("http", "https"):
            raise ValueError("Only HTTP and HTTPS are supported")
        return Input("url", url, url=url)
    if re.fullmatch(r"[0-9\s-]+", s):
        code = re.sub(r"[\s-]", "", s)
        if not valid_gtin(code):
            raise ValueError("Invalid GTIN length or check digit")
        return Input("barcode", s, gtin=code)
    kind = "description" if len(s.split()) > 12 or len(s) > 95 or "\n" in s or re.search(
        r"\b(ingredients|features|specifications|description)\s*:", s, re.I
    ) else "name"
    query = query_from(s)
    if not query:
        raise ValueError("No product words found")
    code = next((n for n in re.findall(r"(?<!\d)\d{8,14}(?!\d)", s) if valid_gtin(n)), "")
    return Input(kind, s, query, code)


def tesseract() -> str | None:
    configured = os.getenv("TESSERACT_CMD") or shutil.which("tesseract")
    if configured:
        return configured
    candidate = Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Tesseract-OCR/tesseract.exe"
    return str(candidate) if candidate.is_file() else None


def decode_image(data: bytes):
    if not data or len(data) > MAX_PHOTO:
        raise ValueError("Supply a JPEG, PNG or WebP up to 8 MiB")
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as src:
            if src.width * src.height > MAX_PIXELS:
                raise ValueError("Image exceeds 20 megapixels")
            return ImageOps.exif_transpose(src).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Unsupported or damaged image") from exc


def thumbnail(img):
    return img.resize((24, 24), Image.Resampling.LANCZOS).tobytes()


def photo(data: bytes) -> Input:
    img = decode_image(data)
    pixels = thumbnail(img)
    codes = {code for code in read_codes(img) if valid_gtin(code)}
    if len(codes) > 1:
        raise ValueError("Multiple barcodes detected. Crop to one product")
    code = next(iter(codes), "")
    exe = tesseract()
    text, status = "", "unavailable"
    if exe:
        img.thumbnail((2400, 2400))
        buf = io.BytesIO()
        ImageOps.autocontrast(img.convert("L")).save(buf, "PNG")
        try:
            proc = subprocess.run(
                [exe, "stdin", "stdout", "-l", os.getenv("OCR_LANG", "eng"), "--psm", "11"],
                input=buf.getvalue(), capture_output=True, timeout=12, check=True,
            )
            text = proc.stdout.decode("utf-8", "replace").strip()[:6000]
            status = "ok" if text else "no_text"
        except (OSError, subprocess.SubprocessError):
            status = "error"
    if not code:
        code = next((n for n in re.findall(r"(?<!\d)\d{8,14}(?!\d)", text) if valid_gtin(n)), "")
    # Sparse OCR often appends noisy slogans. Use a short, legible label prefix
    # for discovery and retain the untouched OCR output for review.
    tokens = [w for w in query_from(text).split() if len(w) >= 3 and not w.isdecimal()]
    q = " ".join(tokens[:3])
    if not code and not q:
        raise ValueError(f"No readable label or valid barcode (OCR {status})")
    return Input("photo", text, q if not code else "", code, ocr_status=status, thumbnail=pixels)
