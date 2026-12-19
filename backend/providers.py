"""Search adapters return leads, never product facts from snippets."""

import html
import json
import os
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

from . import db
from .extract import facts
from .match import similarity, words
from .net import Page, normalize, transport


@dataclass
class Batch:
    sources: list = field(default_factory=list)
    leads: list = field(default_factory=list)
    rows: list = field(default_factory=list)

    def record(self, page, provider, role, cached=False):
        entry = dict(page.metadata(), provider=provider, role=role, cached=cached)
        self.sources.append(entry)
        return entry

    def lead(self, url, score, provider):
        try:
            self.leads.append((score, normalize(url), provider))
        except (ValueError, UnicodeError):
            pass


def failure(provider, msg, status="error", role="search"):
    batch = Batch()
    batch.record(Page("", "", status, detail=msg), provider, role)
    return batch


def web_search(query, provider):
    batch = Batch()
    searx = provider == "SearXNG"
    if searx:
        root = os.getenv("SEARXNG_URL", "").rstrip("/")
        if not root:
            return failure(provider, "SEARXNG_URL not configured", "unconfigured")
        u = urlsplit(root)
        if u.query or u.fragment or u.path or (u.scheme != "https" and u.hostname != "127.0.0.1"):
            return failure(provider, "Use an HTTPS origin or explicit http://127.0.0.1:port")
        url = root + "/search?" + urlencode({"q": query + " India buy official", "format": "json",
                                             "language": "en-IN", "safesearch": 1})
    else:
        url = "https://html.duckduckgo.com/html/?" + urlencode({"q": query + " India product", "kl": "in-en"})
    page = transport.get(url, mode="searx" if searx else "web", delay=3)
    src = batch.record(page, provider, "search")
    if page.status != "ok":
        return batch
    links = []
    if searx:
        try:
            data = json.loads(page.body)
            links = [(r["url"], r.get("title", "")) for r in data["results"][:20] if isinstance(r, dict) and r.get("url")]
        except (ValueError, KeyError, TypeError, RecursionError):
            src.update(status="parse_error", detail="Expected a SearXNG JSON response")
            return batch
    else:
        soup = BeautifulSoup(page.body.decode("utf8", "replace"), "html.parser")
        for el in soup.select("a.result__a[href]")[:20]:
            href = urljoin(page.final_url, el["href"])
            dest = parse_qs(urlsplit(href).query).get("uddg", [href])[0]
            links.append((dest, el.get_text(" ", strip=True)))
    for url, title in links:
        score = similarity(query, title)
        if score >= 42:
            batch.lead(url, score, provider)
    if not batch.leads:
        src.update(status="no_results", detail="No relevant product links")
    return batch


FACT_FIELDS = ("code,product_name,product_name_en,generic_name,generic_name_en,brands,quantity,"
               "ingredients_text,ingredients_text_en,labels,image_url,image_front_url,image_ingredients_url,"
               "categories,packaging,countries,serving_size,allergens,traces,nutrition_data_per,nutriments")


def open_facts(query, code, kind):
    provider = f"Open {kind} Facts"
    root = "https://world.open" + kind.lower() + "facts.org"
    if code:
        url = root + "/api/v3.6/product/" + code + "?" + urlencode({"fields": FACT_FIELDS})
    else:
        url = root + "/cgi/search.pl?" + urlencode({
            "action": "process", "search_terms": query, "json": 1, "page_size": 5, "fields": FACT_FIELDS,
        })
    page = transport.get(url, mode="api", delay=4.2 if code else 6.2)
    batch = Batch()
    src = batch.record(page, provider, "barcode" if code else "catalog")
    if page.status != "ok":
        return batch
    try:
        data = json.loads(page.body)
        if not isinstance(data, dict) or not ({"product", "products", "status", "result"} & data.keys()):
            raise ValueError
        products = [data.get("product")] if code else data.get("products", [])
        for i, p in enumerate(products[:5]):
            if not isinstance(p, dict):
                continue
            row = facts(p, "product" if code else f"products[{i}]", page.final_url)
            if row["fields"].get("name"):
                batch.rows.append(dict(row, source_index=0))
        if not batch.rows:
            src.update(status="no_results", detail="No named product returned")
    except (ValueError, TypeError, RecursionError):
        src.update(status="parse_error", detail="Expected Open Facts product JSON")
    return batch


