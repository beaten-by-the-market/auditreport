"""개선판 결과에서 로직으로 자동 판정하지 않고 '별도로 보는' 건을 유형별로 추린다.

    python audit_disclosure/logs/yoo_validation/classify_special.py
출력: out/special_cases.csv (항목별), out/special_summary.json (유형별 건수·회사 수·반복 회사)
"""
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

WORK = Path(__file__).resolve().parent
OUT = WORK / "out"

TYPES = [
    # (코드, 이름, 판별 함수(item, rec, reason))
    ("pdf", "PDF로만 첨부된 감사보고서", lambda i, r, s: r["docs"].get("sep") != "ok" and r["docs"].get("etc") == "ok"),
    ("data_gap", "검증에서 재무제표 표를 읽지 못함", lambda i, r, s: i.get("category") == "statement_missing"),
    ("finance", "금융업: 여러 수익을 더해야 하는 매출액", lambda i, r, s: i.get("category") == "finance_exception"),
    ("fx", "외화(USD 등)로 작성된 재무제표", lambda i, r, s: i.get("category") == "foreign_currency"),
    ("capital_note", "자본금이 재무상태표에 없고 납입자본으로 묶여 표시", lambda i, r, s: i.get("category") == "substitute_mismatch"),
    ("period", "첨부 감사보고서의 결산일이 공시 결산기간과 다름", lambda i, r, s: i.get("category") == "period_mismatch"),
    ("refixing", "리픽싱 평가손실 제외(주석의 조정 금액 확인)", lambda i, r, s: i.get("category") == "refixing"),
    ("impairment", "손상차손 50% 의심(주석 확인)", lambda i, r, s: i.get("category") == "impairment_suspect"),
    ("split", "지배주주 순이익이 계속·중단영업 두 줄로만 표시", lambda i, r, s: "계속·중단" in s),
    ("ci_only", "총포괄이익의 귀속만 있고 비지배지분이 있음", lambda i, r, s: i["item"].endswith("지배기업 소유주지분 순이익") and "찾지 못했습니다" in s),
    ("ambiguous", "같은 이름의 행이 서로 다른 금액으로 반복", lambda i, r, s: "후보가" in s),
    ("balance", "재무상태표 검산(자산=부채+자본) 불일치", lambda i, r, s: "검산" in s),
    ("blank", "대응 행의 해당 기간 금액 칸이 비어 있음", lambda i, r, s: "금액이 없습니다" in s or "금액을 읽지 못했습니다" in s),
    ("equity_parent", "지배기업 귀속 자본을 특정할 수 없음", lambda i, r, s: "지배기업 귀속 자본" in s),
    ("unreadable", "값이나 단위를 해석할 수 없음", lambda i, r, s: i.get("category") == "value_unreadable"),
    ("sign_convention", "'손실(이익)' 표기라 손익 방향 확인", lambda i, r, s: i.get("category") == "sign_convention"),
    ("label", "회사 고유 계정명", lambda i, r, s: i.get("category") == "unresolved"),
]
EXTRA = {"capital_missing": "재무상태표에서 자본금 행을 특정하지 못함",
         "fin_format": "금융업(보험·증권·창투) 고유 서식"}
FIN = re.compile(r"은행|증권|보험|생명|화재|해상|금융|캐피탈|카드|투자|자산운용|코리안리")
CAPITAL_ITEMS = ("자본금", "70567-38", "70567-39", "91567-39", "91567-40")
NAMES = {code: name for code, name, _ in TYPES}
NAMES.update(EXTRA)


def main():
    rows, by_type = [], defaultdict(list)
    for line in (OUT / "results_new.jsonl").open(encoding="utf-8"):
        r = json.loads(line)
        for i in r["items"]:
            if i["status"] != "warn" or i.get("category") in ("prior_input_missing", "history_conflict"):
                continue
            reason = i.get("reason") or ""
            code = next((c for c, _, test in TYPES if test(i, r, reason)), "label")
            row = {"유형코드": code, "유형": NAMES[code], "접수번호": r["id"], "회사": r["name"], "고유번호": r["corp"],
                   "시장": "코스닥" if r["market"] == "K" else "유가", "접수연도": r["year"], "항목": i["item"],
                   "기간": i["period"] or "", "근거 행": i.get("label") or "", "사유": reason,
                   "DART": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r['id']}"}
            rows.append(row)
            by_type[code].append(row)
    # 계정 경고의 개수로 원문이나 표의 유무를 추정하지 않는다.
    for row in rows:
        if row["유형코드"] != "label":
            continue
        if row["항목"].endswith(CAPITAL_ITEMS):
            code = "capital_missing"
        elif FIN.search(row["회사"]):
            code = "fin_format"
        else:
            continue
        by_type["label"].remove(row)
        row["유형코드"], row["유형"] = code, NAMES[code]
        by_type[code].append(row)
    # 같은 회사·같은 유형이 여러 해 반복되면 회사 고유 서식으로 본다
    years = defaultdict(set)
    for row in rows:
        years[(row["유형코드"], row["고유번호"])].add(row["접수연도"])
    for row in rows:
        row["같은 유형 반복 연도 수"] = len(years[(row["유형코드"], row["고유번호"])])
    fields = ["유형코드", "유형", "접수번호", "회사", "고유번호", "시장", "접수연도", "항목", "기간", "근거 행", "같은 유형 반복 연도 수", "사유", "DART"]
    with (OUT / "special_cases.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fields)
        w.writeheader()
        w.writerows(sorted(rows, key=lambda x: (x["유형코드"], x["회사"], x["접수번호"], x["항목"])))
    summary = []
    for code, name in [(c, n) for c, n, _ in TYPES] + list(EXTRA.items()):
        items = by_type.get(code, [])
        companies = Counter(x["회사"] for x in items)
        recurring = sorted({x["회사"] for x in items if x["같은 유형 반복 연도 수"] >= 2})
        summary.append({"code": code, "name": name, "items": len(items), "filings": len({x["접수번호"] for x in items}),
                        "companies": len(companies), "recurring_companies": recurring,
                        "top": companies.most_common(12),
                        "examples": [{k: x[k] for k in ("접수번호", "회사", "항목", "기간", "근거 행", "사유")} for x in items[:5]]})
    (OUT / "special_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    for s in summary:
        print(f"{s['code']:14} 항목 {s['items']:5}  공시 {s['filings']:4}  회사 {s['companies']:4}  반복 회사 {len(s['recurring_companies']):3}  {s['name']}")


if __name__ == "__main__":
    main()
