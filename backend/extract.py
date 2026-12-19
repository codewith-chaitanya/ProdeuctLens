"""Extract only product-scoped data. Keep each offer and variant independent."""

import html
import json
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .inputs import valid_gtin
from .net import normalize


def many(value):
    return value if isinstance(value, list) else ([] if value is None else [value])


def clean(value):
    if isinstance(value, dict):
        value = value.get("name") or value.get("value") or value.get("@value")
    if not isinstance(value, (int, float, str)):
        return ""
    text = html.unescape(str(value)[:12000])
    if re.search(r"</?[a-zA-Z][^>]*>", text):
        text = BeautifulSoup(text, "html.parser").get_text(" ")
    return " ".join(text.split())[:4000]


def images(values, base):
    result = []
    for val in many(values)[:24]:
        if isinstance(val, dict):
            val = val.get("url") or val.get("contentUrl")
        if not isinstance(val, str) or not val:
            continue
        try:
            url = normalize(urljoin(base, val))
            if re.search(r"/(?:null|undefined)$|\.(?:html?|mp4|webm)$", urlsplit(url).path, re.I):
                continue
            if url not in result:
                result.append(url)
        except (UnicodeError, ValueError):
            continue
    return result


def put(row, key, value, where):
    if value and key not in row["fields"]:
        row["fields"][key] = value
        row["evidence"][key] = where


def price(value):
    text = clean(value).replace(",", "").removeprefix("₹").strip()
    if re.fullmatch(r"\d{1,10}(?:\.\d{1,4})?", text):
        try:
            return str(Decimal(text))
        except InvalidOperation:
            pass
    return ""


def facts(product, path, base):
    row = {"fields": {}, "evidence": {}}
    for dest, keys in {
        "name": ("product_name_en", "product_name", "generic_name"),
        "brand": ("brands",), "variant": ("quantity",), "description": ("generic_name_en", "generic_name"),
        "ingredients": ("ingredients_text_en", "ingredients_text"), "claims": ("labels",),
    }.items():
        for key in keys:
            value = clean(product.get(key))
            put(row, dest, [value] if value and dest == "claims" else value, f"{path}.{key}")
    code = str(product.get("code", ""))
    if valid_gtin(code):
        put(row, "gtin", code, f"{path}.code")
    put(row, "images", images([product.get("image_front_url"), product.get("image_url"),
                                product.get("image_ingredients_url")], base), f"{path}.image_*_url")
    specs = {k: clean(product.get(k)) for k in ("categories", "packaging", "countries", "serving_size")
             if clean(product.get(k))}
    put(row, "specifications", specs, path)
    nutriments = product.get("nutriments")
    if isinstance(nutriments, dict) and product.get("nutrition_data_per") in ("100g", "100ml"):
        basis = product["nutrition_data_per"]
        grams = nutriments.get("sugars_100g")
        if isinstance(grams, (int, float)) and 0 <= grams <= 100:
            put(row, "sugars_" + basis, f"{grams} g", path + ".nutriments.sugars_100g / nutrition_data_per")
    put(row, "allergens", clean(product.get("allergens")), path + ".allergens")
    put(row, "may_contain", clean(product.get("traces")), path + ".traces")
    return row


def nodes(value, path, depth=0):
    if depth > 8:
        return
    if isinstance(value, list):
        for i, item in enumerate(value[:30]):
            yield from nodes(item, f"{path}[{i}]", depth + 1)
    elif isinstance(value, dict):
        types = [str(v).split("/")[-1].lower() for v in many(value.get("@type"))]
        if "productgroup" in types and value.get("hasVariant"):
            for i, variant in enumerate(many(value["hasVariant"])[:24]):
                if isinstance(variant, dict):
                    yield variant, f"{path}.hasVariant[{i}]", (value, path)
        elif "product" in types or "individualproduct" in types:
            yield value, path, None
        else:
            for key in ("@graph", "mainEntity"):
                if key in value:
                    yield from nodes(value[key], f"{path}.{key}", depth + 1)


def embedded(raw, marker):
    tail = raw.partition(marker)[2].lstrip()
    if tail:
        try:
            return json.JSONDecoder().raw_decode(tail)[0]
        except (ValueError, RecursionError):
            pass
    return None


