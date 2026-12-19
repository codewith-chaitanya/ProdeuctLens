"""Small, versioned review prompts. These do not adjudicate legal compliance."""

import json
import re
from . import db

VERSION = "2026-12-19.1"
FOOD = "https://fssai.gov.in/docs/food-law/regulations/Comp_Labelling_Display_Version_IX_04_12_2026.pdf"
CLAIMS = "https://www.fssai.gov.in/docs/food-law/regulations/Compendium_Advertising_Claims_Regulations_14_12_2022.pdf"
COSMETICS = "https://cdsco.gov.in/opencms/resources/UploadCDSCOWeb/2022/cos_rules/Cosmetics%20Rules%202020.pdf"
LM = "https://consumeraffairs.gov.in/public/upload/admin/cmsfiles/whatsnews/Declaration_of_mandatory_information_on_the_outer_retail_package_-_reg._whatsnews.pdf"
BIS = "https://www.bis.gov.in/wp-content/uploads/2021/11/Electronics-and-Information-Technology-Goods-Requirement-of-Compulsory-Registration-Order-2021-1.pdf"
FRAGRANCE = "https://www.fda.gov/cosmetics/cosmetic-ingredients/fragrances-cosmetics"

RECORDS = [
    ("pack", "general", "Department of Consumer Affairs · Legal Metrology Rule 6, clarification dated 18 Jan 2023",
     LM, "For applicable retail packages, check the product name, responsible business, quantity, tax-inclusive MRP and consumer contact. Imported goods also need origin information. An online excerpt may omit package details."),
    ("food", "food", "FSSAI Labelling and Display · 5(2), 5(3), version IX",
     FOOD + "#page=5", "Check the ingredient list and nutrition panel on packaged foods. Single-ingredient foods have a list exemption, and nutrition exemptions also exist."),
    ("allergen", "food", "FSSAI Labelling and Display · 5(14), version IX",
     FOOD + "#page=19", "Screen for peanut, tree nuts, milk, egg, fish, crustaceans, soy and cereals containing gluten. Check sulphite at the specified threshold. Exemptions apply. A word search cannot clear allergens."),
    ("sugars", "food", "FSSAI Advertising and Claims · Schedule I, item 10",
     CLAIMS + "#page=9", "For sugar-free wording, compare total sugars with 0.5 g per 100 g of solid food or per 100 ml of liquid. A serving value alone cannot establish this."),
    ("added", "food", "FSSAI Advertising and Claims · 6(1)",
     CLAIMS + "#page=4", "No-added-sugar wording requires checks on added sweetening ingredients such as sucrose, honey and syrups, sugar-containing substitutes and processing. Naturally occurring sugars alone do not disprove it."),
    ("beauty", "beauty", "CDSCO Cosmetics Rules 2020 · Rule 34, including 34(7)",
     COSMETICS + "#page=21", "Review manufacturer, shelf life, warnings and the ingredient list. The ingredient list has small-pack exceptions for liquids up to 60 ml and solids or semi-solids up to 30 g."),
    ("fragrance", "beauty", "FDA · Fragrances in Cosmetics, ingredient background only",
     FRAGRANCE, "Fragrance ingredients can matter to people with sensitivities. Check fragrance or parfum wording against personal preferences. This background reference is not Indian law."),
    ("power", "electronics", "BIS electronics registration order 2021 · schedule, page 7",
     BIS + "#page=7", "For covered power banks and IT power adaptors, check the model and applicable BIS registration. Confirm the current scope and registration with BIS. A printed number alone does not establish certification."),
]
KB = {key: dict(id=key, category=group, title=title, url=url, text=body, reviewed=VERSION[:10])
      for key, group, title, url, body in RECORDS}