# Directory of public sites, never a list of products or prepared search results.
# The retailer indexes are bounded samples. General web search can find other domains.
SITES = {
    "www.reliancedigital.in": ("retailer", "electronics", ""),
    "www.headphonezone.in": ("retailer", "audio", ""),
    "www.bigbasket.com": ("retailer", "grocery beauty", ""),
    "www.decathlon.in": ("brand_store", "sports", "decathlon"),
    "www.boat-lifestyle.com": ("brand_store", "electronics audio", "boat"),
    "urbnworld.com": ("brand_store", "electronics", "urbn"),
    "thewholetruthfoods.com": ("brand_store", "grocery", "whole truth"),
    "beminimalist.co": ("brand_store", "beauty", "minimalist"),
    "himalayawellness.in": ("brand_store", "beauty", "himalaya"),
    "www.sugarcosmetics.com": ("brand_store", "beauty", "sugar cosmetics"),
}
GROUPS = {
    "electronics": "phone mobile charger smartphone laptop television fridge refrigerator watch smartwatch tablet cable camera wifi samsung electronics led battery washing powerbank blender mixer juicer appliance microwave",
    "audio": "headphone headphones earphones earphone headset audio bluetooth earbuds speaker wireless earbud earphones soundbar",
    "grocery": "food chocolate protein whey nuts oats butter coffee cocoa biscuit biscuits rice oil tea juice bars muesli peanut cereal milk bread snack spread chips paste drink cookies",
    "beauty": "beauty face cream serum lotion shampoo conditioner soap skin wash sunscreen hair lipstick moisturiser moisturizer cleanser toothpaste toner perfume kajal care",
    "sports": "sports sporting fitness hiking running bicycle gym trekking cycling football swimming training shoes bag shirt backpack jacket camping yoga socks cricket",
}


def groups(query):
    text = words(query)
    categories = {k for k, terms in GROUPS.items() if set(text.split()) & set(terms.split())}
    for _, group, brand in SITES.values():
        if brand and f" {brand} " in f" {text} ":
            categories.update(group.split())
    if "audio" in categories:
        categories.add("electronics")
    return categories


def directory(query):
    categories = groups(query)
    text = " " + words(query) + " "
    for host, (role, group, brand) in SITES.items():
        branded = brand and f" {brand} " in text
        if branded or (role == "retailer" and (not categories or categories.intersection(group.split()))):
            yield host
        elif host in ("thewholetruthfoods.com", "www.decathlon.in") and group in categories:
            yield host


def site_role(url):
    host = urlsplit(url).hostname
    return SITES.get(host, ("listing", "", ""))[0]


def sitemap(query, host):
    batch = Batch()
    provider = "Sitemap " + host
    url = "https://" + host + "/sitemap.xml"
    for _ in range(2):
        cache = db.read_map(url)
        if cache:
            page = Page(**cache[0], body=cache[1])
        else:
            page = transport.get(url, limit=13_000_000)
        src = batch.record(page, provider, "sitemap", bool(cache))
        if page.status != "ok":
            return batch
        raw = page.body.decode("utf-8", "replace")
        if urlsplit(page.final_url).hostname != host or not re.search(r"<(?:urlset|sitemapindex)\b", raw):
            src.update(status="parse_error", detail="Unexpected sitemap response or host")
            return batch
        if not cache:
            db.save_map(page)
        # Parse only literal <loc> elements, never image:loc, XML entities or external DTDs.
        locs = [html.unescape(m.strip()) for m in re.findall(r"<loc>\s*([^<]{1,3000})</loc>", raw)[:50000]]
        locs = [loc for loc in locs if loc.startswith("https://" + host + "/")]
        if "<sitemapindex" in raw:
            child = next((loc for loc in locs if "product" in loc and ".xml" in loc), None)
            if not child:
                src.update(status="no_results", detail="No product sitemap")
                return batch
            url = child
            continue
        wanted = set(words(query).split())
        brand = SITES[host][2]
        for link in locs:
            if not re.search(r"/(?:products?|pd|p)/", link):
                continue
            slug = unquote(urlsplit(link).path.strip("/").split("/")[-1])
            title = brand + " " + slug
            common = wanted & set(words(title).split())
            if len(common) < min(2, len(wanted)):
                continue
            score = similarity(query, title)
            # Reward discriminating model tokens over short subset matches.
            numbers = {t for t in wanted if any(c.isdigit() for c in t)}
            if numbers:
                hit = numbers.intersection(common)
                score += 10 * len(hit) / len(numbers)
                if not hit and any(t.isdigit() for t in words(slug).split()):
                    score -= 18
            score += 15 * len(common) / len(wanted)
            if (wanted & {"pro", "plus", "max", "mini", "ultra", "lite"}) - common:
                score -= 12
            if score >= 51:
                batch.lead(link, score, provider)
        batch.leads.sort(reverse=True)
        batch.leads = batch.leads[:4]
        src["detail"] = f"{len(locs)} sitemap entries, {len(batch.leads)} shortlisted"
        if not batch.leads:
            src["status"] = "no_results"
        return batch
    src.update(status="no_results", detail="Sitemap depth limit")
    return batch


def duckduckgo(query):
    return web_search(query, "DuckDuckGo")


def searxng(query):
    return web_search(query, "SearXNG")


# Other adapters can implement (query: str) -> Batch and register here.
SEARCH_PROVIDERS = {"duckduckgo": duckduckgo, "searxng": searxng}
