"""원본·개선판 배치 결과(out/results_*.jsonl)를 연도·시장별로 집계하고 차이를 CSV로 남긴다.

    python audit_disclosure/logs/yoo_validation/analyze.py
출력: out/summary.json, out/summary.md, out/diff_ok_to_issue.csv, out/changes.csv, out/ledger_regression.csv
"""
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

WORK = Path(__file__).resolve().parent
OUT = WORK / "out"
ROOT = WORK.parents[2]
NAMES = {"orig": "원본", "new": "개선판"}
KQ_UNIT = {
    "70567-34": "자본잠식률 T", "70567-35": "자본잠식률 T-1", "70567-36": "자기자본(비지배 제외) T", "70567-37": "자기자본(비지배 제외) T-1",
    "70567-38": "자본금 T", "70567-39": "자본금 T-1", "70567-40": "세전손실률 T", "70567-41": "세전손실률 T-1", "70567-42": "세전손실률 T-2",
    "70567-46": "세전계속사업손실 T", "70567-47": "세전계속사업손실 T-1", "70567-48": "세전계속사업손실 T-2",
    "70567-52": "자기자본(비지배 포함) T", "70567-53": "자기자본(비지배 포함) T-1", "70567-54": "자기자본(비지배 포함) T-2",
    "70567-55": "영업손실 T", "70567-56": "영업손실 T-1", "70567-57": "영업손실 T-2", "70567-58": "영업손실 T-3", "70567-59": "영업손실 T-4",
    "70567-60": "손상차손 50% 의심",
    "91567-35": "자본잠식률 T", "91567-36": "자본잠식률 T-1", "91567-37": "자본총계(비지배 제외) T", "91567-38": "자본총계(비지배 제외) T-1",
    "91567-39": "자본금 T", "91567-40": "자본금 T-1",
}
UNIT_PERIOD = {k: v.rsplit(" ", 1)[1] if v.rsplit(" ", 1)[1].startswith("T") else "-" for k, v in KQ_UNIT.items()}
CATEGORY = {
    "ok": "일치", "bad": "불일치", "unresolved": "계정 미확정", "finance_exception": "금융업 예외",
    "prior_input_missing": "과거 보고서 검증 미반영", "history_conflict": "과거 공시와 값이 다름(판단 불가)", "no_prior_period": "직전 결산기간 없음",
    "refixing": "리픽싱 확인", "value_unreadable": "값 해석 불가", "impairment_suspect": "손상차손 의심", "miss": "공시값 없음",
    "excluded": "연결 대상 아님", "no_attachment": "첨부 없음", "statement_missing": "재무제표 읽기 실패", "period_mismatch": "첨부 결산일 불일치",
    "substitute_mismatch": "납입자본 구성 확인", "pdf_only": "PDF 전용 첨부", "foreign_currency": "외화 표시 재무제표",
    "sign_convention": "손익 부호 표기 확인",
}


def load(version):
    path = OUT / f"results_{version}.jsonl"
    return {r["id"]: r for r in map(json.loads, path.open(encoding="utf-8"))}


def category(item):
    s = item["status"]
    if item.get("category") == "no_prior_period":
        return "no_prior_period"
    if s in ("ok", "bad", "miss", "excluded"):
        return s
    if s == "warn":
        return item.get("category") or "unresolved"
    return s


def item_key(item):
    return item["item"], item["period"] or UNIT_PERIOD.get(item["item"][5:], "-")


def attachment_reason(r):
    d = r["docs"]
    if d.get("sep") != "ok" and d.get("etc") == "ok":
        return "PDF 전용 첨부"
    if d.get("sep") != "ok" and d.get("con") != "ok":
        return "첨부 없음"
    if d.get("sep") in ("no_table", "not_converted") or d.get("con") in ("no_table", "not_converted"):
        return "재무제표 표 없음"
    if r.get("conRequired") and d.get("con") != "ok":
        return "연결 첨부 없음"
    return ""


def norm(label):
    return re.sub(r"[\s\-·ㆍ:：\[\]()（）]", "", str(label or ""))


def summarize(results):
    by = defaultdict(Counter)
    for r in results.values():
        g = (r["year"], r["market"])
        by[g]["공시"] += 1
        reason = attachment_reason(r)
        if reason:
            by[g]["첨부:" + reason] += 1
        for item in r["items"]:
            c = category(item)
            if reason in ("PDF 전용 첨부", "첨부 없음") and c not in ("ok", "bad", "miss", "excluded"):
                c = "pdf_only" if reason == "PDF 전용 첨부" else "no_attachment"
            by[g]["항목"] += 1
            by[g][c] += 1
            if item.get("category") == "prior_fallback":
                by[g]["prior_fallback"] += 1
            if c in ("ok", "bad"):
                by[g]["비교 가능"] += 1
    return by


