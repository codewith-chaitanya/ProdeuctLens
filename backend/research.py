"""Run evidence-backed research without merging incompatible listings."""

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from functools import partial
from urllib.parse import urlsplit

from . import db
from .extract import extract
from .inputs import Input, decode_image, query_from, thumbnail
from .match import match
from .net import now, transport
from .providers import (SEARCH_PROVIDERS, Batch, directory, failure, groups, open_facts,
                        site_role, sitemap)

log = logging.getLogger(__name__)


def listing(url, provider):
    batch = Batch()
    page = transport.get(url)
    src = batch.record(page, provider, site_role(page.final_url))
    if page.status == "ok":
        try:
            for row in extract(page):
                batch.rows.append(dict(row, source_index=0))
            if not batch.rows:
                src.update(status="no_product_data", detail="No supported product markup")
        except Exception as exc:
            src.update(status="parse_error", detail=type(exc).__name__)
    return batch


def run_jobs(jobs):
    def safe(job):
        name, call = job
        try:
            return call()
        except Exception as exc:
            log.warning("Adapter %s failed (%s)", name, type(exc).__name__)
            return failure(name, type(exc).__name__)
    with ThreadPoolExecutor(max_workers=5) as pool:
        return list(pool.map(safe, jobs))


def local_links(gtin):
    with db.database() as con:
        rows = con.execute("""SELECT DISTINCT r.final_url FROM evidence e
            JOIN observations o ON e.observation_id=o.id JOIN retrievals r ON r.id=o.source_id
            WHERE e.field='gtin' AND e.value_json IN (?,?,?,?)
            AND r.role IN ('listing','retailer','brand_store') AND r.status='ok' LIMIT 3""",
            tuple(db.encode(gtin.zfill(14)[-size:]) if gtin.zfill(14)[:-size].strip("0") == ""
                  else "" for size in (8, 12, 13, 14)))
        return [row[0] for row in rows]


def compare_photos(pixels, run):
    """Rerank nearly identical package images. This cannot establish an exact GTIN."""
    checked = {}
    for row in sorted(run["observations"], key=lambda r: r["match"]["score"] or 0, reverse=True):
        candidates = row["fields"].get("images")
        if not candidates or row["match"]["level"] not in ("likely", "unverified"):
            continue
        url = candidates[0]
        if url not in checked:
            if len(checked) >= 4:
                continue
            page = transport.get(url, limit=3_000_000)
            entry = dict(page.metadata(), provider="Package comparison", role="image", cached=False)
            run["sources"].append(entry)
            checked[url] = None
            if page.status == "ok":
                try:
                    reference = thumbnail(decode_image(page.body))
                    rms = (sum((a-b)**2 for a, b in zip(reference, pixels)) / len(pixels)) ** .5
                    checked[url] = round(rms, 2)
                except ValueError as exc:
                    entry.update(status="parse_error", detail=str(exc))
        if checked[url] is not None:
            row["match"].update(reference_image=url, thumbnail_rgb_rmse=checked[url])
            if checked[url] <= 6:
                row["match"].update(level="visual", reason="Near-identical package image, GTIN unconfirmed")


def research(item: Input, *, discover=True, max_pages=4):
    db.init()
    data = asdict(item)
    data.pop("thumbnail")
    run = {"id": uuid.uuid4().hex, "started": now(), "input": data,
           "sources": [], "observations": []}
    target = {"query": item.query, "gtin": item.gtin}
    leads, seen = [], set()

    def absorb(batch):
        offset = len(run["sources"])
        run["sources"].extend(batch.sources)
        for row in batch.rows:
            row["source_index"] += offset
            run["observations"].append(row)
        leads.extend(batch.leads)

    if item.url:
        batch = listing(item.url, "Input URL")
        absorb(batch)
        seen.update([item.url, batch.sources[0]["final_url"]])
        if batch.rows:
            primary = batch.rows[0]["fields"]
            for key in ("gtin", "brand", "model"):
                if primary.get(key) and all(r["fields"].get(key) == primary[key] for r in batch.rows):
                    target[key] = primary[key]
            target["query"] = query_from(" ".join(str(primary.get(k, "")) for k in ("brand", "name")))
        else:
            discover = False

    if target["gtin"] and (discover or not item.url):
        code = target["gtin"]
        jobs = [(kind, partial(open_facts, "", code, kind)) for kind in ("Food", "Beauty")]
        if not item.url:
            jobs.extend(("Local GTIN index", partial(listing, url, "Local GTIN index")) for url in local_links(code))
        for batch in run_jobs(jobs):
            absorb(batch)
            for row in batch.rows:
                f = row["fields"]
                if f.get("gtin", "").zfill(14) == code.zfill(14) and not target["query"]:
                    target["query"] = query_from(" ".join(str(f.get(k, "")) for k in ("brand", "name", "variant")))
                seen.add(batch.sources[0]["final_url"])
    query = target["query"] or target["gtin"]
    if discover and query:
        jobs = [(key, partial(call, query)) for key, call in SEARCH_PROVIDERS.items()]
        if target["query"]:
            categories = groups(query)
            if not target["gtin"]:
                for kind, category in (("Food", "grocery"), ("Beauty", "beauty")):
                    if not categories or category in categories:
                        jobs.append((kind, partial(open_facts, query, "", kind)))
            jobs.extend((host, partial(sitemap, query, host)) for host in directory(query))
        for batch in run_jobs(jobs):
            absorb(batch)
        # Prefer host diversity before considering second results from a site.
        first, rest, hosts = [], [], set()
        for score, url, provider in sorted(leads, reverse=True):
            if url in seen:
                continue
            host = urlsplit(url).hostname
            (rest if host in hosts else first).append((provider, partial(listing, url, provider)))
            hosts.add(host)
            seen.add(url)
        # Don't have two simultaneous page fetches race a challenge on the same host.
        for batch in run_jobs(first[:max_pages]):
            absorb(batch)
        for provider, job in rest[:max(0, max_pages-len(first))]:
            absorb(run_jobs([(provider, job)])[0])

    for row in run["observations"]:
        source = run["sources"][row["source_index"]]
        if source["provider"] == "Input URL":
            row["match"] = {"level": "direct", "reason": "Offer on supplied page", "score": None}
        else:
            row["match"] = match(target, row["fields"])
    if item.thumbnail and not item.gtin:
        compare_photos(item.thumbnail, run)
    rank = {"direct": 6, "exact": 5, "visual": 4, "model": 3, "likely": 2, "unverified": 1, "conflict": 0}
    run["observations"].sort(key=lambda r: (rank[r["match"]["level"]], r["match"]["score"] or 0), reverse=True)
    if run["observations"]:
        run["status"] = run["observations"][0]["match"]["level"]
    else:
        states = {s["status"] for s in run["sources"] if s["status"] != "unconfigured"}
        run["status"] = ("blocked" if "blocked" in states else "error" if states & {"error", "parse_error"}
                         else "no_results")
    run["finished"] = now()
    db.save(run)
    return run
