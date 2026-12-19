"""Rules inspect attributed statements. A missing field is never evidence of falsity."""

import re
from decimal import Decimal

from .match import words

ALLERGENS = {
    "peanut": r"peanuts?|groundnuts?", "tree nut": r"almonds?|walnuts?|pistachios?|cashews?|hazelnuts?",
    "milk": r"milk|whey|casein|milk powder", "egg": r"eggs?|egg yolk|egg white",
    "soy": r"soy|soya|soybeans?", "gluten cereal": r"wheat|barley|rye|oats?|spelt",
    "fish": r"fish", "crustacean": r"shrimp|prawns?|crab|lobster",
}
FRAGRANCE = r"parfum|fragrance|perfume"
ADDED = r"sugar|sucrose|honey|molasses|glucose syrup|corn syrup|cane sugar|jaggery"


def text_of(value):
    if isinstance(value, list):
        return ", ".join(str(v.get("name", "")) if isinstance(v, dict) else str(v) for v in value)
    return str(value or "")


def ingredient_list(fields):
    value = text_of(fields.get("ingredients"))
    return re.split(r"\b(?:may contain|made in a facility|traces of)\b", value, flags=re.I)[0]


def contains(value, pattern):
    for m in re.finditer(r"\b(?:" + pattern + r")\b", value, re.I):
        before = value[:m.start()].casefold()
        after = value[m.end():].casefold()
        if re.search(r"\b(?:no|no added|without|free from|free of|may contain|traces of)\s*$", before):
            continue
        if re.match(r"[\s-]*free\b", after):
            continue
        if m.group().casefold() == "milk" and re.search(r"(?:coconut|soy|oat|almond|rice)\s+$", before):
            continue
        return m.group()
    return ""


def avoidance(item, term):
    f = item.fields
    aliases = {**ALLERGENS, "fragrance": FRAGRANCE, "parfum": FRAGRANCE,
               "groundnut": ALLERGENS["peanut"], "gluten": ALLERGENS["gluten cereal"]}
    key = words(term)
    pattern = aliases.get(key, re.escape(term.strip()))
    for k, text in (("ingredients", ingredient_list(f)), ("allergens", text_of(f.get("allergens"))),
                    ("may_contain", text_of(f.get("may_contain")))):
        if contains(text, pattern):
            return k
    tail = re.split(r"\b(?:may contain|traces of)\b", text_of(f.get("ingredients")), maxsplit=1, flags=re.I)
    return "trace_text" if len(tail) > 1 and contains(tail[1], pattern) else None


def field(item, key):
    key = words(key)
    for k in item.fields:
        if key == words(k) and k not in ("ingredients", "claims", "specifications"):
            return k, text_of(item.fields[k])
    aliases = {"consumer care": {"customer care phone", "customer care email", "consumer care details"},
               "manufacturer": {"name and address of manufacturer", "name and address of manufacture"},
               "warranty": {"manufacturer warranty", "warranty period"}}
    for k, v in item.fields.get("specifications", {}).items():
        if words(k) == key or words(k) in aliases.get(key, set()):
            return "specifications", text_of(v)
    return "", ""


