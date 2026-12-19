"""Local-first consumer analysis. Only a request with live=True may start a research run."""

import json
import re
import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import db, knowledge
from .inputs import detect
from .match import compact, match, similarity, variants
from .net import now
from .research import research

router = APIRouter()


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget_inr: float | None = Field(default=None, gt=0, le=1e9, allow_inf_nan=False)
    avoid: list[str] = Field(default_factory=list, max_length=16)
    required_specs: dict[str, str] = Field(default_factory=dict, max_length=12)

    @field_validator("avoid", "required_specs")
    @classmethod
    def terms(cls, v):
        for term in list(v) + (list(v.values()) if isinstance(v, dict) else []):
            if not compact(term) or len(term) > 100:
                raise ValueError("Provide short, nonempty preference terms")
        return v


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_ids: list[str] = Field(default_factory=list, max_length=10)
    observation_index: int | None = Field(default=None, ge=0, le=1200)
    text: str | None = Field(default=None, min_length=1, max_length=6000)
    live: bool = False
    include_local: bool = True
    preferences: Preferences = Field(default_factory=Preferences)


@dataclass
class Item:
    run: str
    index: int
    source: dict
    row: dict

    @property
    def fields(self):
        return self.row["fields"]

    @property
    def host(self):
        return (urlsplit(self.source["final_url"]).hostname or "").removeprefix("www.")

    @property
    def label(self):
        return str(self.fields.get("name") or self.fields.get("gtin") or "Unidentified label")

    @property
    def group(self):
        return knowledge.category(self.fields, self.source["provider"])

    @property
    def trusted(self):
        # Confidence about retrieval only. A source statement can still be wrong.
        return self.source["role"] != "capture" and self.source["status"] == "ok" and bool(self.host)

    def ref(self):
        return {"run_id": self.run, "observation_index": self.index}

    def summary(self):
        return dict(self.ref(), fields={k: self.fields[k] for k in
                    ("name", "gtin", "model", "brand", "sku", "variant", "color", "price", "currency")
                    if k in self.fields}, url=self.source["final_url"], retrieved_at=self.source["at"])


class Catalog:
    def __init__(self):
        self.cache = {}

    def items(self, rid):
        if rid not in self.cache:
            run = db.load(rid)
            if not run:
                raise HTTPException(404, "Unknown research ID")
            sources = {s["id"]: s for s in run["sources"]}
            self.cache[rid] = [Item(rid, i, sources[r["source_id"]], r)
                               for i, r in enumerate(run["observations"])]
        return self.cache[rid]

    def find(self, query, limit=60):
        return [self.items(rid)[n] for rid, n in knowledge.lookup(query, limit)]


def variant_text(f):
    return " ".join(str(f.get(k, "")) for k in ("name", "variant", "color"))


def identity(left, right):
    a, b = left.fields, right.fields
    same_code = bool(a.get("gtin") and b.get("gtin"))
    if same_code and a["gtin"].zfill(14) != b["gtin"].zfill(14):
        return "different_gtin"
    va, vb = variants(variant_text(a)), variants(variant_text(b))
    if any(va[k] != vb[k] for k in va.keys() & vb.keys()):
        return "variant_conflict"
    if a.get("model") and b.get("model") and compact(a["model"]) != compact(b["model"]):
        return "model_conflict"
    if a.get("color") and b.get("color") and compact(a["color"]) != compact(b["color"]):
        return "variant_conflict"
    if same_code:
        return "same_gtin"
    if left.host and left.host == right.host and a.get("sku") and b.get("sku"):
        return "same_store_sku" if a["sku"] == b["sku"] else "different_sku"
    if (left.host and left.host == right.host and a.get("product_id") and a["product_id"] == b.get("product_id")
            and a.get("variant") == b.get("variant") and va == vb and compact(left.label) == compact(right.label)):
        return "same_store_id"
    # Textual resemblance can shortlist. Combining evidence requires a hard identifier.
    if va != vb or any(isinstance(f.get("variant"), list) for f in (a, b)):
        return "unresolved_variant"
    for k in ("variant", "color"):
        if compact(a.get(k, "")) != compact(b.get(k, "")):
            return "unresolved_variant"
    if not a.get("brand") or compact(a["brand"]) != compact(b.get("brand", "")):
        return "unverified_brand"
    for k in ("model", "mpn"):
        model = compact(a.get(k, ""))
        if len(model) >= 4 and re.search(r"\d", model) and model == compact(b.get(k, "")):
            if similarity(left.label, right.label) >= 75:
                return "same_brand_model"
    return "unverified_identity"


