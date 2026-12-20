"""Publish a verified snapshot to the Yoo HTML guide (2023–2026 filings; earlier guides covered 2024–2026)."""
from collections import Counter
import json
from pathlib import Path
import shutil
import subprocess
import sys

from summarize_corpus import export, main as summarize, records

WORK = Path(__file__).resolve().parent
OUT = WORK / "out"


def main(snapshot, results):
    live = OUT / "results_new.jsonl"
    backup = snapshot / "before-results-new.jsonl"
    if not backup.exists():
        shutil.copyfile(live, backup)
    with backup.open(encoding="utf-8") as stream:
        previous = {r["id"]: r for r in map(json.loads, stream)}
    current = {}
    for record in records(results, "run_batch"):
        if record["error"]:
            raise ValueError(record["error"])
        if record["id"] in current:
            raise ValueError(f"Duplicate filing {record['id']}")
        current[record["id"]] = record
    # 기존 안내서의 공시는 모두 있어야 하고, 2023년 접수분처럼 새로 넣는 공시는 더해진다
    if not set(previous) <= set(current):
        raise ValueError("The current results must cover every filing of the previous guide.")

    changes, totals = [], Counter()
    for fid, r in current.items():
        if fid not in previous:          # 새로 넣은 공시는 비교할 이전 결과가 없다
            continue
        before = {(i["item"], i["period"]): i for i in previous[fid]["items"]}
        for i in r["items"]:
            o = before.get((i["item"], i["period"]), {})
            old_state = (o.get("status"), o.get("category"), o.get("label"))
            new_state = (i.get("status"), i.get("category"), i.get("label"))
            if old_state != new_state:
                totals[(i["period"] or "unit", *old_state[:2], *new_state[:2])] += 1
                changes.append([fid, r["name"], i["period"], i["item"], *old_state, *new_state, i.get("reason")])
    export(results / "개선 전후 항목.csv",
           ["접수번호","회사","기간","공시 계정","이전 상태","이전 사유 코드","이전 라벨","현재 상태","현재 사유 코드","현재 라벨","현재 사유"], changes)
    (results / "2024-2026-before-after.json").write_text(
        json.dumps({"deltas": [(*key, value) for key, value in totals.items()], "changes": changes}, ensure_ascii=False), encoding="utf-8"
    )
    temp = live.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as stream:
        for fid in list(previous) + sorted(set(current) - set(previous)):
            stream.write(json.dumps(current[fid], ensure_ascii=False, separators=(",", ":")) + "\n")
    temp.replace(live)

    for script in ("analyze.py", "classify_special.py", "build_guide.py"):
        with (results / f"{Path(script).stem}.log").open("w", encoding="utf-8") as log:
            subprocess.run([sys.executable, "-X", "utf8", str(WORK / script)], check=True, stdout=log)
    summarize(snapshot, results)


if __name__ == "__main__":
    main(*(Path(x).resolve() for x in sys.argv[1:3]))
