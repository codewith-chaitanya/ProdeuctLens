"""Select new products from public catalogs after implementation. Send names only to the API."""

import html
import json
import os
import re
import secrets
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from backend.main import app
from backend.providers import SEARCH_PROVIDERS
from scripts.verify_live import Unavailable, check, retrieve


def select(host, prefix, category):
    root = "https://" + host + "/sitemap.xml"
    xml = retrieve(root).body.decode("utf-8")
    if "<sitemapindex" in xml:
        child = next(html.unescape(u.strip()) for u in re.findall(r"<loc>([^<]+)</loc>", xml)
                     if "product" in u and ".xml" in u and u.strip().startswith("https://" + host + "/"))
        xml = retrieve(child).body.decode("utf-8")
    pool = []
    for url in re.findall(r"<loc>([^<]+)</loc>", xml):
        url = html.unescape(url.strip())
        if not url.startswith("https://" + host + "/") or not re.match(
                r"^/(?:p/\d+|products?)/[^/]+/?$", urlsplit(url).path):
            continue
        slug = urlsplit(url).path.split("/")[-1]
        if not re.search(category, slug):
            continue
        if "reliancedigital" in host:
            slug = re.sub(r"-[a-z0-9]{6}(?:-\d+)?$", "", slug)
        query = (prefix + slug.replace("-", " ")).strip()
        if 4 <= len(query.split()) <= 12 and len(query) <= 90:
            pool.append((url, query))
    return secrets.choice(pool)


def main():
    # Isolate directory and catalog discovery without querying general web engines.
    SEARCH_PROVIDERS.clear()
    root = Path("runtime") / datetime.now(timezone.utc).strftime("holdout-%Y%m%dT%H%M%SZ")
    root.mkdir(parents=True)
    os.environ["DATABASE_PATH"] = str(root / "evidence.db")
    results = []
    print(root, flush=True)
    with TestClient(app) as c:
        for host, prefix, category in [
            ("www.decathlon.in", "", r"\b(?:cricket|yoga|cycling|football|camping)\b"),
            ("www.reliancedigital.in", "", r"\b(?:camera|laptop|cable|charger|speaker|television)\b"),
            ("thewholetruthfoods.com", "The Whole Truth ", r"\b(?:whey|muesli|protein|chocolate)\b"),
        ]:
            record = {"host": host}
            try:
                url, query = select(host, prefix, category)
                record.update(query=query, expected_url=url)
                response = c.post("/research", json={"text": query, "max_pages": 2})
                response.raise_for_status()
                run = response.json()
                record.update(run_id=run["id"], outcome=run["status"])
                src = next((s for s in run["sources"] if s["url"] == url), None)
                check(src is not None, "Expected URL not shortlisted")
                if src["status"] in ("blocked", "error"):
                    raise Unavailable(src["detail"])
                rows = [o for o in run["observations"] if o["source_id"] == src["id"]]
                check(rows, "Listing yielded no structured observations")
                fields = rows[0]["fields"]
                page = retrieve(url)
                markup = BeautifulSoup(page.body.decode("utf8", "replace"), "html.parser")
                data = [json.loads(t.string) for t in markup.find_all("script", type="application/ld+json") if t.string]
                product = next(p for p in data if isinstance(p, dict) and p.get("@type") == "Product"
                               and p.get("name") == fields["name"])
                offers = product["offers"]
                offers = offers if isinstance(offers, list) else [offers]
                check(any(Decimal(str(o["price"])) == Decimal(fields["price"]) and
                          o["priceCurrency"] == fields["currency"] == "INR" and
                          (len(offers) == 1 or o.get("sku") == fields.get("sku")) for o in offers),
                      "Offer discrepancy")
                record.update(name=fields["name"], price=fields["price"], variant=fields.get("variant"),
                              match=rows[0]["match"], retrieved_at=src["at"], sha256=src["sha256"])
                record["status"] = "PASS" if rows[0] == run["observations"][0] and rows[0]["match"]["level"] in (
                    "likely", "model", "exact") else "PARTIAL"
            except Unavailable as exc:
                record.update(status="BLOCKED", detail=str(exc))
            except Exception as exc:
                record.update(status="FAIL", detail=f"{type(exc).__name__}: {exc}")
            results.append(record)
            print(json.dumps(record, ensure_ascii=False), flush=True)
            (root / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf8")
    return int(any(r["status"] in ("FAIL", "BLOCKED") for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