class Report:
    def __init__(self, request):
        self.preferences = request.preferences
        self.refs = {}
        self.findings = []
        self.data = {"id": uuid.uuid4().hex, "created": now(), "knowledge_version": knowledge.VERSION,
                     "citations": self.refs, "findings": self.findings, "identity": {},
                     "offers": [], "alternatives": [], "excluded": [], "missing": [],
                     "recommendation": {}, "preferences": self.preferences.model_dump()}
        self.refs["profile"] = {"kind": "user_preferences", "value": self.data["preferences"]}

    def cite(self, item, field="name"):
        if field not in item.fields:
            field = next(iter(item.fields))
        key = f"{item.run}.{item.index}.{field}"
        s = item.source
        self.refs[key] = {**item.ref(), "field": field, "value": item.fields[field],
                          "locator": item.row["evidence"][field], "url": s["final_url"],
                          "retrieved_at": s["at"], "provider": s["provider"], "sha256": s["sha256"],
                          "source_id": s["id"], "kind": s["role"]}
        return key

    def kb(self, key):
        self.refs["rule." + key] = dict(knowledge.KB[key], kind="reference")
        return "rule." + key

    def add(self, area, state, text, refs):
        refs = list(dict.fromkeys(refs))
        if not refs or not all(r in self.refs for r in refs):
            raise RuntimeError("An analysis finding is missing evidence")
        self.findings.append({"area": area, "status": state, "text": text, "citations": refs})

    def inventory(self, items):
        self.refs["scope"] = {"kind": "evidence_inventory", "records": [
            {**i.summary(), "observed_fields": list(i.fields), "provider": i.source["provider"]}
            for i in items]}

    def finish(self, verdict, reason, refs):
        refs = list(dict.fromkeys(refs))
        if not refs or not all(r in self.refs for r in refs):
            raise RuntimeError("Recommendation needs cited evidence")
        self.data["recommendation"] = {"label": verdict, "reason": reason, "citations": refs}
        lines = [f"{verdict} — {reason}"]
        lines.extend(f'{f["area"].capitalize()} · {f["text"]}' for f in self.findings)
        self.data["report"] = [{"text": line, "citations": ids} for line, ids in zip(
            lines, [refs] + [f["citations"] for f in self.findings])]
        with db.database() as con:
            con.execute("INSERT INTO decisions VALUES(?,?,?)", (self.data["id"], self.data["created"], db.encode(self.data)))
        return self.data


def same_snapshot(item):
    return (item.source["final_url"], str(item.fields.get("sku")), str(item.fields.get("variant")),
            str(item.fields.get("gtin")), item.label)


@router.get("/knowledge")
def rules(q: str = Query(default="", max_length=200)):
    return {"version": knowledge.VERSION, "references": knowledge.references(q)}


@router.get("/products")
def products(q: str = Query(min_length=1, max_length=200)):
    knowledge.sync()
    return [r.summary() for r in Catalog().find(q, 30)]


