"""Select unfamiliar product URLs before inspection and check live facts and offline decisions."""

import argparse
import html
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from backend import db
from backend.main import app
from scripts.verify_live import check, retrieve, Unavailable


def choose(host, pattern, count):
    root = "https://" + host
    xml = retrieve(root + "/sitemap.xml").body.decode("utf-8")
    if "<sitemapindex" in xml:
        child = next(html.unescape(u.strip()) for u in re.findall("<loc>([^<]+)</loc>", xml)
                     if "product" in u and ".xml" in u and u.strip().startswith(root + "/"))
        xml = retrieve(child).body.decode("utf-8")
    pool = [html.unescape(url.strip()) for url in re.findall("<loc>([^<]+)</loc>", xml)
            if url.strip().startswith(root + "/") and re.search(pattern, url) and
            not re.search(r"8502149|8543432|8648483|muesli-350g-2|bc151innv|181-pro|airdopes-148|m241", url)]
    return secrets.SystemRandom().sample(sorted(set(pool)), count)


def check_report(c, payload):
    response = c.post("/analysis", json=payload)
    if response.status_code == 429:
        time.sleep(int(response.headers["Retry-After"]) + 1)
        response = c.post("/analysis", json=payload)
    response.raise_for_status()
    report = response.json()
    check(c.get("/analysis/" + report["id"]).json() == report, "Saved decision differs")
    for row in report["report"] + report["alternatives"] + report["offers"] + report["missing"]:
        check(row["citations"] and all(x in report["citations"] for x in row["citations"]), "Broken citation")
    for ref in report["citations"].values():
        if "locator" in ref:
            obs = db.load(ref["run_id"])["observations"][ref["observation_index"]]
            check(obs["fields"][ref["field"]] == ref["value"], "Cited value changed")
            check(obs["evidence"][ref["field"]] == ref["locator"], "Cited locator changed")
    check("score" not in report, "Universal score")
    return report