def supplement(soup, raw, host, product):
    extra = {"fields": {}, "evidence": {}}
    specs = {}
    for el in soup.select("table tr, li.specifications-list, dl dt")[:100]:
        if el.name == "dt":
            pair = [el, el.find_next_sibling("dd")]
        else:
            pair = el.find_all(["td", "th", "span"], recursive=False)
        if len(pair) != 2 or not all(pair):
            continue
        key, val = [" ".join(x.stripped_strings) for x in pair]
        if 0 < len(key) < 70 and val and "See More" not in val and len(val) <= 400:
            specs.setdefault(key, val)
            if key.lower() in ("ingredients", "full ingredients", "ingredient list"):
                put(extra, "ingredients", val, f"HTML row {key}")
            if key.lower() in ("model", "model number", "model name"):
                put(extra, "model", val, f"HTML row {key}")
    put(extra, "specifications", specs, "HTML table, specifications list or definition list")
    offers = many(product.get("offers"))
    if len(offers) == 1 and isinstance(offers[0], dict) and offers[0].get("priceCurrency") == "INR":
        amount = price(offers[0].get("price"))
        visible = " ".join(soup.stripped_strings)
        pairs = re.findall(r"₹\s*([\d,.]+)\s+MRP\s*:?\s*₹\s*([\d,.]+)(?:\s*(?:\(Inclusive of all taxes\))?\s*(\d+(?:\.\d+)?)%\s*OFF)?", visible, re.I)
        supported = {(price(mrp), off) for sale, mrp, off in pairs if price(sale) and amount
                     and Decimal(price(sale)) == Decimal(amount) and price(mrp)}
        if len(supported) == 1:
            mrp, off = supported.pop()
            put(extra, "mrp", mrp, "Visible MRP beside matching INR offer")
            put(extra, "discount_percent", off, "Visible % OFF adjacent to matching MRP")
    for selector in ('[itemprop="ingredients"]', "#ingredients", ".ingredient-list", ".ingredients-list"):
        tag = soup.select_one(selector)
        if tag:
            put(extra, "ingredients", clean(tag.get("content") or tag.get_text(" ")), selector)
    for heading in soup.find_all(["h2", "h3", "h4", "strong", "summary"], limit=120):
        if heading.get_text(strip=True).lower().rstrip(":") in {"ingredients", "full ingredients", "ingredients list"}:
            tag = heading.find_next_sibling(["p", "div", "ul"])
            if tag:
                put(extra, "ingredients", clean(tag.get_text(" ")), "HTML Ingredients heading + sibling")
    if host == "www.reliancedigital.in":
        state = embedded(raw, '"productDetailsPage":')
        core = state.get("product") if isinstance(state, dict) else None
        if isinstance(core, dict) and core.get("uid") and str(core["uid"]) == str(product.get("productID")):
            attrs = core.get("attributes") or {}
            loc = "productDetailsPage.product."
            code = str(attrs.get("ean", ""))
            if valid_gtin(code):
                put(extra, "gtin", code, loc + "attributes.ean")
            put(extra, "model", clean(attrs.get("model")), loc + "attributes.model")
            put(extra, "mpn", clean(attrs.get("manufacturer-part-number")), loc + "attributes.manufacturer-part-number")
            put(extra, "claims", [clean(v) for v in many(core.get("highlights")) if clean(v)][:18],
                loc + "highlights")
    if host == "thewholetruthfoods.com":
        # Read serialized Next.js JSON as data. Never execute remote script.
        for script in soup.find_all("script"):
            payload = embedded(script.get_text(), "self.__next_f.push(")
            if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], str):
                continue
            sections = embedded(payload[1], '"whats_inside_details":')
            for section in many(sections):
                if isinstance(section, dict) and str(section.get("title")).lower() == "ingredients":
                    items = [{"name": clean(v.get("key")), "value": clean(v.get("value"))}
                             for v in many(section.get("details")) if isinstance(v, dict) and v.get("key")]
                    put(extra, "ingredients", items, "whats_inside_details[Ingredients].details")
    return extra