def main():
    orig, new = load("orig"), load("new")
    filings = {x["id"]: x for x in json.loads((WORK / "filings.json").read_text(encoding="utf-8"))}
    summary = {v: {f"{y}|{m}": dict(c) for (y, m), c in sorted(summarize(res).items())} for v, res in (("orig", orig), ("new", new))}

    # 항목별 전이
    transitions = Counter()
    diff_rows, change_rows = [], []
    gained, corrected, relabeled_same = Counter(), Counter(), Counter()
    for fid, rn in new.items():
        ro = orig.get(fid)
        if not ro:
            continue
        old_items = {item_key(i): i for i in ro["items"]}
        for i in rn["items"]:
            k = item_key(i)
            o = old_items.get(k)
            co, cn = (category(o) if o else "absent"), category(i)
            transitions[(rn["market"], co, cn)] += 1
            base = {"접수번호": fid, "회사": rn["name"], "시장": "코스닥" if rn["market"] == "K" else "유가", "접수연도": rn["year"],
                    "계정": i["item"], "기간": k[1], "기존 판정": CATEGORY.get(co, co), "개선 판정": CATEGORY.get(cn, cn),
                    "기존 근거 행": (o or {}).get("label") or "", "개선 근거 행": i.get("label") or "",
                    "개선 근거 보고서": i.get("drt") or "", "근거 위치(표·행)": f"{i.get('ti', '')}-{i.get('ri', '')}" if i.get("ti") is not None else str(i.get("row") or ""),
                    "공시값": i.get("draft") or (o or {}).get("draft") or "", "개선 원문값": i.get("value") if i.get("value") is not None else "",
                    "기존 원문값": (o or {}).get("value") if (o or {}).get("value") is not None else "", "개선 사유": i.get("reason") or "",
                    "DART": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={fid}"}
            if co == "ok" and cn not in ("ok", "miss", "excluded", "no_prior_period"):
                if cn == "prior_input_missing":
                    kind = CATEGORY[cn]
                elif cn == "bad" and k[1] != "T" and "공시값과 같음" in (i.get("reason") or ""):
                    kind = "과거 보고서 당기값 ≠ 올해 전기 비교표시(재작성 등)"
                elif norm(o.get("label")) != norm(i.get("label")) and cn in ("bad",):
                    kind = "다른 행 선택"
                else:
                    kind = CATEGORY.get(cn, cn)
                diff_rows.append({"유형": kind, **base})
            if co in ("unresolved", "absent") and cn in ("ok", "bad") and k[1] in ("T", "-") or (co == "unresolved" and cn in ("ok", "bad")):
                gained[(rn["market"], i["item"])] += 1
            if co in ("ok", "bad") and cn in ("ok", "bad") and k[1] in ("T", "-") and norm(o.get("label")) != norm(i.get("label")):
                if co == "bad" and cn == "ok":
                    corrected[(rn["market"], i["item"])] += 1
                    change_rows.append({"유형": "잘못된 행 교정(불일치→일치)", **base})
                elif co == cn:
                    relabeled_same[(rn["market"], i["item"])] += 1
                else:
                    change_rows.append({"유형": f"행 변경({CATEGORY[co]}→{CATEGORY[cn]})", **base})
            elif co in ("unresolved",) and cn in ("ok", "bad"):
                change_rows.append({"유형": f"새로 잡힌 계정({CATEGORY[cn]})", **base})

    fields = ["유형", "접수번호", "회사", "시장", "접수연도", "계정", "기간", "기존 판정", "개선 판정", "기존 근거 행", "개선 근거 행",
              "개선 근거 보고서", "근거 위치(표·행)", "공시값", "기존 원문값", "개선 원문값", "개선 사유", "DART"]
    for name, rows in (("diff_ok_to_issue.csv", diff_rows), ("changes.csv", change_rows)):
        with (OUT / name).open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fields)
            w.writeheader()
            w.writerows(sorted(rows, key=lambda r: (r["유형"], r["접수번호"], r["계정"], r["기간"])))

    # 원장 회귀검증
    ledger = [json.loads(line) for line in (ROOT / "audit_disclosure/review/llm_adjudications.jsonl").open(encoding="utf-8")]
    expect = {"verified_row": {"ok"}, "difference": {"bad"}, "mapped_difference": {"bad"}, "wrong_account_value": {"bad"},
              "reported_total": {"finance_exception"}, "verified_sum": {"finance_exception"},
              "verified_adjustment": {"refixing", "ok"}, "mapped_adjustment": {"refixing", "ok"}}
    led_rows = []
    for e in ledger:
        fid, key, per = e["id"].split(":")
        market = filings[fid]["market"]
        target = ledger_item(key, per, market)
        r = new.get(fid)
        item = next((i for i in r["items"] if item_key(i) == target), None) if r and target else None
        c = category(item) if item else "absent"
        label_ok = bool(item) and norm(e.get("label")) == norm(item.get("label")) if e.get("label") else None
        good = c in expect.get(e["decision"], set())
        led_rows.append({"검토 ID": e["id"], "회사": filings[fid]["name"], "원장 판정": e["decision"], "원장 레이블": e.get("label", ""),
                         "화면 항목": "|".join(target) if target else "", "개선 판정": CATEGORY.get(c, c), "개선 레이블": (item or {}).get("label") or "",
                         "레이블 일치": "" if label_ok is None else ("예" if label_ok else "아니오"), "기대 판정 충족": "예" if good else "아니오",
                         "사유": (item or {}).get("reason", "")})
    with (OUT / "ledger_regression.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, list(led_rows[0]))
        w.writeheader()
        w.writerows(led_rows)

    result = {"summary": summary, "transitions": {f"{m}|{a}|{b}": n for (m, a, b), n in sorted(transitions.items())},
              "gained": {f"{m}|{k}": n for (m, k), n in sorted(gained.items())},
              "corrected": {f"{m}|{k}": n for (m, k), n in sorted(corrected.items())},
              "relabeled_same_result": {f"{m}|{k}": n for (m, k), n in sorted(relabeled_same.items())},
              "diff_types": dict(Counter(r["유형"] for r in diff_rows)),
              "change_types": dict(Counter(r["유형"] for r in change_rows)),
              "ledger": dict(Counter((r["원장 판정"], r["기대 판정 충족"]) .__str__() for r in led_rows))}
    (OUT / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    write_markdown(result)
    print(json.dumps({k: result[k] for k in ("diff_types", "change_types", "ledger")}, ensure_ascii=False, indent=1))


def ledger_item(key, per, market):
    kq = market == "K"
    if key.startswith(("con.", "main.")):
        sec = "con" if key.startswith("con.") else "sep"
        name = key.split(".", 1)[1]
        name = {"지배기업소유주지분순이익": "지배기업 소유주지분 순이익", "비지배지분제외자본총계": "비지배지분 제외 자본총계"}.get(name, name)
        return (f"{sec}.{name}", per)
    unit = None
    if key.startswith("cap_impair.자기자본") or key.startswith("cap_impair.자본총계"):
        unit = ("70567-36", "70567-37") if kq else ("91567-37", "91567-38")
    elif key == "cap_impair.자본금":
        unit = ("70567-38", "70567-39") if kq else ("91567-39", "91567-40")
    elif key == "pretax_loss.법인세비용차감전계속사업손실":
        unit = ("70567-46", "70567-47", "70567-48")
    elif key.startswith("pretax_loss.자기자본"):
        unit = ("70567-52", "70567-53", "70567-54")
    elif key.startswith("op_loss."):
        unit = ("70567-55", "70567-56", "70567-57", "70567-58", "70567-59")
    if not unit:
        return None
    idx = 0 if per == "T" else int(per.split("-")[1])
    dp = unit[idx]
    return (f"unit.{dp}", UNIT_PERIOD[dp])


def write_markdown(result):
    lines = ["# Yoo HTML 원본·개선판 전체 검증 집계", ""]
    cols = ["공시", "첨부:PDF 전용 첨부", "첨부:첨부 없음", "첨부:연결 첨부 없음", "항목", "pdf_only", "비교 가능", "ok", "bad", "unresolved",
            "finance_exception", "prior_input_missing", "history_conflict", "prior_fallback", "no_prior_period", "statement_missing", "period_mismatch", "substitute_mismatch", "foreign_currency", "refixing", "impairment_suspect", "value_unreadable", "miss"]
    head = ["공시", "PDF 전용 공시", "첨부 없음", "연결 첨부 없음", "검증 항목", "PDF 전용 항목", "비교 가능", "일치", "불일치", "계정 미확정", "금융업 예외",
            "과거 보고서 검증 미반영", "(일치·불일치 중) 전기 열 대체 비교", "직전 결산기간 없음", "재무제표 읽기 실패", "첨부 결산일 불일치", "납입자본 구성 확인", "외화 표시", "리픽싱 확인", "손상차손 의심", "값 해석 불가", "공시값 없음"]
    for v in ("orig", "new"):
        lines += [f"## {NAMES[v]}", "", "| 연도·시장 | " + " | ".join(head) + " |", "|" + "---|" * (len(head) + 1)]
        tot = Counter()
        for g, c in result["summary"][v].items():
            y, m = g.split("|")
            tot.update(c)
            lines.append(f"| {y} {'코스닥' if m == 'K' else '유가'} | " + " | ".join(f"{c.get(k, 0):,}" for k in cols) + " |")
        lines.append("| **합계** | " + " | ".join(f"**{tot.get(k, 0):,}**" for k in cols) + " |")
        lines.append("")
    (OUT / "summary.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
