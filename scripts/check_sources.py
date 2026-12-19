"""Verify the decision API on public reference images and live, exact open-database records."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import app
from scripts.check_analysis import check_report
from scripts.verify_live import PACKAGE, CASES, retrieve, check


def main():
    folder = Path("runtime") / datetime.now(timezone.utc).strftime("inputs-%Y%m%dT%H%M%SZ")
    folder.mkdir(parents=True)
    os.environ["DATABASE_PATH"] = str(folder / "evidence.db")
    print(folder, flush=True)
    with TestClient(app) as c:
        data = retrieve(PACKAGE).body
        response = c.post("/capture/photo", files={"file":("front.jpg",data,"image/jpeg")})
        response.raise_for_status()
        capture = response.json()
        check(len(capture["sources"]) == 1 and capture["input"]["ocr_status"] == "ok", "Offline OCR")
        photo = check_report(c, {"run_ids":[capture["id"]]})
        check(photo["recommendation"]["label"] == "Insufficient Evidence", "Unidentified photo")
        print("PASS local photo", capture["id"], photo["recommendation"]["label"], flush=True)
        result = {"photo":photo["id"]}
        for case,avoid in (("food_gtin","wheat"), ("beauty_gtin","fragrance")):
            code = CASES[case]
            report = check_report(c, {"text":code,"live":True,"preferences":{"avoid":[avoid]}})
            direct = report["identity"].get("selected", {})
            source = next((s for s in report["retrievals"] if s["id"] in
                          [r.get("source_id") for r in report["citations"].values()] and s["provider"].startswith("Open ")),None)
            if not direct or not source:
                print(case,"BLOCKED or unmatched",report["retrievals"], flush=True)
                result[case]="unavailable"
                continue
            check(code == direct["fields"]["gtin"], "GTIN mismatch")
            actual = json.loads(retrieve(source["final_url"],api=True).body)["product"]
            check(actual["code"] == code and any(v in (actual.get("ingredients_text"),actual.get("ingredients_text_en"))
                    for v in [r["value"] for r in report["citations"].values() if r.get("field")=="ingredients"]),
                  "Ingredient mismatch")
            check(report["recommendation"]["label"]=="Not Recommended", "Personal ingredient exclusion")
            saved = check_report(c, {"text":code})
            check(saved["recommendation"]["label"]=="Insufficient Evidence", "No price evidence")
            print("PASS",case,direct["fields"]["name"],report["recommendation"]["label"],saved["recommendation"]["label"],flush=True)
            result[case]={"live":report["id"], "local":saved["id"]}
        (folder / "results.json").write_text(json.dumps(result,indent=2), encoding="utf8")
        return int("unavailable" in result.values())


if __name__ == "__main__":
    raise SystemExit(main())
