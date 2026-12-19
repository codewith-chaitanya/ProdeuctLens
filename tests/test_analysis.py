"""Offline checks. Label excerpts are real observations. Isolated predicates use boundary values."""

import json

import pytest
from fastapi.testclient import TestClient

from backend import db, knowledge
from backend.analysis import Item, Report, Request, identity
from backend.decision import base_unit, compare_prices, endorsement_ready
from backend.findings import contains, inspect_claims, ADDED
from backend.main import app, recent
from backend.net import transport, now
from datetime import datetime, timezone

URL = "https://thewholetruthfoods.com/products/crunchy-peanut-butter-with-dates-925-single"
PRODUCT = {"@type": "Product", "name": "CRUNCHY - Peanut Spread With Dates",
           "brand": "The Whole Truth Foods",
           "offers": [{"sku":"F1910009","name":"Box of 925g","price":596,"priceCurrency":"INR"},
                      {"sku":"F1910010","name":"Box of 325g","price":219,"priceCurrency":"INR"}]}
GTIN = "8901030913006"


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setenv("DATABASE_PATH",str(tmp_path / "analysis.db"))
    def network_forbidden(*args, **kw):
        pytest.fail("An offline endpoint attempted a network call")
    monkeypatch.setattr(transport, "get", network_forbidden)
    monkeypatch.delenv("PRODUCTLENS_EXTENSION_ID", raising=False)
    recent.clear()
    with TestClient(app) as c:
        yield c
    recent.clear()


def capture(c):
    r = c.post("/capture/browser", json={"url":URL + "?private=1", "json_ld":[json.dumps(PRODUCT)]})
    assert r.status_code == 200
    return r.json()


def rule_item(**fields):
    # Predicate inputs only. No simulated provider responses or search results.
    return Item("unit", 0, {"provider":"Pasted label","role":"capture","status":"ok","final_url":"local:unit",
                           "sha256":"","at":now(),"id":1},
                {"fields":fields, "evidence":{k:"predicate input" for k in fields}})


def test_offline_analysis_requires_variant(client):
    run = capture(client)
    assert run["sources"][0]["final_url"] == URL
    payload = {"run_ids":[run["id"]]}
    r = client.post("/analysis", json=payload).json()
    assert r["recommendation"]["label"] == "Insufficient Evidence"
    assert len(r["candidates"]) == 2 and not r["offers"]
    payload["observation_index"] = 0
    report = client.post("/analysis",json=payload).json()
    assert len(report["offers"]) == 1 and report["offers"][0]["fields"]["price"]=="596"
    assert report["offers"][0]["unit_price"] == "₹64.43 per 100 g"
    assert report["excluded"][0]["reason"] == "variant_conflict"
    assert client.get("/analysis/"+report["id"]).json()==report
    assert "score" not in report
    for line in report["report"] + report["missing"] + report["offers"] + report["excluded"]:
        assert line["citations"] and all(k in report["citations"] for k in line["citations"])


def test_origin_and_import_limits(client,monkeypatch):
    origin={"Origin":"chrome-extension://"+"a"*32}
    data={"url":URL,"json_ld":[json.dumps(PRODUCT)]}
    assert client.post("/capture/browser",json=data,headers=origin).status_code==403
    monkeypatch.setenv("PRODUCTLENS_EXTENSION_ID","a"*32)
    assert client.post("/capture/browser",json=data,headers=origin).status_code==200
    assert client.post("/analysis",json={"text":"product"},headers=origin).status_code==403
    assert client.post("/capture/browser",json=dict(data,url="https://127.0.0.1/")).status_code==422
    assert client.post("/capture/browser",json={"url":URL,"json_ld":["broken"]}).status_code==422
    assert client.post("/capture/photo",files={"file":("bad",b"bad")}).status_code==422
    assert client.post("/capture/label",json={"text":"GTIN: 8901030913007"}).status_code==422


def test_fts_backfill_and_local_link(client):
    text = "Name: Intensive Care Advanced Repair Lightly Scented Body Lotion\nGTIN: " + GTIN
    a=client.post("/capture/label",json={"text":text}).json()
    b=client.post("/capture/label",json={"text":text+"\nIngredients: Aqua, Glycerin, Stearic Acid"}).json()
    assert len(client.get("/products",params={"q":GTIN}).json())==2
    r=client.post("/analysis",json={"run_ids":[a["id"],b["id"]]}).json()
    assert r["identity"]["matched"][0]["basis"]=="same_gtin"
    assert r["recommendation"]["label"]=="Insufficient Evidence"
    assert client.post("/analysis",json={"text":GTIN}).json()["identity"]["selected"]["fields"]["gtin"]==GTIN
    assert client.post("/analysis",json={"run_ids":[a["id"]],"include_local":False}).json()["identity"]["matched"]==[]
    assert len(client.get("/products",params={"q":'":* OR ('}).json())==0
    with db.database() as con:
        assert con.execute("SELECT count(*) FROM local_products").fetchone()[0]==2
        assert con.execute("PRAGMA foreign_key_check").fetchall()==[]


