"""Summarize corpus coverage and export account-level evidence for a batch snapshot."""
from collections import Counter
import csv
import json
from pathlib import Path
import re
import sys

from analyze import item_key
from guide_content import SPEC
from guide_inventory import collect_cases
from prepare_section import connect


def records(folder, name):
    files = sorted(folder.glob(name + "_*.jsonl"))
    if not files:
        raise ValueError(f"No {name} shards in {folder}")
    for path in files:
        with path.open(encoding="utf-8") as stream:
            yield from map(json.loads, stream)


def export(path, headers, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


def normalize(text):
    label = re.sub(r"[(<\[（［]\s*주(?:석)?\s*\d[^)\]）］>]*[)\]）］>]", "", str(text or ""))
    label = re.sub(r"^(?:[Ⅰ-Ⅻⅰ-ⅻIVXLCDM]+[.,．]\s*|\d{1,2}[.)]\s*|[⑴-⒇①-⑳]\s*)", "", label.strip())
    return re.sub(r"[\s\W_]", "", label, flags=re.UNICODE)


def existing_labels():
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT rcept_no, field_key, pick_doc, pick_rcp_no, pick_dcm_no, pick_stmt, pick_ctx, pick_label_raw, status
            FROM lb_label
            WHERE period='T' AND status IN ('struct','unique','multi_same') AND pick_col_period='T'
              AND pick_stmt IN ('BS','IS','CI') AND pick_label_raw IS NOT NULL AND pick_label_raw<>''
              AND (field_key LIKE 'main.%%' OR field_key LIKE 'con.%%')
        """)
        return {(r, field): (scope, f"{rcp}_{dcm}", stmt, ctx, label, status) for r, field, scope, rcp, dcm, stmt, ctx, label, status in cursor}


def main(snapshot_dir, pass_dir):
    snapshot = json.loads((snapshot_dir / "snapshot.json").read_text(encoding="utf-8"))
    filings = {x["id"]: x for x in json.loads((snapshot_dir / "filings.json").read_text(encoding="utf-8"))}
    batch = {r["id"]: r for r in records(pass_dir, "run_batch")}
    if set(batch) != set(filings):
        raise ValueError(f"Missing filing results: {set(filings) - set(batch)}")
    attachments = {r["document"]: r for r in records(pass_dir, "audit_attachments")}
    if missing := set(snapshot["stored_audit_attachments"]) - set(attachments):
        raise ValueError(f"Missing attachment results: {missing}")

    field_totals, attachment_totals = Counter(), Counter()
    evidence = []
    for doc in sorted(attachments.values(), key=lambda r: (r["year"], r["company"], r["document"])):
        year = doc["year"] if doc["source"] == "attachment" else "상장 전 등 캐시"
        state = "실행 오류" if doc.get("error") else "재무상태표·손익계산서 읽음" if all(doc["statementRows"].values()) else "일부 표 확인 필요"
        attachment_totals[(year, state)] += 1
        for field in doc["fields"]:
            status = field["status"]
            field_totals[(year, status)] += 1
            evidence.append([doc["document"], doc["filing"], doc["company"], doc["market"], doc["scope"], doc["source"],
                             doc["closing"], doc["sourceClosing"], state, field["field"], status, field.get("label"),
                             field.get("currentBlank"), field.get("reason"), field.get("table"), field.get("row"),
                             " / ".join(field.get("sourceLabels", []))])
        if not doc["fields"]:
            evidence.append([doc["document"], doc["filing"], doc["company"], doc["market"], doc["scope"], doc["source"],
                             doc.get("closing"), doc.get("sourceClosing"), state, "", "", "", "", doc.get("error"), "", "", ""])
    export(pass_dir / "첨부별 계정 식별 결과.csv",
           ["첨부 문서", "접수번호", "회사", "시장", "재무제표 범위", "출처", "도구 결산일", "원문에서 읽은 결산일",
            "표 읽기", "공시 계정", "계정 판정", "도구가 읽은 원문 라벨", "당기 값 읽기 불가", "검토 사유", "표 순서", "행 순서", "구성 라벨"],
           evidence)

    references = existing_labels()
    body_status, reference_status = Counter(), Counter()
    diffs, periods = [], []
    alias = {"지배기업 소유주지분 순이익": "지배기업소유주지분순이익", "비지배지분 제외 자본총계": "비지배지분제외자본총계"}
    for fid, r in batch.items():
        for item in r["items"]:
            if item["status"] in ("miss", "excluded") or item.get("category") == "no_prior_period":
                continue
            label = item.get("label") or ""
            category = item.get("category")
            scope, field = item["item"].split(".", 1)
            period = item_key(item)[1]
            label_state = ("과거 보고서 미반영" if category == "prior_input_missing"
                           else "올해 보고서 참고" if category == "prior_fallback"
                           else "계정 확인" if label and item["status"] in ("ok", "bad")
                           else "후보 행 있음" if label
                           else "하단 산식" if scope == "unit" and re.search(r"률|산식|초과", item.get("reason", ""))
                           else "확인 필요")
            body_status[(r["year"], scope == "unit", period, label_state)] += 1
            periods.append([fid, r["name"], r["market"], r["year"], item["item"], period, label_state,
                            label, category, item.get("drt"), item.get("reason")])
            if period != "T" or not label or scope == "unit":
                continue
            key = ("main" if scope == "sep" else scope) + "." + alias.get(field, field)
            reference = references.get((fid, key))
            if not reference:
                continue
            rscope, ref_key, stmt, ctx, ref_label, quality = reference
            if rscope != scope or (filings[fid]["docs"].get(scope) or {}).get("key") != ref_key:
                continue
            same = normalize(label) == normalize(ref_label)
            reference_status[(r["year"], same)] += 1
            if not same:
                diffs.append([fid, r["name"], r["year"], item["item"], label, ref_label, ref_key, stmt, ctx, quality, category, item.get("reason")])
    export(pass_dir / "공시 항목별 검증 결과.csv",
           ["접수번호","회사","시장","접수연도","공시 계정","기간","라벨 확인 상태","찾은 라벨","판정 사유 코드","근거 보고서","사유"], periods)
    export(pass_dir / "기존 행 위치 자료와 다른 라벨.csv",
           ["접수번호","회사","접수연도","공시 계정","도구 라벨","기존 라벨","첨부 문서","기존 재무제표","기존 행 문맥","기존 근거 유형","판정 사유 코드","사유"], diffs)

    tested = {fid: r for fid, r in batch.items() if r["year"] >= "2024"}
    groups = collect_cases(tested, SPEC, [])
    descriptions = {s["id"]: s["title"] for s in SPEC["separate"]}
    classification = []
    for topic, items in groups.items():
        for row in items:
            item = row["item"]
            classification.append([topic, descriptions.get(topic, topic), row["id"], row["name"], row["market"], row["account"],
                                   row["period"], item.get("label"), item.get("drt"), item.get("reason")])
    export(pass_dir / "안내 사례 전수 목록.csv",
           ["유형 코드","안내 유형","접수번호","회사","시장","공시 계정","기간","라벨","근거 보고서","검토 사유"], classification)
    export(pass_dir / "PDF 첨부 목록.csv", ["첨부 문서","파일 순서","범위","수집 상태"],
           [[r["document"], r["index"], r["scope"], r["status"]] for r in snapshot["files"]])
    report = {
        "snapshot": snapshot["recorded_at"], "filings": snapshot["filings_by_year"], "stored_attachments": len(snapshot["stored_audit_attachments"]),
        "unique_attachments": len(attachments), "pdf_files": len(snapshot["files"]),
        "attachment_states": [[year, state, count] for (year, state), count in sorted(attachment_totals.items())],
        "attachment_fields": [[year, status, count] for (year, status), count in sorted(field_totals.items())],
        "filing_item_states": [[year, "하단" if unit else "상단", period, state, count]
                               for (year, unit, period, state), count in sorted(body_status.items())],
        "existing_label_comparisons": [[year, same, count] for (year, same), count in sorted(reference_status.items())],
        "case_types": [[topic, descriptions.get(topic, topic), len(items), len({r["id"] for r in items})] for topic, items in sorted(groups.items())],
        "batch_errors": [{k:r[k] for k in ("id", "name", "error")} for r in batch.values() if r.get("error")],
        "attachment_errors": [{k:r[k] for k in ("document", "company", "error")} for r in attachments.values() if r.get("error")],
    }
    (pass_dir / "audit-summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for key in ("snapshot", "filings", "stored_attachments", "unique_attachments", "pdf_files", "attachment_states",
                "attachment_fields", "existing_label_comparisons", "case_types", "batch_errors", "attachment_errors"):
        print(key, report[key])


if __name__ == "__main__":
    main(*(Path(x).resolve() for x in sys.argv[1:3]))
