"""Join genuine time-separated observations into a disposable database and validate price history."""

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend import db
from backend.main import app
from scripts.check_analysis import check_report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("earlier", type=Path)
    parser.add_argument("later", type=Path)
    args = parser.parse_args()
    scans = []
    for folder in (args.earlier, args.later):
        path = folder / "evidence.db"
        assert path.is_file()
        os.environ["DATABASE_PATH"] = str(path)
        data = json.loads((folder / "results.json").read_text(encoding="utf8"))
        scans.append({entry["url"]: db.load(entry["run"]) for entry in data if entry.get("status")=="PASS"})
    folder = Path("runtime") / datetime.now(timezone.utc).strftime("history-%Y%m%dT%H%M%SZ")
    folder.mkdir(parents=True)
    os.environ["DATABASE_PATH"] = str(folder / "evidence.db")
    print(folder,flush=True)
    common = scans[0].keys() & scans[1].keys()
    assert common
    with TestClient(app) as client:
        for url in sorted(common):
            pair = [scan[url] for scan in scans]
            assert pair[0]["started"] < pair[1]["started"]
            for run in pair:
                positions = {source["id"]:i for i,source in enumerate(run["sources"])}
                for row in run["observations"]:
                    row["source_index"] = positions[row.pop("source_id")]
                db.save(run)
            report = check_report(client, {"run_ids":[pair[1]["id"], pair[0]["id"]],
                                            "include_local":False, "observation_index":0})
            assert [o["status"] for o in report["offers"]] == ["observed", "historical"]
            assert not any(f["status"]=="compared" for f in report["findings"] if f["area"]=="price")
            history = next(f for f in report["findings"] if f["status"]=="history")
            assert len({report["citations"][k]["retrieved_at"] for k in history["citations"]}) == 2
            print("PASS",report["id"],history["text"])


if __name__=="__main__":
    main()
