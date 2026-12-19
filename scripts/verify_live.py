"""Opt-in, real network checks. No product fixtures are imported by the application."""

import argparse
import io
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import app
from backend.net import transport

# Public examples selected for validation only. All returned values come from live sources.
PACKAGE = "https://images.openbeautyfacts.org/images/products/890/103/091/3006/front_en.6.400.jpg"
CASES = {
    "name": "Ninja Blast Portable Cordless Blender Denim Blue BC151INNV",
    "description": "The Whole Truth Crunchy Peanut Butter With Dates 925g\nNut Spreads",
    "url": "https://www.decathlon.in/p/8502149/hiking-backpack-10-l-arpenaz-50-blue",
    "food_gtin": "8901058900194",
    "beauty_gtin": "8901030913006",
    "photo": PACKAGE,
}


class Unavailable(Exception):
    pass


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def retrieve(url, api=False):
    p = transport.get(url, mode="api" if api else "web", delay=4.2 if api else 0)
    if p.status != "ok":
        raise Unavailable(f"{p.status} {p.http} {p.detail} {url}")
    return p


def listing_check(raw, fields, case, run):
    # Read the source separately. Do not call the application's extraction functions.
    soup = BeautifulSoup(raw, "html.parser")
    schema = []
    for el in soup.find_all("script", type="application/ld+json"):
        try:
            obj = json.loads(el.string or "")
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("@type") == "Product":
            schema.append(obj)
    p = next((o for o in schema if o.get("name") == fields["name"]), None)
    check(p, "Source product name missing or changed")
    offers = p["offers"] if isinstance(p["offers"], list) else [p["offers"]]
    offer = next(o for o in offers if o.get("sku") == fields.get("sku") or len(offers) == 1)
    check(Decimal(str(offer["price"])) == Decimal(fields["price"]), "Price disagreement")
    check(offer["priceCurrency"] == fields["currency"] == "INR", "Currency disagreement")
    desc = BeautifulSoup(p["description"], "html.parser").get_text(" ")
    check(" ".join(desc.split()) == fields["description"], "Description differs")
    if case == "description":
        check("925g" in offer["name"] == fields["variant"], "Incorrect pack")
        check(any("325g" in str(o["fields"].get("variant")) and o["match"]["level"] == "conflict"
                  for o in run["observations"]), "Other pack was not rejected")
        data = raw.replace('\\"', '"')
        check(len(fields["ingredients"]) >= 2, "No ingredient details")
        for part in fields["ingredients"]:
            check(f'"key":"{part["name"]}","value":"{part["value"]}"' in data, "Ingredient mismatch")
        check(fields["claims"] and all(s in fields["description"] for s in fields["claims"]), "Claim mismatch")
    elif case == "name":
        check(fields["model"] == "BC151INNV" and run["status"] == "model", "Incorrect blender model")
        check(fields["model"] in soup.get_text(" ", strip=True), "Model absent from visible page")
        check(fields["specifications"]["Model"] == fields["model"], "Model disagrees with specs")
        check(fields["claims"][0] in soup.get_text(" ", strip=True), "Claim missing from page")
    else:
        check("8502149" == str(p["sku"]) == fields["sku"], "Different backpack SKU")
    image = fields["images"][0]
    check(image in raw or image.replace("&", "&amp;") in raw, "Image absent from listing")
    try:
        body = retrieve(image).body
    except Unavailable as exc:
        return {"status": "BLOCKED", "url": image, "detail": str(exc)}
    with Image.open(io.BytesIO(body)) as img:
        img.verify()
        return {"status": "PASS", "url": image, "size": img.size}