def test_references_and_bad_requests(client):
    rows=client.get("/knowledge",params={"q":"peanut"}).json()["references"]
    assert any(r["id"]=="allergen" and "fssai.gov.in" in r["url"] for r in rows)
    assert all(r["url"].startswith("https://") and r["reviewed"] for r in knowledge.KB.values())
    assert client.get("/analysis/unknown").status_code==404
    assert client.post("/analysis",json={"run_ids":["missing"]}).status_code==404
    assert client.post("/analysis",json={}).status_code==422
    assert client.post("/analysis",json={"text":"8901030913007"}).status_code==422
    assert client.post("/analysis",json={"text":"muesli","live":False}).json()["recommendation"]["label"]=="Insufficient Evidence"
    assert client.post("/analysis",json={"text":"muesli","preferences":{"budget_inr":-5}}).status_code==422


@pytest.mark.parametrize("number,status",[(None,"unverified"),("0.5 g","supported"),("0.51 g","contradicted")])
def test_numeric_rule_boundary(number,status):
    item=rule_item(name="muesli",claims=["sugar free"],**({"sugars_100g":number} if number else {}))
    r=Report(Request())
    r.inventory([item])
    inspect_claims(r,[item])
    assert r.findings[0]["status"]==status
    assert "rule.sugars" in r.findings[0]["citations"]


@pytest.mark.parametrize("value,state",[("peanut, date powder","needs_context"), ("sucrose","contradicted"),
                                        ("peanut","unverified"),("","unverified")])
def test_nonaddition_claim(value,state):
    item=rule_item(name="Peanut Spread",claims=["No added sugar"],ingredients=value)
    r=Report(Request())
    r.inventory([item])
    inspect_claims(r,[item])
    assert r.findings[0]["status"]==state


def test_negative_language_and_missing_evidence():
    assert not contains("no added sugar", ADDED)
    assert not contains("sugar-free", ADDED)
    assert not contains("coconut milk","milk")
    assert not contains("fragrance free","fragrance")
    assert identity(rule_item(gtin=GTIN),rule_item(gtin="8901058900194"))=="different_gtin"
    assert identity(rule_item(name="17 L backpack"),rule_item(name="27 L backpack"))=="variant_conflict"
    assert base_unit(rule_item(variant="2 x 100g")) is None
    assert base_unit(rule_item(variant="Pack of 350 g"))[1]==350


@pytest.mark.parametrize("amount,percent,state",[("1699","66","supported"),("1699","70","contradicted"),
                                              ("5000",None,"discrepancy")])
def test_discount_math(amount,percent,state):
    item=rule_item(price=amount,mrp="4999",currency="INR",discount_percent=percent)
    r=Report(Request())
    r.inventory([item])
    compare_prices(r,[item],datetime.now(timezone.utc))
    assert r.findings[0]["status"]==state
    assert r.data["offers"][0]["status"]=="user_supplied"


def test_capture_cannot_establish_overall_safety_or_trust(client):
    text="Product: CRUNCHY - Peanut Spread With Dates\nIngredients: peanut, date powder\nClaim: No added sugar or honey or any sugar substitute.\nPrice: ₹596"
    saved=client.post("/capture/label",json={"text":text}).json()
    report=client.post("/analysis",json={"run_ids":[saved["id"]],"preferences":{"avoid":["peanut"]}}).json()
    assert report["recommendation"]["label"]=="Buy with Caution"
    assert any(f["status"]=="needs_context" for f in report["findings"])
    assert any(f["area"]=="safety" and f["status"]=="unknown" for f in report["findings"])


def test_strong_recommendation_requires_every_gate():
    facts = dict(source_count=2, all_in_stock=True, required_specs=True, budget=True,
                 same_verified_gtin=True, unresolved=False, specs_confirmed=True)
    assert endorsement_ready(**facts)
    for key in facts:
        altered = dict(facts)
        altered[key] = 1 if key == "source_count" else not facts[key]
        assert not endorsement_ready(**altered)


def test_fragrance_conflict_and_unknown_are_distinct():
    for ingredients, expected in (("", "unverified"),("Parfum","contradicted"),("Aqua","unverified")):
        item=rule_item(name="lotion",claims=["Fragrance-free"],ingredients=ingredients)
        r=Report(Request())
        r.inventory([item])
        inspect_claims(r,[item])
        assert r.findings[0]["status"]==expected


def test_local_capture_discrepancy_cannot_verify_discount(client):
    text="Name: Urbn 20000 mAh 22.5W Nano Power Bank, Camo\nModel: UPR208_CO\nMRP: ₹4,999.00\nPrice: ₹1,699.00\n66% OFF"
    run=client.post("/capture/label",json={"text":text}).json()
    report=client.post("/analysis",json={"run_ids":[run["id"]]}).json()
    assert report["recommendation"]["label"]=="Insufficient Evidence"
    assert report["offers"][0]["status"]=="user_supplied"
    assert any("66.01%" in f["text"] and f["status"]=="supported" for f in report["findings"])


def test_explicit_identity_and_required_spec_routing(client):
    run=capture(client)
    assert client.post("/analysis",json={"run_ids":[run["id"]],"observation_index":3}).status_code==422
    report=client.post("/analysis",json={"run_ids":[run["id"]],"observation_index":1,
             "preferences":{"required_specs":{"warranty":"1 year"}}}).json()
    assert any(f["area"]=="suitability" and f["status"]=="unknown" for f in report["findings"])
    assert report["recommendation"]["label"]=="Insufficient Evidence"
