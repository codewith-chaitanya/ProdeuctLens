"""Local imports never cause retrieval. Browser data and OCR are attributed, untrusted sources."""

import hashlib
import html
import json
import re
import uuid
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from . import db
from .extract import clean, extract, price, put
from .inputs import MAX_PHOTO, photo, valid_gtin
from .net import Page, normalize, now

router = APIRouter()


class Capture(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(max_length=3000)
    json_ld: list[str] = Field(default_factory=list, max_length=12)
    meta: dict[str, str] = Field(default_factory=dict, max_length=12)
    visible: str = Field(default="", max_length=6000)


class Label(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=2, max_length=6000)


def save_capture(kind, page, rows, note=""):
    if not rows:
        raise ValueError("No product-scoped evidence in capture")
    source = dict(page.metadata(), provider=kind, role="capture", cached=False)
    run = {"id": uuid.uuid4().hex, "started": page.at, "finished": now(), "status": "captured",
           "input": {"kind": kind, "ocr_status": note}, "sources": [source], "observations": []}
    for row in rows:
        run["observations"].append(dict(row, source_index=0, match={
            "level": "captured", "reason": "User-supplied evidence, identity requires checking", "score": None}))
    db.save(run)
    return run


def declarations(text, row, prefix):
    keys = {"name": "name", "product": "name", "product name": "name", "brand": "brand", "model": "model",
            "size": "variant", "quantity": "variant", "net quantity": "variant", "colour": "color",
            "color": "color", "ingredients": "ingredients", "contains": "allergens",
            "may contain": "may_contain", "batch": "batch", "expiry": "expiry",
            "use by": "expiry", "best before": "best_before", "warranty": "warranty",
            "manufacturer": "manufacturer", "consumer care": "consumer_care",
            "country of origin": "origin", "fssai": "fssai", "bis registration": "bis",
            "warning": "warning", "sku": "sku"}
    for i, line in enumerate(text.splitlines(), 1):
        loc = f"{prefix} line {i}"
        label, sep, val = line.partition(":")
        label, val = label.strip().casefold(), val.strip()
        if sep and label in keys and val:
            put(row, keys[label], val, loc)
        elif sep and label in ("gtin", "ean", "barcode", "upc"):
            code = re.sub(r"[\s-]", "", val)
            if not valid_gtin(code):
                raise ValueError(f"Invalid check digit or GTIN length on line {i}")
            put(row, "gtin", code, loc)
        elif sep and label in ("claim", "claims") and val:
            row["fields"].setdefault("claims", []).append(val)
            row["evidence"]["claims"] = row["evidence"].get("claims", "") + " " + loc
        elif sep and label.startswith("spec ") and val:
            row["fields"].setdefault("specifications", {})[label[5:]] = val
            row["evidence"]["specifications"] = row["evidence"].get("specifications", "") + " " + loc
        elif sep and label in ("sugars per 100g", "sugars per 100ml", "total sugars per 100g", "total sugars per 100ml"):
            if re.fullmatch(r"\d+(?:\.\d+)?\s*g", val, re.I):
                put(row, "sugars_" + label.split()[-1], val, loc)
        money = re.fullmatch(r"\s*(MRP|M\.R\.P\.?|price|sale price)\s*:?\s*(?:₹|INR|Rs\.?)\s*([\d,.]+)\s*(?:inclusive of all taxes)?\s*", line, re.I)
        if money and (amount := price(money[2])):
            key = "mrp" if money[1].lower().startswith("m") else "price"
            if key == "price" and row["fields"].get("price") and float(row["fields"]["price"]) != float(amount):
                put(row, "display_price", amount, loc)
            else:
                put(row, key, amount, loc)
                if key == "price":
                    put(row, "currency", "INR", loc)
        discount = re.fullmatch(r"\s*(?:discount\s*:?\s*)?(\d{1,3}(?:\.\d+)?)\s*%\s*(?:off)?\s*", line, re.I)
        if discount and ("off" in line.lower() or "discount" in line.lower()):
            put(row, "discount_percent", discount[1], loc)


def label_run(text, data, kind, code="", note=""):
    digest = hashlib.sha256(data).hexdigest()
    url = "local:" + digest
    row = {"fields": {}, "evidence": {}}
    if code:
        put(row, "gtin", code, "Local barcode or printed check digits")
    declarations(text, row, kind)
    if not row["fields"].get("name") and text:
        heading = next((v.strip() for v in text.splitlines() if len(v.strip()) >= 3 and ":" not in v), "")
        put(row, "name", heading[:160], "First unlabelled line, unverified")
    put(row, "label_text", text, kind)
    return save_capture(kind, Page(url, url, "ok", sha256=digest), [row], note)


@router.post("/capture/label")
def capture_label(body: Label):
    try:
        return label_run(body.text.strip(), body.text.encode(), "Pasted label")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/capture/photo")
def capture_photo(file: UploadFile):
    data = file.file.read(MAX_PHOTO + 1)
    try:
        item = photo(data)
        return label_run(item.text, data, "Local OCR", item.gtin, item.ocr_status)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/capture/browser")
def capture_browser(body: Capture):
    try:
        parsed = urlsplit(normalize(body.url))
        url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        tags = []
        for script in body.json_ld:
            try:
                obj = json.loads(script)
            except ValueError:
                continue
            tags.append('<script type="application/ld+json">' + json.dumps(obj).replace("<", "\\u003c") + "</script>")
        for k, v in body.meta.items():
            if k in {"og:title", "og:description", "og:image", "og:type", "product:price:amount", "product:price:currency"}:
                tags.append(f'<meta property="{k}" content="{html.escape(v, quote=True)}">')
        page = Page(url, url, "ok", content_type="text/html", body="".join(tags).encode(),
                    sha256=hashlib.sha256(body.model_dump_json().encode()).hexdigest())
        rows = extract(page)
        if len(rows) <= 1 and body.visible.strip():
            row = rows[0] if rows else {"fields": {}, "evidence": {}}
            declarations(body.visible, row, "Visible product details")
            if row["fields"].get("name"):
                rows = [row]
        return save_capture("Browser capture", page, rows)
    except (ValueError, TypeError, RecursionError, AttributeError, KeyError, IndexError) as exc:
        raise HTTPException(422, "No usable product capture or invalid fields") from exc