@router.get("/analysis/{report_id}")
def saved_analysis(report_id: str):
    with db.database() as con:
        row = con.execute("SELECT report FROM decisions WHERE id=?", (report_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown report")
    return json.loads(row[0])


@router.post("/analysis")
def analyse(request: Request):
    from .decision import evaluate
    if bool(request.run_ids) == bool(request.text) or (request.live and not request.text):
        raise HTTPException(422, "Provide run_ids or text. Live research requires text")
    catalog, report = Catalog(), Report(request)
    ids = list(dict.fromkeys(request.run_ids))
    query = None
    if request.text:
        try:
            query = detect(request.text)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if request.live:
            ids = [research(query)["id"]]
    knowledge.sync()
    report.data["live"] = request.live
    report.data["requested_runs"] = ids
    report.refs["request"] = {"kind": "request", "text": request.text, "runs": ids,
                              "selection": request.observation_index}
    if ids:
        primary = catalog.items(ids[0])
        extra = [i for rid in ids[1:] for i in catalog.items(rid)]
        report.data["retrievals"] = [{k: s[k] for k in ("provider", "status", "detail", "final_url", "at", "id")}
                                     for rid in ids for s in db.load(rid)["sources"]]
    else:
        primary = catalog.find(query.gtin.zfill(14) if query.gtin else query.query or query.url)
        if query.gtin:
            primary = [i for i in primary if i.fields.get("gtin", "").zfill(14) == query.gtin.zfill(14)]
        elif query.url:
            with db.database() as con:
                runs = con.execute("SELECT DISTINCT run_id FROM retrievals WHERE url=? OR final_url=?",
                                   (query.url, query.url)).fetchall()
            primary = [i for (rid,) in runs for i in catalog.items(rid) if query.url in (i.source["url"], i.source["final_url"])]
        else:
            primary = [i for i in primary if match({"query": query.query}, i.fields)["level"] in ("likely", "model")]
            primary.sort(key=lambda i: similarity(query.query, variant_text(i.fields)), reverse=True)
        extra = []
    report.data["candidates"] = [i.summary() for i in primary[:20]]
    report.inventory(primary)
    if not primary:
        report.refs["scope"]["retrievals"] = report.data.get("retrievals", [])
        return report.finish("Insufficient Evidence", "No usable product record matched the request.", ["scope", "request"])
    index = request.observation_index
    if index is not None and (not ids or index >= len(primary)):
        raise HTTPException(422, "Select an observation from the first specified run")
    anchor = primary[index or 0]
    if anchor.row["match"]["level"] == "conflict":
        return report.finish("Insufficient Evidence", "This observation conflicts with the original product request. Start from its own listing.",
                             ["scope", "request"])
    if index is None:
        strong = anchor.row["match"]["level"] in ("exact", "model")
        others = [i for i in primary[1:] if i.row["match"]["level"] != "conflict"]
        ambiguous = any(identity(anchor, i) not in ("same_gtin", "same_store_sku", "same_store_id", "same_brand_model")
                        for i in others if not strong or i.row["match"]["level"] == anchor.row["match"]["level"])
        if ambiguous or anchor.row["match"]["level"] in ("unverified", "conflict", "visual"):
            return report.finish("Insufficient Evidence", "Select the intended listing and variant before comparing offers.",
                                 ["request", "scope"])
    report.data["identity"] = {"selected": anchor.summary(), "matched": [], "category": anchor.group[0],
                               "family": anchor.group[1], "citations": [report.cite(anchor), "request"]}
    related = []
    if request.include_local:
        for k in ("gtin", "model", "mpn", "sku", "product_id"):
            if val := anchor.fields.get(k):
                related.extend(catalog.find(str(val).zfill(14) if k == "gtin" else str(val), 20))
        if anchor.group[1]:
            related.extend(catalog.find(anchor.group[1], 50))
    combined, excluded, seen = [anchor], [], {(anchor.run, anchor.index)}
    for item in primary + extra + related:
        if (item.run, item.index) in seen:
            continue
        seen.add((item.run, item.index))
        reason = identity(anchor, item)
        ref = {"same_gtin": "gtin", "same_store_sku": "sku", "same_store_id": "product_id",
               "same_brand_model": "model" if item.fields.get("model") and anchor.fields.get("model") else "mpn"}.get(reason)
        if ref and all(identity(other, item) not in ("variant_conflict", "model_conflict", "different_gtin")
                       for other in combined):
            combined.append(item)
            report.data["identity"]["matched"].append(dict(item.ref(), basis=reason,
                citations=[report.cite(anchor, ref), report.cite(item, ref)]))
        else:
            excluded.append(item)
            if item in primary or item in extra:
                fields = ("name", "gtin", "model", "variant", "sku", "color", "brand")
                report.data["excluded"].append(dict(item.summary(), reason=reason if not ref else "group_conflict",
                    citations=[report.cite(i, k) for i in (anchor, item) for k in fields if k in i.fields] or ["scope"]))
    report.inventory(combined)
    return evaluate(report, combined, excluded)