# Family names are for comparing like uses. They are not regulatory classifications.
FAMILIES = {
    "food": {"muesli": "muesli", "peanut spread": "peanut (?:butter|spread)", "protein bar": "protein bars?",
             "protein powder": "(?:whey|protein powder)", "noodles": "noodles?", "chocolate": "chocolate",
             "biscuit": "biscuits?|cookies?", "coffee": "coffee", "oats": "oats", "juice": "juice"},
    "beauty": {"face wash": "face wash|facial cleanser", "lotion": "lotion", "shampoo": "shampoo",
               "sunscreen": "sunscreen", "serum": "serum", "soap": "soap", "cream": "cream",
               "toothpaste": "toothpaste", "lipstick": "lipstick"},
    "electronics": {"power bank": "power ?banks?", "power adaptor": "power adapt[eo]rs?",
                    "phone": "smartphone|mobile phone", "laptop": "laptop", "earbuds": "earbuds?|true wireless",
                    "speaker": "speakers?", "camera": "camera", "blender": "blender", "cable": "cables?",
                    "watch": "smartwatch", "television": "television|smart tv", "headphones": "headphones"},
    "sports": {"backpack": "backpack", "pump": "hand pump", "tent": "tent|camping shelter",
               "yoga mat": "yoga mat", "football": "football", "running shoes": "running shoes"},
}


def category(fields, provider=""):
    title = str(fields.get("name", "")).lower()
    group = {"Open Food Facts": "food", "Open Beauty Facts": "beauty"}.get(provider)
    for key, families in FAMILIES.items():
        if group and key != group:
            continue
        for family, pattern in families.items():
            if re.search(r"\b(?:" + pattern + r")\b", title):
                return key, family
    return group or "general", ""


def init():
    with db.database() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS decisions(id TEXT PRIMARY KEY, created TEXT, report TEXT);
        CREATE VIRTUAL TABLE IF NOT EXISTS reference_fts USING fts5(key UNINDEXED, category, title, body);
        CREATE TABLE IF NOT EXISTS kb_records(key TEXT PRIMARY KEY, version TEXT, data TEXT);
        CREATE VIRTUAL TABLE IF NOT EXISTS local_products USING fts5(
            run UNINDEXED, ordinal UNINDEXED, title, brand, identifiers, family);
        CREATE TABLE IF NOT EXISTS indexed_runs(id TEXT PRIMARY KEY);
        """)
        if not con.execute("SELECT 1 FROM kb_records WHERE version=?", (VERSION,)).fetchone():
            con.execute("DELETE FROM reference_fts")
            con.execute("DELETE FROM kb_records")
            for key, r in KB.items():
                con.execute("INSERT INTO kb_records VALUES(?,?,?)", (key, VERSION, db.encode(r)))
                con.execute("INSERT INTO reference_fts VALUES(?,?,?,?)", (key, r["category"], r["title"], r["text"]))


def expression(text, join=" OR "):
    return join.join('"' + t + '"' for t in re.findall(r"\w+", text, re.UNICODE)[:18])


def references(query):
    with db.database() as con:
        if not query.strip():
            rows = con.execute("SELECT data FROM kb_records ORDER BY key")
        elif term := expression(query):
            rows = con.execute("""SELECT data FROM reference_fts JOIN kb_records USING(key)
                                WHERE reference_fts MATCH ? ORDER BY rank""", (term,))
        else:
            return []
        return [json.loads(row[0]) for row in rows]


def sync():
    # Backfill Prompt 1 research databases on demand. No changes to original evidence.
    with db.database() as con:
        pending = list(con.execute("SELECT id FROM runs EXCEPT SELECT id FROM indexed_runs"))
    for (rid,) in pending:
        run = db.load(rid)
        by_id = {s["id"]: s for s in run["sources"]}
        with db.database() as con:
            if not con.execute("INSERT OR IGNORE INTO indexed_runs VALUES(?)", (rid,)).rowcount:
                continue
            for n, row in enumerate(run["observations"]):
                f = row["fields"]
                group, family = category(f, by_id[row["source_id"]]["provider"])
                ids = " ".join(str(f.get(k, "")) for k in ("gtin", "model", "mpn", "sku", "variant", "product_id"))
                if f.get("gtin"):
                    ids += " " + f["gtin"].zfill(14)
                con.execute("INSERT INTO local_products VALUES(?,?,?,?,?,?)",
                            (rid, n, str(f.get("name", "")), str(f.get("brand", "")), ids, group + " " + family))


def lookup(text, limit=60):
    if not (term := expression(text)):
        return []
    with db.database() as con:
        return con.execute("""SELECT run,ordinal FROM local_products WHERE local_products MATCH ?
                            ORDER BY rank, rowid DESC LIMIT ?""", (term, limit)).fetchall()
