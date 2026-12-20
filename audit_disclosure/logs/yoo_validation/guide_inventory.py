"""Generate the complete per-topic case inventory from the improved batch snapshot."""
import csv
import json
from collections import defaultdict

from analyze import KQ_UNIT, OUT, attachment_reason, item_key

PERIODS = {"T": "당해", "T-1": "직전", "T-2": "2년 전", "T-3": "3년 전", "T-4": "4년 전", "-": "—", "": ""}
# 기간에 따라 결과가 달라지는 유형. 그 밖의 유형은 '어느 행인가'의 문제라, 공시 본문 칸은 당기·전기가 올해 감사보고서의
# 같은 행에서 나오므로 기간을 표시하지 않고 한 건으로 합친다(하단 검증표의 과거 칸은 그 해 공시와 대조하므로 기간을 둔다).
PERIOD_TOPICS = {"blank", "history_conflict", "prior_input_missing", "prior_choice", "refixing_note", "restated", "fallback",
                 "balance", "impairment_note"}
KNOWN_PRIOR_CHOICE = ("20260330900707", "unit.70567-47", "T-1")
REFERENCE_TOPICS = {"amount_difference", "restated", "fallback", "prior_input_missing", "blank", "unreadable", "fx", "impairment_note", "history_conflict"}
TOPIC_NOTES = {
    "finance": "수익 구성 확인", "capital_note": "납입자본 후보 · 자본금 주석 확인",
    "capital_missing": "자본금 주석 확인", "fin_format": "업종별 손익계산서 확인",
    "period": "첨부 결산일 확인", "fallback": "올해 감사보고서의 전기 표기",
    "prior_input_missing": "해당 연도 보고서가 이번 검증 자료에 포함되지 않음", "prior_choice": "공시에 적힌 기준 연도 확인",
    "refixing_note": "세전손실 행 · 리픽싱 주석 확인", "impairment_note": "기타비용 행 · 손상차손 주석 확인",
    "split": "계속영업·중단영업 귀속 행 확인", "ci_only": "당기순이익 귀속 근거 확인",
    "ambiguous": "동일 이름 후보 · 행 위치 확인", "balance": "재무상태표 총계 행 확인",
    "blank": "라벨이 표시된 경우 해당 기간의 금액 칸 확인",
    "equity_parent": "지배기업 귀속 또는 비지배지분 행 확인", "label": "회사의 계정 표기 확인",
    "data_gap": "재무제표 표 인식 확인", "pdf": "PDF 원문에서 확인",
    "attachment_missing": "첨부 보고서 필요",
    "history_conflict": "그 해 공시 값과 다름 · 감사보고서로 판단 불가",
}


def readable_account(account):
    scope, label = account.split(".", 1)
    if scope == "unit":
        return "하단 · " + KQ_UNIT.get(label, label).split(" T", 1)[0]
    return ("연결" if scope == "con" else "별도") + " · " + label


def original_value(value):
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def label_evidence(item, topic=None):
    item = item or {}
    label = item.get("label") or ""
    category = item.get("category")
    if topic in TOPIC_NOTES:
        return TOPIC_NOTES[topic], label
    if category == "prior_fallback":
        return "올해 감사보고서의 전기 표기", label
    if category == "finance_exception":
        return "수익 구성 확인", ""
    if category in ("refixing", "impairment_suspect"):
        return "대응 행 · 주석 확인" if label else "주석 확인", label
    if category == "unresolved":
        return "후보 라벨" if label else "라벨 확인 필요", label
    if label:
        return "대응 라벨", label
    if item.get("item", "").startswith("unit."):
        return "상단 계정 또는 하단 산식 확인", ""
    return "라벨 확인 필요", ""


def report_caption(ref):
    if not ref:
        return ""
    scope, _, date = ref.partition("@")
    if scope not in ("con", "sep"):
        return ref
    return ("연결" if scope == "con" else "별도") + (f" · {date} 결산" if date else " · 공시 첨부")