def inspect_product(report, items):
    primary = items[0]
    group, family = primary.group
    c = report.cite
    report.add("identity", "observed", f"Selected {primary.label}. {len(items)} record(s) apply to this selection.",
               [c(primary), "scope"])
    checks = [("mrp", "MRP", "pack"), ("manufacturer", "responsible business", "pack"),
              ("consumer care", "consumer contact", "pack")]
    if not any(i.fields.get("variant") or field(i, "net quantity")[1] for i in items):
        checks.append(("net quantity", "net quantity", "pack"))
    if group in ("food", "beauty"):
        checks += [("ingredients", "ingredient list", group), ("expiry", "expiry or use-by evidence", group)]
    if group == "food":
        checks += [("allergens", "separate allergen declaration", "allergen")]
    if group == "beauty":
        checks += [("batch", "batch identification", "beauty")]
    if family in ("power bank", "power adaptor"):
        checks += [("bis", "BIS registration for the applicable model", "power")]
        for i in items:
            key, value = field(i, "BIS Certified")
            if value:
                report.add("claim", "unverified", f"The listing says BIS Certified = {value}. This does not verify the model in the BIS register.",
                           [c(i,key),report.kb("power")])
    for key, label, rule in checks:
        if not any(field(i, key)[1] or i.fields.get(key) for i in items):
            report.data["missing"].append({"field": key, "description": label, "citations": ["scope", report.kb(rule)]})
    if report.data["missing"]:
        report.add("information", "missing", "Check the package for " +
                   ", ".join(m["description"] for m in report.data["missing"]) +
                   ". The collected records do not establish whether these declarations appear on the package.",
                   ["scope"] + [m["citations"][1] for m in report.data["missing"]])
    if group == "general":
        report.add("category", "unknown", "Category-specific requirements could not be selected.", ["scope"])
    for item in items:
        fields = item.fields
        if fields.get("ingredients"):
            text = ingredient_list(fields)
            if group == "food":
                hits = [f"{name} ({hit})" for name, pattern in ALLERGENS.items() if (hit := contains(text, pattern))]
                if hits:
                    report.add("ingredients", "review", "Ingredient terms to check for allergies include " +
                               ", ".join(hits) + ". Confirm on the current pack.", [c(item,"ingredients"),report.kb("allergen")])
            if group == "beauty" and (hit := contains(text, FRAGRANCE)):
                report.add("ingredients", "review", f"The ingredient list includes {hit}. Check personal fragrance sensitivity.",
                           [c(item, "ingredients"), report.kb("fragrance")])
            report.add("ingredients", "observed", "Listed ingredients begin with " + text[:180].rstrip() +
                       ("…" if len(text) > 180 else "."), [c(item, "ingredients")])
        for key in ("warning", "may_contain", "allergens"):
            if fields.get(key):
                report.add("safety", "review", f"Source {key.replace('_', ' ')} declaration — {text_of(fields[key])[:320]}",
                           [c(item, key)])
        if fields.get("specifications"):
            spec = fields["specifications"]
            selected = [f"{k} = {v}" for k, v in spec.items()
                        if not re.search("address|email|customer|contact|phone number|item_group_id", k, re.I)][:6]
            if selected:
                report.add("specifications", "observed", " · ".join(selected), [c(item,"specifications")])
    warranties = [(i, field(i, "warranty")) for i in items if field(i, "warranty")[1]]
    if warranties:
        for item, (key, value) in warranties:
            report.add("reliability", "limited", "Listed warranty — " + value[:240] +
                       ". Warranty duration alone cannot establish failure rates.", [c(item, key)])
    else:
        report.add("reliability", "unknown", "The records establish neither a warranty term nor measured failure rates.", ["scope"])
    report.add("safety", "unknown", "These records do not establish overall safety or rule out recalls.", ["scope"])
    # Compare only the same normalized specification names on matched observations.
    specs = {}
    for item in items:
        for key, value in item.fields.get("specifications", {}).items():
            if re.search(r"address|contact|email|seller|importer|price|item code|packer|manufacture", key, re.I):
                continue
            k = words(key)
            if k in specs and words(value) != words(specs[k][1]):
                old, previous = specs[k]
                report.add("specifications", "discrepancy", f"Sources differ on {key} — {previous} versus {value}. Check units and revision.",
                           [c(old, "specifications"), c(item, "specifications")])
            specs[k] = item, value
    for term in report.preferences.avoid:
        observed = False
        for item in items:
            key = avoidance(item, term)
            if key:
                trace = key in ("trace_text", "may_contain")
                actual = "ingredients" if key == "trace_text" else key
                report.add("suitability", "trace" if trace else "avoid" if item.trusted else "review_input",
                           f"Your exclusion “{term}” matches " + ("a possible trace declaration." if trace else "a listed ingredient or allergen."),
                           ["profile", c(item, actual)])
                observed = True
        if not observed:
            report.add("suitability", "unknown", f"Absence of “{term}” is unconfirmed. Check the label and cross-contact warning.",
                       ["scope", "profile"])
    for k, required in report.preferences.required_specs.items():
        known = False
        for item in items:
            source, value = field(item, k)
            if not value:
                continue
            known = True
            same = value.strip().casefold() == required.strip().casefold()
            report.add("suitability", "matched" if same else "mismatch" if item.trusted else "review_input",
                       f"You requested {k} = {required}. The record lists {value}.", [c(item, source), "profile"])
        if not known:
            report.add("suitability", "unknown", f"Requested {k} = {required} could not be checked.", ["scope", "profile"])


