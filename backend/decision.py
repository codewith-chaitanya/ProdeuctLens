"""Purchase rules and comparable Indian prices. No numerical product score."""

import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from rapidfuzz import fuzz

from .analysis import identity, same_snapshot
from .findings import field, inspect_claims, inspect_product
from .match import compact, variants

FRESH_DAYS = 7


def money(amount):
    return f"{amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f}"


def offer(item, clock):
    f = item.fields
    if not f.get("price") or f.get("currency") != "INR":
        return None
    amount = Decimal(f["price"])
    if not amount.is_finite() or amount <= 0:
        return None
    age = (clock - datetime.fromisoformat(item.source["at"])).total_seconds()
    status = "observed"
    if not 0 <= age <= FRESH_DAYS * 86400:
        status = "historical"
    if f.get("valid_until") and str(f["valid_until"])[:10] < clock.date().isoformat():
        status = "expired"
    if re.search(r"outofstock|soldout|discontinued|preorder|backorder", compact(f.get("availability", ""))):
        status = "unavailable"
    if not item.trusted and status == "observed":
        status = "user_supplied"
    return amount, status


def base_unit(item):
    """Recognize an unambiguous net amount. Exclude multipacks and dimensions."""
    f = item.fields
    if isinstance(f.get("variant"), list):
        return None
    qty = str(f.get("variant") or f.get("name", ""))
    v = variants(qty)
    if "pack" in v or re.search(r"\d\s*(?:x|×)\s*\d|(?:pack|box) of \d+\s+(?:pcs|pieces|bars)", qty, re.I):
        return None
    choices = [(k,n) for k in ("g","ml") for n in v.get(k,()) if n > 0]
    if len(choices) == 1:
        k,n = choices[0]
        return k, Decimal(str(n))


def price_refs(report, item):
    return [report.cite(item, k) for k in ("price", "currency", "variant", "availability", "valid_until")
            if k in item.fields]


def compare_prices(report, items, clock):
    valid, previous, recent, captured = [], {}, set(), {}
    c = report.cite
    for item in sorted(items, key=lambda x: x.source["at"], reverse=True):
        data = offer(item, clock)
        if not data:
            continue
        amount, state = data
        key = same_snapshot(item)
        if item.trusted:
            if key in recent:
                state = "historical"
                previous.setdefault(key, (amount, item))
            recent.add(key)
        refs = price_refs(report, item)
        obj = dict(item.summary(), status=state, citations=refs)
        if item.group[0] in ("food", "beauty") and (unit := base_unit(item)):
            obj["unit_price"] = f"₹{money(100 * amount / unit[1])} per 100 {unit[0]}"
            refs.append(c(item))
        report.data["offers"].append(obj)
        if state == "user_supplied" and item.host and item.host not in captured:
            captured[item.host] = amount, item
        if state == "observed":
            valid.append((amount, item))
        f = item.fields
        if f.get("display_price"):
            report.add("price", "discrepancy", "Visible and structured offer prices differ. Confirm the checkout price.",
                       refs + [c(item, "display_price")])
        if f.get("mrp"):
            mrp = Decimal(f["mrp"])
            mr = refs + [c(item, "mrp"), report.kb("pack")]
            if mrp <= 0:
                report.add("discount", "unknown", "The MRP is not a usable reference price.", mr)
            elif amount > mrp:
                report.add("discount", "discrepancy", f"Listed ₹{money(amount)} exceeds the recorded MRP of ₹{money(mrp)}. Verify the pack and seller.", mr)
            else:
                pct = (mrp - amount) * 100 / mrp
                status, msg = "calculated", ""
                if f.get("discount_percent") is not None:
                    advertised = Decimal(f["discount_percent"])
                    mr.append(c(item, "discount_percent"))
                    status = "supported" if abs(pct-advertised) <= Decimal("0.5") else "contradicted"
                    msg = f" The displayed discount is {advertised}%."
                report.add("discount", status, f"₹{money(amount)} is {pct:.2f}% below the listed MRP of ₹{money(mrp)}.{msg} This checks arithmetic only. MRP does not establish a prior selling price.", mr)
        elif f.get("discount_percent"):
            report.add("discount", "unverified", "No matching MRP was captured for the advertised discount.",
                       refs + [c(item,"discount_percent"),"scope"])
    if not any(f["area"] == "discount" for f in report.findings):
        report.add("discount", "unknown", "No usable offer and MRP pair was observed.", ["scope"])
    valid.sort(key=lambda a: a[0])
    # Provide useful offline comparisons without counting imported pages as independently verified.
    quotes = {host: pair for host, pair in captured.items() if host not in {i.host for _, i in valid}}
    if quotes and len(quotes) + len(valid) >= 2:
        options = sorted([*quotes.values(), *valid], key=lambda p: p[0])
        report.add("price", "captured_comparison", "Matched snapshots include user-supplied pages. " +
                   " · ".join(f"{i.host} ₹{money(amount)}" for amount,i in options[:5]) +
                   ". Confirm current terms with each seller.",
                   [r for _, i in options[:5] for r in price_refs(report, i)])
    if not valid:
        report.add("price", "unknown", "No usable retrieved INR offer within seven days. Check dated, unavailable or user-supplied offers separately.", ["scope"])
        return []
    lowest, best = valid[0]
    refs = price_refs(report, best)
    if (prior := previous.get(same_snapshot(best))):
        before, source = prior
        report.add("price", "history", f"Previous observation on this listing was ₹{money(before)}. Latest observed price is ₹{money(lowest)}.",
                   price_refs(report, source) + refs)
    if len({i.host for _, i in valid}) > 1:
        high, other = max((entry for entry in valid if entry[1].host != best.host), key=lambda e: e[0])
        report.add("price", "compared", f"Lowest matched offer ₹{money(lowest)} at {best.host}. Another matched source lists ₹{money(high)}. Check delivery and seller terms.",
                   refs + price_refs(report, other))
    else:
        report.add("price", "single_source", f"Observed ₹{money(lowest)} at {best.host}. No second independent seller price was established.",
                   refs + ["scope"])
    if report.preferences.budget_inr:
        budget = Decimal(str(report.preferences.budget_inr))
        report.add("budget", "over" if lowest > budget else "within",
                   f"Lowest observed offer ₹{money(lowest)} against your ₹{money(budget)} limit, before any extra charges.",
                   refs + ["profile"])
    return valid