def build_row(product, path, parent, offer, opath, base, extra, meta, multi):
    row = {"fields": {}, "evidence": {}}
    sources = [(offer, opath), (product, path)]
    if parent:
        sources.append(parent)
    for obj, loc in sources:
        for dest, keys in {"name": ["name"], "brand": ["brand"], "description": ["description"],
                           "sku": ["sku"], "model": ["model"], "mpn": ["mpn"],
                           "ingredients": ["ingredients", "recipeIngredient"], "color": ["color"],
                           "variant": ["size"], "availability": ["availability"],
                           "valid_until": ["priceValidUntil"]}.items():
            if obj is offer and dest == "name":
                continue
            if obj is product and multi and dest == "sku":
                continue
            if parent and obj is parent[0] and dest in ("sku", "model", "mpn", "variant", "color"):
                continue
            for key in keys:
                values = [clean(v) for v in many(obj.get(key)) if clean(v)]
                if values:
                    put(row, dest, values[0] if len(values) == 1 else values, f"{loc}.{key}")
        if obj is offer or (obj is product and not multi):
            for key in ("gtin", "gtin13", "gtin14", "gtin12", "gtin8"):
                code = clean(obj.get(key))
                if valid_gtin(code):
                    put(row, "gtin", code, f"{loc}.{key}")
        put(row, "images", images(obj.get("image"), base), loc + ".image")
        if obj is offer:
            put(row, "variant", clean(obj.get("name")), loc + ".name")
        for key in ("price", "lowPrice", "highPrice"):
            if obj is offer or (obj is product and not multi):
                put(row, key, price(obj.get(key)), f"{loc}.{key}")
        put(row, "currency", clean(obj.get("priceCurrency")), loc + ".priceCurrency")
    specs = {}
    if not multi:
        put(row, "product_id", clean(product.get("productID") or product.get("productId")), path + ".productID")
    for key in ("weight", "width", "height", "depth", "material", "color", "size", "category"):
        values = [clean(v) for v in many(product.get(key)) if clean(v)]
        if values:
            specs[key] = ", ".join(values)
    for prop in many(product.get("additionalProperty"))[:80]:
        if isinstance(prop, dict):
            name = clean(prop.get("name") or prop.get("propertyID"))
            val = clean(prop.get("value"))
            if name and val:
                specs[name] = val
    specs.update(extra["fields"].get("specifications", {}))
    put(row, "specifications", specs, path + " + HTML specifications rows")
    for key, value in extra["fields"].items():
        if not multi or key not in ("gtin", "model", "mpn", "sku"):
            put(row, key, value, extra["evidence"][key])
    put(row, "images", images(meta.get("og:image"), base), "meta og:image")
    put(row, "description", meta.get("og:description"), "meta og:description")
    if not offer and not multi:
        put(row, "price", price(meta.get("product:price:amount")), "meta product:price:amount")
        put(row, "currency", meta.get("product:price:currency"), "meta product:price:currency")
    desc = row["fields"].get("description", "")
    if isinstance(desc, str):
        claims = [s.strip() for s in re.split(r"(?<=[.!?])\s+", desc) if re.search(
            r"\b(no added|without|free of|clinically|proven|natural|organic|vegan|waterproof|up to|warranty)\b|"
            r"\b\w+-free\b|\b100%", s, re.I)]
        if claims:
            put(row, "claims", claims[:10], row["evidence"]["description"] + " (source statements)")
    return row


def extract(page):
    if page.status != "ok" or "html" not in page.content_type:
        return []
    raw = page.body.decode("utf-8", "replace")
    soup = BeautifulSoup(raw, "html.parser")
    meta = {str(t.get("property") or t.get("name")).lower(): clean(t["content"])
            for t in soup.select("meta[content]")}
    products = []
    for i, tag in enumerate(soup.select('script[type="application/ld+json"]')[:40]):
        try:
            products.extend(nodes(json.loads(tag.get_text()), f"JSON-LD[{i}]"))
        except (ValueError, RecursionError):
            continue
    if not products and ("product" in meta.get("og:type", "").lower() or meta.get("product:price:amount")
                         or soup.select_one('[itemtype$="/Product"]')):
        fields = {}
        for tag in soup.select("[itemprop]")[:150]:
            fields.setdefault(tag["itemprop"], tag.get("content") or tag.get("src") or tag.get_text(" ", strip=True))
        fields.setdefault("name", meta.get("og:title"))
        products = [(fields, "HTML microdata / Open Graph", None)]
    result = []
    for prod, path, parent in products[:24]:
        extra = supplement(soup, raw, urlsplit(page.final_url).hostname, prod) if len(products) == 1 else {
            "fields": {}, "evidence": {}}
        offers = [o for o in many(prod.get("offers")) if isinstance(o, dict)] or [{}]
        for j, offer in enumerate(offers[:24]):
            row = build_row(prod, path, parent, offer, f"{path}.offers[{j}]", page.final_url, extra,
                            meta if len(products) == 1 else {}, len(offers) > 1)
            if row["fields"].get("name"):
                result.append(row)
            if len(result) >= 40:
                return result
    return result