def collect_cases(results, spec, built):
    topics = {topic.get("code"): topic["id"] for topic in spec["separate"] if topic.get("code")}
    examples = {(case["filing"], case["item"], case["period"]): case["href"] for case in built}
    with (OUT / "special_cases.csv").open(encoding="utf-8-sig", newline="") as file:
        special = {(row["접수번호"], row["항목"], row["기간"]): row["유형코드"] for row in csv.DictReader(file)}
    records = defaultdict(list)
    for result in results.values():
        filing = result["id"]
        attachment = attachment_reason(result)
        is_pdf = attachment == "PDF 전용 첨부"
        for item in result["items"]:
            status, category = item["status"], item.get("category")
            account, period = item_key(item)
            reason = item.get("reason") or ""
            key = (filing, account, period)
            if category == "prior_fallback":
                topic = "fallback"
            elif status == "bad":
                if key == KNOWN_PRIOR_CHOICE:
                    topic = "prior_choice"
                elif period not in ("T", "-") and "공시값과 같음" in reason:
                    topic = "restated"
                else:
                    topic = "amount_difference"
            elif status == "warn":
                if is_pdf:
                    topic = "pdf"
                elif category == "prior_input_missing":
                    topic = "prior_input_missing"
                elif category == "history_conflict":
                    topic = "history_conflict"
                elif category == "statement_missing":
                    topic = "data_gap"
                elif category == "no_attachment":
                    topic = "attachment_missing"
                else:
                    code = special.get((filing, item["item"], item["period"] or ""))
                    topic = topics.get(code, "label")
            else:
                continue
            records[topic].append({
                "id": filing, "name": result["name"], "year": result["year"], "market": result["market"],
                "account": account, "period": period, "item": item,
                "source": examples.get(key, ""),
            })
    for topic, collection in records.items():
        if topic in PERIOD_TOPICS:
            continue
        merged = {}
        for row in sorted(collection, key=lambda r: PERIOD_ORDER.get(r["period"], 9)):
            if row["account"].startswith(("con.", "sep.")):
                key = (row["id"], row["account"])
                if key in merged:
                    continue
                merged[key] = {**row, "period": ""}
            else:
                merged[(row["id"], row["account"], row["period"])] = row
        records[topic] = list(merged.values())
    for collection in records.values():
        collection.sort(key=lambda row: (row["name"], row["id"], row["account"], row["period"]))
    return records


PERIOD_ORDER = {"T": 0, "-": 0, "T-1": 1, "T-2": 2, "T-3": 3}


def collapse_repeats(records):
    """같은 회사의 같은 유형은 대표 사례 한 줄만 남기고, 나머지는 '같은 유형 N건' 설명으로 묶는다.
    대표: 안내서 예시로 쓴 행 → 당기 → 최근 공시 순."""
    shown = {}
    for topic, rows in records.items():
        groups = {}
        for row in rows:
            groups.setdefault(row["name"], []).append(row)
        picked = []
        for name, group in groups.items():
            group.sort(key=lambda r: (not r["source"], PERIOD_ORDER.get(r["period"], 9), -int(r["id"][:8])))
            rep = dict(group[0])
            if len(group) > 1:
                years = sorted({r["year"] for r in group})
                span = years[0] + "년" if len(years) == 1 else f"{years[0]}~{years[-1]}년"
                accounts = {}
                for r in group:
                    accounts.setdefault(readable_account(r["account"]), set()).add(PERIODS.get(r["period"], r["period"]))
                what = ", ".join(a + (f"({'·'.join(sorted(p - {''}, key=lambda x: list(PERIODS.values()).index(x) if x in PERIODS.values() else 9))})" if p - {''} else "")
                                 for a, p in list(accounts.items())[:3])
                if len(accounts) > 3:
                    what += f" 외 {len(accounts) - 3}개 계정"
                rep["same"] = f"같은 유형 {len(group)}건을 한 줄로 묶음 · {span} 공시 {len({r['id'] for r in group})}건 · {what}"
            picked.append(rep)
        picked.sort(key=lambda row: (row["name"], row["id"]))
        shown[topic] = picked
    return shown


def write_inventory(out, records, full=None):
    """Dictionary-encode each column across the rows. The offline guide loads the file on first use."""
    words = {}

    def index(text):
        if text not in words:
            words[text] = len(words)
        return words[text]

    grouped = {}
    for topic, rows in records.items():
        grouped[topic] = []
        for row in rows:
            item = row["item"]
            state, label = label_evidence(item, topic)
            grouped[topic].append([index(original_value(value)) for value in (
                row["name"], row["id"], row["year"], "코스닥" if row["market"] == "K" else "유가",
                readable_account(row["account"]), PERIODS.get(row["period"], row["period"]), state,
                label, report_caption(item.get("drt")), row["source"], row.get("detail", ""), row.get("same", ""),
            )])
    encoded = json.dumps({"words": list(words), "groups": grouped}, ensure_ascii=False, separators=(",", ":"))
    asset = out / "assets" / "case-inventory-data.js"
    asset.parent.mkdir(parents=True, exist_ok=True)
    asset.write_text(f"window.YooCaseData={encoded};\n", encoding="utf-8")

    def totals(rows):
        return {"items": len(rows), "filings": len({r["id"] for r in rows}), "companies": len({r["name"] for r in rows})}

    full = full or records
    return {
        key: {**totals(rows), "markets": {market: totals([r for r in rows if r["market"] == market]) for market in ("Y", "K")}}
        for key, rows in full.items()
    }