def alternatives(report, primary, pool, valid, clock):
    report.refs["comparison_pool"] = {
        "kind": "comparison_inventory",
        "records": [i.summary() for i in pool if i.group == primary.group][:60],
        "scope": "Selected run(s) and any enabled local index matches only",
    }
    group, family = primary.group
    if not family or not valid:
        report.add("value", "unknown", "A comparable product family and usable price are needed to assess value.", ["scope"])
        return
    unit = base_unit(primary) if group in ("food","beauty") else None
    base_price, best = valid[0]
    options, seen = [], set()
    for other in sorted(pool, key=lambda x:x.source["at"], reverse=True):
        if other.group != (group, family) or not other.trusted or same_snapshot(other) in seen:
            continue
        seen.add(same_snapshot(other))
        offer_data = offer(other, clock)
        if not offer_data or offer_data[1] != "observed":
            continue
        price = offer_data[0]
        if report.preferences.budget_inr and price > Decimal(str(report.preferences.budget_inr)):
            continue
        if report.preferences.avoid:
            # Absence of a term is not a positive allergen clearance.
            continue
        if any(field(other, k)[1].casefold() != v.casefold() for k,v in report.preferences.required_specs.items()):
            continue
        if identity(primary, other).startswith("same_"):
            continue
        a, b = primary.fields, other.fields
        if a.get("gtin") and b.get("gtin") and a["gtin"].zfill(14) == b["gtin"].zfill(14):
            continue
        if compact(primary.label) == compact(other.label) or (primary.host == other.host and
                primary.source["final_url"] == other.source["final_url"]):
            continue
        if a.get("model") and compact(a["model"]) == compact(b.get("model","")):
            continue
        if group in ("food","beauty"):
            alt_unit = base_unit(other)
            if not unit or not alt_unit or unit[0] != alt_unit[0]:
                continue
            comparable, ref_price = price * 100 / alt_unit[1], base_price * 100 / unit[1]
            basis = f"per 100 {unit[0]}"
        else:
            if isinstance(b.get("variant"), list):
                continue
            comparable, ref_price, basis = price, base_price, "per listed item"
        rank = fuzz.token_set_ratio(primary.label.lower(), other.label.lower())
        options.append((rank, comparable, ref_price, basis, other))
    options.sort(key=lambda t: (-t[0], t[1]))
    for _, amount, reference, basis, alt in options[:3]:
        refs = [report.cite(primary), report.cite(alt)] + price_refs(report, best) + price_refs(report, alt)
        report.data["alternatives"].append(dict(alt.summary(), family=family,
            comparison=f"₹{money(amount)} versus ₹{money(reference)} {basis}", citations=refs))
    if options:
        example = report.data["alternatives"][0]
        report.add("value", "compared", f"Same-family price comparison with {example['fields']['name']} — {example['comparison']}. Performance and quality equivalence remain unverified.", example["citations"])
    else:
        report.add("value", "unknown", "No eligible alternative with a comparable price was established in the searched records.",
                   ["scope", "comparison_pool", "profile"] + price_refs(report, best))