def verify(client, case, value, result):
    if case == "photo":
        package = retrieve(value)
        result.update(package_sha256=package.sha256)
        response = client.post("/research/photo", files={"file": ("package.jpg", package.body, "image/jpeg")})
    else:
        response = client.post("/research", json={"text": value, "discover": case in ("name", "description"),
                                                    "max_pages": 2})
    response.raise_for_status()
    run = response.json()
    check(client.get("/research/" + run["id"]).json() == run, "SQLite round-trip changed evidence")
    result.update(run_id=run["id"], detected=run["input"]["kind"], outcome=run["status"],
                  services=[[s["provider"], s["status"], s["http"]] for s in run["sources"]])
    check(run["input"]["kind"] == ("barcode" if case.endswith("_gtin") else case), "Detection mismatch")
    if not run["observations"] and run["status"] in ("blocked", "error"):
        raise Unavailable(str(result["services"]))
    check(run["observations"], "No source observations")
    if case == "photo":
        result["query"] = run["input"]["query"]
        check(run["input"]["ocr_status"] == "ok", "OCR failed")
        matches = [r for r in run["observations"] if r["fields"].get("gtin") == CASES["beauty_gtin"]]
        check(matches, "Photographed product missing from candidates")
        row = matches[0]
        check(row["match"]["level"] != "exact", "OCR alone cannot confirm an exact variant")
        result["candidate_count"] = len(run["observations"])
        result["correct_rank"] = run["observations"].index(row) + 1
        check("thumbnail" not in run["input"], "Input pixels were retained")
    else:
        row = run["observations"][0]
    fields = row["fields"]
    src = next(s for s in run["sources"] if s["id"] == row["source_id"])
    check(src["status"] == "ok" and src["sha256"] and set(row["evidence"]) == set(fields), "Incomplete evidence")
    result.update(source=src["final_url"], at=src["at"], sha256=src["sha256"], match=row["match"],
                  fields={k: fields[k] for k in ("name", "brand", "model", "variant", "gtin", "sku",
                                               "price", "currency") if k in fields})
    if "ingredients" in fields:
        result["ingredients_excerpt"] = str(fields["ingredients"])[:95]
    if case.endswith("_gtin") or case == "photo":
        check(fields["gtin"] == (CASES["beauty_gtin"] if case == "photo" else value), "GTIN disagreement")
        if case != "photo":
            check(run["status"] == "exact", "GTIN was not matched")
        p = retrieve(src["final_url"], api=True)
        payload = json.loads(p.body)
        product = (next(o for o in payload["products"] if o["code"] == fields["gtin"])
                   if case == "photo" else payload["product"])
        for key in ("gtin", "name", "brand", "ingredients"):
            check(fields[key] == product[row["evidence"][key].split(".")[-1]], f"Source disagreement on {key}")
        check(fields["images"][0] in product.values(), "Source image disagreement")
    else:
        p = retrieve(src["final_url"])
        result["verified_image"] = listing_check(p.body.decode("utf8", "replace"), fields, case, run)
    result["second_read"] = p.at
    result["field_check"] = "PASS"
    partial = result.get("verified_image", {}).get("status") == "BLOCKED" or (
        case == "photo" and (result["correct_rank"] != 1 or row["match"]["level"] != "visual"))
    result["status"] = "PARTIAL" if partial else "PASS"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=list(CASES), help="Run only one check after service recovery")
    selected = parser.parse_args().case
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    root = Path("runtime") / ("proof-" + stamp)
    root.mkdir(parents=True)
    os.environ["DATABASE_PATH"] = str(root / "evidence.db")
    print(root, flush=True)
    results = {}
    with TestClient(app) as client:
        check(client.get("/health").json()["status"] == "ok", "Health check failed")
        for case, value in CASES.items():
            if selected and case != selected:
                continue
            result = results[case] = {}
            try:
                verify(client, case, value, result)
            except Unavailable as exc:
                result.update(status="BLOCKED", detail=str(exc))
            except Exception as exc:
                result.update(status="FAIL", detail=f"{type(exc).__name__}: {exc}")
            print(case, json.dumps(result, ensure_ascii=False), flush=True)
            (root / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
    return int(any(r["status"] in ("FAIL", "BLOCKED") for r in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