def verify(c, rec):
    url = rec["url"]
    response = c.post("/research", json={"text": url, "discover": False})
    response.raise_for_status()
    run = response.json()
    src = run["sources"][0]
    rec.update(run=run["id"], at=src["at"], digest=src["sha256"])
    if src["status"] in ("blocked","error"):
        raise Unavailable(src["detail"])
    check(run["observations"], "No product extracted")
    row = run["observations"][0]
    f = row["fields"]
    raw = retrieve(url)
    page = BeautifulSoup(raw.body.decode("utf-8","replace"), "html.parser")
    products = [json.loads(t.string) for t in page.select('script[type="application/ld+json"]') if t.string]
    product = next(p for p in products if isinstance(p, dict) and p.get("@type") == "Product"
                   and " ".join(p.get("name", "").split()) == f["name"])
    offers = product["offers"]
    offers = offers if isinstance(offers, list) else [offers]
    check(any(Decimal(str(o["price"])) == Decimal(f["price"]) and o["priceCurrency"] == f["currency"] == "INR"
              and (len(offers)==1 or f.get("sku")==o.get("sku")) for o in offers), "Offer mismatch")
    rec.update(name=f["name"], price=f["price"], variant=f.get("variant"), gtin=f.get("gtin"),
               mrp=f.get("mrp"), discount=f.get("discount_percent"), second_read=raw.at)
    visible = re.sub(r"[,\s]", "", page.get_text(" ",strip=True))
    if f.get("mrp"):
        check("MRP₹"+str(int(Decimal(f["mrp"]))) in visible, "MRP mismatch")
    if f.get("discount_percent"):
        check(f["discount_percent"]+"%OFF" in visible, "Discount excerpt mismatch")
    if f.get("ingredients") and isinstance(f["ingredients"], list):
        unescaped = raw.body.decode("utf8","replace").replace('\\"','"')
        check(all('"key":"' + entry["name"] + '"' in unescaped for entry in f["ingredients"]), "Ingredient mismatch")
    # Import the actual product JSON via the capture endpoint and verify its provenance.
    capture = c.post("/capture/browser", json={"url": url, "json_ld": [json.dumps(product)]})
    capture.raise_for_status()
    rec["capture"] = capture.json()["id"]
    report = check_report(c, {"run_ids":[rec["run"], rec["capture"]], "observation_index":0})
    rec.update(verdict=report["recommendation"]["label"], report_id=report["id"],
               matched=len(report["identity"]["matched"]), citations=len(report["citations"]),
               comparisons=[f["text"] for f in report["findings"] if f["area"]=="discount"])
    if f.get("sku") or f.get("gtin"):
        check(rec["matched"] >= 1, "Capture not linked to the same SKU or GTIN")
    if len(offers)>1 and len({o.get("sku") for o in offers}) > 1:
        check(all(x["fields"].get("sku")==f["sku"] for x in report["offers"]), "Mixed variants")
    rec["status"] = "PASS"


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--replay", type=Path, help="Recheck saved reports without network calls")
    args.add_argument("--retest", type=Path, help="Read the same public URLs again in a new database")
    a = args.parse_args()
    folder = a.replay or Path("runtime") / datetime.now(timezone.utc).strftime("consumer-%Y%m%dT%H%M%SZ")
    folder.mkdir(parents=True, exist_ok=True)
    print(folder, flush=True)
    os.environ["DATABASE_PATH"] = str(folder / "evidence.db")
    path = folder / "results.json"
    records = json.loads(path.read_text(encoding="utf8")) if a.replay else []
    with TestClient(app) as c:
        if a.retest and a.replay:
            raise ValueError("Choose either replay or retest")
        if a.retest:
            records = [{"url":r["url"]} for r in json.loads((a.retest/"results.json").read_text(encoding="utf8"))]
        elif not a.replay:
            for host, pattern, n in [
                ("www.decathlon.in", r"/p/\d+/(?:hiking|trekking)-backpack-.*(?:l-|litres)", 2),
                ("www.reliancedigital.in", r"/product/.*(?:power-bank|powerbank|bluetooth-speaker|micro-usb-cable)", 1),
                ("thewholetruthfoods.com", r"/products/.*muesli.*(?:350|700|750)", 1),
            ]:
                try:
                    records.extend({"url":url} for url in choose(host,pattern,n))
                except Exception as exc:
                    records.append({"host":host,"status":"BLOCKED" if isinstance(exc,Unavailable) else "FAIL","detail":str(exc)})
        if not a.replay:
            path.write_text(json.dumps(records,indent=2), encoding="utf8")
            for rec in records:
                if "url" in rec:
                    try:
                        verify(c, rec)
                    except Exception as exc:
                        rec.update(status="BLOCKED" if isinstance(exc,Unavailable) else "FAIL",
                                   detail=f"{type(exc).__name__}: {exc}")
                print(rec, flush=True)
                path.write_text(json.dumps(records,indent=2,ensure_ascii=False), encoding="utf8")
        for rec in records:
            if rec.get("status") != "PASS":
                continue
            report = check_report(c, {"run_ids":[rec["run"]], "observation_index":0})
            rec["alternatives"] = [a["url"] for a in report["alternatives"]]
            rec["latest"] = report["id"]
            rec["latest_verdict"] = report["recommendation"]["label"]
            for alt in report["alternatives"]:
                check(alt["url"] != rec["url"] and any(x.get("url")==alt["url"] and x.get("status")=="PASS" for x in records),
                      "Alternative has no verified source")
            if any(x["status"]=="observed" for x in report["offers"]):
                budget = check_report(c, {"run_ids":[rec["run"]],"observation_index":0,"preferences":{"budget_inr":1}})
                check(budget["recommendation"]["label"]=="Not Recommended","Over-budget offer accepted")
            print(rec["name"], report["recommendation"]["label"], rec["alternatives"], flush=True)
        path.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf8")
    return int(any(r.get("status")!="PASS" for r in records))


if __name__ == "__main__":
    raise SystemExit(main())