def endorsement_ready(*, source_count, all_in_stock, required_specs, budget, same_verified_gtin,
                      unresolved, specs_confirmed):
    """Final eligibility gate after hard exclusions, mismatch and coverage checks."""
    return bool(source_count >= 2 and all_in_stock and required_specs and budget
                and same_verified_gtin and not unresolved and specs_confirmed)


def evaluate(report, items, excluded):
    anchor = items[0]
    clock = datetime.fromisoformat(report.data["created"])
    inspect_product(report, items)
    inspect_claims(report, items)
    valid = compare_prices(report, items, clock)
    alternatives(report, anchor, excluded, valid, clock)
    c = report.cite
    base = [c(anchor), "scope", "request"]
    flags = {f["status"] for f in report.findings}

    def reasons(states):
        return [r for f in report.findings if f["status"] in states for r in f["citations"]]

    hard = flags & {"over", "avoid"}
    if not any(i.trusted for i in items):
        if flags & {"contradicted", "discrepancy", "trace", "review_input"}:
            return report.finish("Buy with Caution", "The submitted records raise a concern. Check the cited statements against the package before relying on them.",
                                 base + reasons({"contradicted","discrepancy","trace","review_input"}))
        return report.finish("Insufficient Evidence", "Only local captures are available. Verify identity and the offer with an independent record.", base)
    if hard:
        return report.finish("Not Recommended", "A retrieved ingredient conflicts with your exclusions." if "avoid" in hard
                             else "All eligible observed offers exceed your stated budget.", base + reasons(hard))
    if flags & {"contradicted", "discrepancy", "trace", "review_input"} or any(
            f["area"] == "safety" and f["status"] == "review" and "warning" in f["text"] for f in report.findings):
        return report.finish("Buy with Caution", "Resolve the flagged discrepancy or safety concern before purchasing.",
                             base + reasons({"contradicted","discrepancy","trace","review_input","review"}))
    if "mismatch" in flags and "matched" in flags:
        return report.finish("Buy with Caution", "Some requested specifications match and others differ. Confirm the intended configuration.",
                             base + reasons({"matched","mismatch"}))
    if "mismatch" in flags:
        return report.finish("Not Recommended", "A retrieved specification does not match your exact requirement.",
                             base + reasons({"mismatch"}))
    if not valid:
        return report.finish("Insufficient Evidence", "A recent, available INR price was not established.", base)
    evidence = base + price_refs(report, valid[0][1]) + reasons({"matched", "within"})
    if any(f["area"] == "suitability" and f["status"] == "unknown" for f in report.findings):
        return report.finish("Insufficient Evidence", "At least one personal requirement remains unverified.", evidence + ["profile"])
    group, family = anchor.group
    need = "ingredients" if group in ("food","beauty") else "specifications"
    detail = next((i for i in items if i.trusted and i.fields.get(need)), None)
    if not detail or group == "general" or not family or isinstance(anchor.fields.get("variant"), list):
        return report.finish("Insufficient Evidence", "Product identity, variant or category-specific details are incomplete.", evidence)
    evidence.append(c(detail, need))
    if "needs_context" in flags:
        return report.finish("Buy with Caution", "The formulation needs clarification before relying on the advertised claim.",
                             evidence + reasons({"needs_context"}))
    sources = {i.host for _, i in valid}
    available = all(compact(i.fields.get("availability","")).endswith("instock") for _,i in valid)
    if family in ("power bank", "power adaptor"):
        return report.finish("Buy with Caution", "Confirm the exact model's applicable BIS registration before purchase. The collected evidence does not independently validate it.",
                             evidence + [report.kb("power")] + reasons({"unverified"}))
    codes = {i.fields.get("gtin","").zfill(14) for _,i in valid}
    if endorsement_ready(source_count=len(sources), all_in_stock=available,
                         required_specs=report.preferences.required_specs, budget=report.preferences.budget_inr,
                         same_verified_gtin=len(codes)==1 and "0"*14 not in codes,
                         unresolved=flags & {"unverified", "review"},
                         specs_confirmed=all(any(field(i,k)[1].casefold() == v.casefold() for _,i in valid)
                                             for k,v in report.preferences.required_specs.items())):
        return report.finish("Recommended", "Two sources list the same GTIN in stock. The observed offer meets your budget and exact requirements.",
                             evidence + reasons({"compared"}) + [c(i, "gtin") for _, i in valid])
    return report.finish("Worth Considering", f"The selected {family} has a recent INR offer and documented {need}. Verify the listed gaps and seller terms before buying.", evidence)
