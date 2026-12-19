"""Conservative identity matching. Text-only similarity is never an exact identity."""

import re

from rapidfuzz import fuzz


def words(s):
    return " ".join(re.findall(r"[^\W_]+", str(s).casefold()))


def compact(s):
    return words(s).replace(" ", "")


def variants(s):
    s = str(s).lower().replace("gray", "grey")
    result = {}
    for n, unit in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(kg|g|gm|ml|l|gb|tb|mg|mah|pcs|pack|w)\b", s):
        kind, factor = {"kg": ("g", 1000), "gm": ("g", 1), "mg": ("g", .001),
                        "l": ("ml", 1000), "tb": ("gb", 1024)}.get(unit, (unit, 1))
        result.setdefault(kind, set()).add(round(float(n) * factor, 4))
    for count in re.findall(r"\b(?:pack|box|set)\s+of\s+(\d+)(?![\d.]|\s*(?:g|kg|ml|l|mg)\b)", s):
        result.setdefault("pack", set()).add(int(count))
    for count in re.findall(r"\b(\d+)\s*[x×]\s*\d+\s*(?:g|kg|ml|l)\b", s):
        result.setdefault("pack", set()).add(int(count))
    colors = set(words(s).split()) & set("black white red green blue grey pink orange purple yellow gold silver brown".split())
    if colors:
        result["color"] = colors
    return result


def similarity(query, title):
    a, b = words(query), words(title)
    if not a or not b:
        return 0
    tokens = set(a.split())
    overlap = len(tokens & set(b.split())) / len(tokens)
    return round(0.45 * fuzz.token_set_ratio(a, b) + 35 * overlap + 0.2 * fuzz.token_sort_ratio(a, b), 1)


def match(target, fields):
    def result(level, reason, score):
        return {"level": level, "reason": reason, "score": score}

    query = target.get("query", "")
    title = " ".join(str(fields.get(k, "")) for k in ("name", "brand", "variant", "color", "model", "mpn"))
    code, other = target.get("gtin"), fields.get("gtin")
    if code and other and code.zfill(14) != other.zfill(14):
        return result("conflict", "Different GTIN", 0)
    asked, found = variants(query), variants(title)
    for k in asked.keys() & found.keys():
        if not asked[k].issubset(found[k]):
            return result("conflict", f"Different variant ({k})", 0)
        if asked[k] != found[k] and not (code and other):
            return result("unverified", f"Multiple possible variants ({k})", 55)
    if target.get("model") and fields.get("model") and compact(target["model"]) != compact(fields["model"]):
        return result("conflict", "Different model", 0)
    if code and other:
        return result("exact", "Same validated GTIN", 100)
    model_words = set(words(fields.get("model", "")).split())
    if model_words:
        request_words = set(words(query).split())
        ids = {w for w in model_words if any(c.isdigit() for c in w)}
        wanted_ids = {w for w in request_words if any(c.isdigit() for c in w)}
        if ids and wanted_ids and not ids.intersection(wanted_ids) and (model_words - ids) & request_words:
            return result("conflict", "Different numbered model", 0)
        if ids & wanted_ids and (model_words - ids) & request_words:
            modifiers = {"pro", "plus", "max", "mini", "ultra", "lite"}
            if (request_words & modifiers) != (model_words & modifiers):
                return result("conflict", "Different model edition", 0)
    score = similarity(query, title)
    requested = words(query)
    model = fields.get("model") or fields.get("mpn")
    model_hit = model and len(compact(model)) >= 4 and re.search(r"\d", str(model)) and (
        " " + words(model) + " " in " " + requested + " " or
        compact(model) == compact(target.get("model", "")))
    if target.get("brand") and fields.get("brand") and compact(target["brand"]) != compact(fields["brand"]):
        return result("conflict", "Different brand", 0)
    if code and not other and not query:
        return result("unverified", "No source GTIN", 0)
    if any(k not in found for k in asked):
        return result("unverified", "Requested variant missing", min(score, 55))
    if model_hit:
        return result("model", "Matching model number, GTIN unconfirmed", max(score, 91))
    if score >= 65:
        return result("likely", "Similar title and compatible attributes", score)
    return result("unverified", "Insufficient matching evidence", score)