def inspect_claims(report, items):
    group = items[0].group[0]
    c = report.cite
    seen = set()
    for owner in items:
        for claim in owner.fields.get("claims", [])[:20]:
            claim = str(claim)
            if claim in seen or not claim.strip():
                continue
            seen.add(claim)
            refs = [c(owner, "claims")]
            outcomes = []
            wording = re.sub(r"[_-]+", " ", claim)
            if group == "food" and re.search(r"\b(?:no added sugars?|without added sugars?|no sugars? added)\b", wording, re.I):
                refs.append(report.kb("added"))
                for other in items:
                    text = ingredient_list(other.fields)
                    if text:
                        refs.append(c(other, "ingredients"))
                    if hit := contains(text, ADDED):
                        outcomes.append(("contradicted", f"The ingredients explicitly list {hit}."))
                    elif re.search(r"\b(?:date powder|dates?|fruit paste|juice concentrate)\b", text, re.I):
                        outcomes.append(("needs_context", "The sweetening role of fruit ingredients is unclear. Check formulation and processing."))
            elif group == "food" and re.search(r"\b(?:sugar[- ]free|zero sugars?)\b", claim, re.I):
                refs.append(report.kb("sugars"))
                for other in items:
                    for basis in ("100g", "100ml"):
                        key = "sugars_" + basis
                        if key in other.fields:
                            amount = Decimal(other.fields[key].lower().replace("g","").strip())
                            refs.append(c(other, key))
                            outcomes.append(("supported" if amount <= Decimal("0.5") else "contradicted",
                                             f"Reported total sugars are {amount} g per {basis}. The threshold is 0.5 g."))
            elif group == "beauty" and re.search(r"\b(?:fragrance[- ]free|no perfume|free of fragrance)\b", claim, re.I):
                refs.append(report.kb("fragrance"))
                for other in items:
                    if hit := contains(ingredient_list(other.fields), FRAGRANCE):
                        refs.append(c(other, "ingredients"))
                        outcomes.append(("contradicted", f"The ingredient list includes {hit}."))
            elif group in ("electronics","sports"):
                for value, unit in re.findall(r"\b(\d+(?:\.\d+)?)\s*(mAh|W|GB|TB|ml|L)\b", claim, re.I):
                    accepted = {"mah": ("battery capacity",), "w": ("power", "rated power"),
                                "gb": ("storage", "internal storage"), "tb": ("storage", "internal storage"),
                                "ml": ("capacity",), "l": ("capacity",)}[unit.lower()]
                    for other in items:
                        for name in accepted:
                            key, reported = field(other, name)
                            numeric = re.fullmatch(r"(\d+(?:\.\d+)?)\s*" + unit, reported, re.I)
                            if numeric:
                                refs.append(c(other, key))
                                state = "supported" if Decimal(value) == Decimal(numeric[1]) else "contradicted"
                                outcomes.append((state, f"Listed {name} is {reported}. This checks the numeric component only."))
            if not outcomes:
                outcomes = [("unverified", "No sufficient corroboration in the collected evidence.")]
                refs.append("scope")
            for status, reason in dict.fromkeys(outcomes):
                report.add("claim", status, f"“{claim[:240]}” — {reason}", refs)
    if not seen:
        report.add("claim", "missing", "No explicit marketing claim was extracted for comparison.", ["scope"])
