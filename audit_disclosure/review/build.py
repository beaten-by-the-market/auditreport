"""Build the offline HTML for the human-review rows exported by s09."""

import argparse
import csv
import json
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from _common import LOGS, connect  # noqa: E402
from documents import fiscal_ends, render_body, render_statements  # noqa: E402
from prior import PriorAudits, compare_directly, direct_account_value, direct_value  # noqa: E402
from s08_label import FIELDS  # noqa: E402

ACCOUNT_PATTERNS = {
    "assets": r"자산(?:총계|합계)",
    "liabilities": r"부채(?:총계|합계)",
    "equity": r"자본(?:총계|합계)|소유주.*(?:자본|지분)|비지배지분",
    "equity_parent": r"소유주.*(?:자본|지분)|지배(?:기업|주주).*지분|비지배지분|자본총계",
    "capital": r"자본금|납입자본",
    "revenue": r"매출액|영업수익|보험.*수익|투자.*수익|이자수익|수수료수익|금융.*이익|외환.*이익|배당수익|^수익$",
    "op_income": r"영업이익|영업손실|영업손익",
    "pretax": r"법인세.*차감전|세전.*(?:이익|손실|손익)",
    "net_income": r"당기순(?:이익|손실|손익)",
    "net_income_parent": r"당기순(?:이익|손실|손익)|지배기업|지배주주|소유주|비지배지분|총포괄",
}

DECISIONS = {
    "verified_row": "재무제표 계정 일치",
    "verified_adjustment": "주석 조정값 일치",
    "verified_sum": "수익 합산 일치",
    "mapped_adjustment": "리픽싱 제외 손실 · 레이블 확인",
    "adjustment_review": "리픽싱 조정 레이블 검토 필요",
    "reported_total": "공시 합계 확인 · 재무제표 계정 미확정",
    "wrong_account_value": "공시 오기 · 대응 계정 확인",
    "mapped_difference": "대응 계정 확인 · 금액 차이",
    "difference": "대조 금액 차이",
    "unverified": "근거 확인 필요",
}
VERIFIED = {"verified_row", "verified_adjustment", "verified_sum"}
CLOSED = VERIFIED | {"mapped_adjustment"}
PRETAX_LOSS_RATE_AMOUNT = "pretax_loss.법인세비용차감전계속사업손실"
UPPER_ACCOUNTS = {
    "capital": "자본금",
    "equity": "자본총계",
    "equity_parent": "비지배지분제외자본총계",
    "pretax": "법인세비용차감전계속사업이익",
    "op_income": "영업이익",
}
VERIFICATION_METHODS = {
    "upper": "상단 레이블 재사용",
    "upper_less_nci": "상단 자본총계 재사용 · 비지배지분 추가",
    "supplement": "하단 별도 매핑",
    "refixing": "리픽싱 조정 레이블",
}


def dart_url(url):
    parts = urlsplit(url or "")
    return url if parts.scheme == "https" and parts.netloc == "dart.fss.or.kr" else None


def attachment_metadata(cur, rcp, dcm):
    if not rcp or not dcm:
        return {}
    cur.execute("""SELECT tbl_seq, stmt_kind, unit_raw, unit_scale, ccy FROM lb_stmt_table
                   WHERE att_rcp_no=%s AND att_dcm_no=%s""", (rcp, dcm))
    return {seq: (kind, unit, scale, ccy) for seq, kind, unit, scale, ccy in cur.fetchall()}


def verification_mapping(case, upper_rows, documents):
    field = case["field_key"]
    if not field.startswith(("cap_impair.", "pretax_loss.", "op_loss.")):
        return None
    if case["refixing"] in ("해당", "확인 필요"):
        return {"method": "refixing", "status": VERIFICATION_METHODS["refixing"]}
    prior = case.get("prior") or {}
    scope = prior.get("scope") or ("sep" if case["scope"].startswith("sep") else "con")
    account = FIELDS.get(field, (None, None, None))[2]
    if account == "equity_parent" and scope == "sep":
        account = "equity"
    if account not in UPPER_ACCOUNTS:
        return None
    prefix = "main" if scope == "sep" else "con"
    upper_field = f"{prefix}.{UPPER_ACCOUNTS[account]}"
    upper = upper_rows.get((upper_field, case["period"]))
    if case["period"] == "T-1":
        document = documents.get(prior.get("document"))
    else:
        document = documents.get(case["attachments"].get(scope))
    label = direct_value(document, upper_field, "T") if upper and upper[1] is not None else None
    method = "upper" if label else "supplement"
    non_controlling = None
    if not label and account == "equity_parent":
        total_field = "con.자본총계"
        total = upper_rows.get((total_field, case["period"]))
        if total and total[1] is not None:
            total_row = direct_value(document, total_field, "T")
            non_controlling = direct_account_value(document, "non_controlling", "BS", "T")
            if total_row and non_controlling and total_row["table"] == non_controlling["table"]:
                method = "upper_less_nci"
                upper_field, upper, label = total_field, total, total_row
    mapping = {"method": method, "status": VERIFICATION_METHODS[method]}
    if label:
        item_raw, form_value = upper
        mapping.update(upper_field=upper_field, upper_label=(item_raw or UPPER_ACCOUNTS[account]).strip().lstrip("- "),
                       upper_amount=format(form_value, "f"), scope=scope, url=document["url"], audit=label)
    if method == "upper_less_nci":
        mapping["non_controlling"] = non_controlling
        difference = Decimal(label["amount"]) - Decimal(non_controlling["amount"])
        mapping["derived_amount"] = format(difference, "f")
    return mapping


def build_cases(cur, shortlist, fetch_prior=False):
    data = {"cases": [], "forms": {}, "attachments": {}}
    cases_by_filing = defaultdict(list)
    archive = PriorAudits(cur, fetch_prior)
    for item in shortlist:
        key = (item["rcept_no"], item["field_key"], item["period"])
        cur.execute("""SELECT f.corp_code, f.stock_code, f.report_nm, f.rcept_dt, f.rcept_no_new,
                              b.viewer_url, l.basis, l.stmt_expect, l.reason, l.ds_value, l.form_value
                       FROM lb_label l JOIN au_filing f USING (rcept_no)
                       LEFT JOIN au_body b ON b.rcept_no=f.rcept_no_new
                       WHERE l.rcept_no=%s AND l.field_key=%s AND l.period=%s""", key)
        corp, stock, name, date, body, url, scope, expected, reason, ds, form_value = cur.fetchone()
        cur.execute("""SELECT item_raw, period, col_raw, value_text, tbl_seq, row_seq
                       FROM au_body_field WHERE rcept_no=%s AND field_key=%s
                       ORDER BY tbl_seq, row_seq, val_seq""", (body, key[1]))
        form_rows = [
            {"label": label, "period": period, "column": col, "value": value, "table": tbl, "row": row}
            for label, period, col, value, tbl, row in cur.fetchall()
        ]
        refixing = None
        if key[1] == PRETAX_LOSS_RATE_AMOUNT:
            tables = tuple({row["table"] for row in form_rows if row["period"] == key[2]})
            if tables:
                cur.execute("""SELECT value_text FROM au_body_field
                               WHERE rcept_no=%s AND period=%s AND tbl_seq IN %s AND field_key LIKE %s""",
                            (body, key[2], tables, "%리픽싱%평가손실%제외여부%"))
                flags = {"".join(value.split()) for value, in cur.fetchall() if value}
                if flags in ({"해당"}, {"미해당"}):
                    refixing = flags.pop()
                elif flags:
                    refixing = "확인 필요"
        cur.execute("""SELECT doc_kind, tbl_seq, row_seq, col_period, label_raw, cell_text, unit_scale, unit_flag
                       FROM lb_cand WHERE rcept_no=%s AND field_key=%s AND period=%s ORDER BY cand_seq LIMIT 10""", key)
        candidates = [
            {"scope": doc, "table": tbl, "row": row, "period": period, "label": label, "value": value,
             "unit": {1: "원", 1000: "천원", 10**6: "백만원"}.get(scale, "") if unit_flag != "fx" else ""}
            for doc, tbl, row, period, label, value, scale, unit_flag in cur.fetchall()
        ]
        places = []
        for name_key in ("rule", "review"):
            if item[f"{name_key}_doc"]:
                places.append({"by": name_key, "scope": item[f"{name_key}_doc"],
                               "table": int(item[f"{name_key}_tbl"]), "row": int(item[f"{name_key}_row"])})
        account = FIELDS.get(item["field_key"], (None, None, None))[2]
        case = {
            **item, "id": ":".join(key), "corp_code": corp, "stock": stock, "report": name, "date": date, "scope": scope,
            "expected": expected, "rule_reason": reason, "ds": format(ds, "f") if ds is not None else None,
            "form_number": format(form_value, "f") if form_value is not None else None,
            "detailed_label": next((r["label"].strip().lstrip("- ") for r in form_rows if r["label"] and r["period"] == key[2]), key[1]),
            "form_rows": form_rows, "candidates": candidates, "places": places, "form_id": body, "refixing": refixing,
            "account_pattern": ACCOUNT_PATTERNS.get(account, ""),
            "body_url": dart_url(url) or f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={body or key[0]}",
        }
        data["cases"].append(case)
        cases_by_filing[key[0]].append(case)

    for rno, cases in cases_by_filing.items():
        body = cases[0]["form_id"]
        if body not in data["forms"]:
            cur.execute("SELECT html_gz FROM au_body WHERE rcept_no=%s AND status='ok'", (body,))
            if row := cur.fetchone():
                data["forms"][body] = render_body(row[0])
        cur.execute("""SELECT a.att_kind, a.att_rcp_no, a.att_dcm_no, a.url, d.html_gz
                       FROM au_attach a JOIN au_attach_doc d USING (att_rcp_no, att_dcm_no)
                       WHERE a.rcept_no=%s AND a.att_kind IN ('con','sep') AND a.status='ok' AND d.status='ok'""", (rno,))
        attachments = {}
        prior_dates = {}
        past_cases = [case for case in cases if case["period"] == "T-1"]
        for scope, rcp, dcm, url, blob in cur.fetchall():
            metadata = attachment_metadata(cur, rcp, dcm)
            cited = {p["table"] for case in cases for p in [*case["places"], *case["candidates"]] if p["scope"] == scope}
            doc_id = f"{rno}:{scope}"
            document = render_statements(blob, metadata, cited)
            data["attachments"][doc_id] = {**document, "url": dart_url(url)}
            attachments[scope] = doc_id
            if past_cases:
                dates = fiscal_ends(blob)
                if len(dates) == 2:
                    prior_dates[scope] = dates[1]
        for case in cases:
            case["attachments"] = attachments
        checked = {}
        for case in past_cases:
            scope = "sep" if case["scope"].startswith("sep") else "con"
            if case["scope"].endswith("pref") and scope not in attachments:
                scope = "sep" if scope == "con" else "con"
            closing = prior_dates.get(scope)
            case["prior"] = {"closing": closing.isoformat() if closing else None, "document": None, "scope": scope}
            if not closing:
                continue
            if scope not in checked:
                checked[scope] = archive.find_for_review(case["corp_code"], closing, case["date"], scope)
            source = checked[scope]
            if not source:
                continue
            doc_id = f"prior:{source['url']}"
            if doc_id not in data["attachments"]:
                metadata = attachment_metadata(cur, source["rcp"], source["dcm"])
                document = render_statements(source["blob"], metadata, ())
                data["attachments"][doc_id] = {**document, "url": dart_url(source["url"])}
            case["prior"].update(document=doc_id, rno=source["rno"], date=source["date"], source=source["source"],
                                 scope=source["scope"], separate_only=source.get("separate_only", False))
            case["prior"]["comparison"] = compare_directly(
                case, data["attachments"][doc_id], data["attachments"].get(attachments.get(scope)))
        if any(case["field_key"].startswith(("cap_impair.", "pretax_loss.", "op_loss.")) for case in cases):
            cur.execute("""SELECT field_key, period, item_raw, value_num FROM au_body_field
                           WHERE rcept_no=%s AND tbl_kind IN ('con', 'main')""", (body,))
            upper_rows = {(key, period): (label, value) for key, period, label, value in cur.fetchall()}
            for case in cases:
                if mapping := verification_mapping(case, upper_rows, data["attachments"]):
                    case["verification"] = mapping
    return data


def apply_adjudications(cases):
    records = {}
    with (HERE / "llm_adjudications.jsonl").open(encoding="utf-8") as ledger:
        for line in ledger:
            record = json.loads(line)
            if record["id"] in records or record["decision"] not in DECISIONS or not record["account_check"].strip():
                raise ValueError(f"Invalid adjudication for {record['id']}")
            for url in (record["url"], record.get("support_url", record["url"])):
                source = urlsplit(url)
                if source.scheme != "https" or not source.hostname:
                    raise ValueError(f"Invalid evidence URL for {record['id']}")
            if record["decision"] in VERIFIED:
                delta = abs(Decimal(record["amount_won"]) - Decimal(record["form_won"]))
                if delta > Decimal(record["tolerance_won"]):
                    raise ValueError(f"Evidence amount does not match for {record['id']}")
            records[record["id"]] = record

    pending, reviewed = [], []
    for case in cases:
        record = records.get(case["id"])
        refixing = case.get("refixing")
        needs_adjustment = refixing in ("해당", "확인 필요")
        if (record and record["form_id"] == case["form_id"] and case["form_number"] is not None
                and Decimal(record["form_won"]) == Decimal(case["form_number"])):
            decision = record["decision"]
            missing_flag = decision == "mapped_adjustment" and refixing != "해당"
            wrong_label = needs_adjustment and decision in VERIFIED - {"verified_adjustment"}
            if missing_flag or wrong_label:
                decision = "adjustment_review"
            case["adjudication"] = {**record, "decision": decision, "status": DECISIONS[decision]}
            reviewed.append(case)
            if decision not in CLOSED:
                pending.append(case)
            continue
        account = FIELDS.get(case["field_key"], (None, None, None))[2]
        comparison = (case.get("prior") or {}).get("comparison") or {}
        # The same amount can be shown under both the group total and the parent's share.
        attribution_sensitive = account in ("equity_parent", "net_income_parent") or (
            case["scope"].startswith("con") and account in ("equity", "net_income"))
        if not comparison.get("matches_prior") or attribution_sensitive or needs_adjustment:
            pending.append(case)
    return pending, reviewed


def write_adjudications(output, cases):
    with output.open("w", encoding="utf-8-sig", newline="") as file:
        rows = csv.writer(file)
        rows.writerow(["접수번호", "회사", "공시 항목", "공시 열", "대조 결산일", "대조 범위", "공시 금액(원)",
                       "판정", "리픽싱 평가손실 제외 여부", "대응 레이블", "근거 금액(원)", "표시 단위 허용 차이(원)", "산식", "판정 근거",
                       "계정 범위 확인", "매핑 경로", "기준 상단 항목", "상단 공시 금액(원)", "상단 대응 레이블",
                       "추가 비지배지분 레이블", "추가 비지배지분 금액(원)", "비지배지분 차감 후 검산 금액(원)",
                       "원문 위치", "근거 원문", "보조 근거 위치", "보조 근거 원문", "공시 본문", "검토 ID"])
        for case in cases:
            result = case["adjudication"]
            mapping = case.get("verification") or {"status": "상단 기본 매핑"}
            rows.writerow([case["rcept_no"], case["corp"], case["detailed_label"], case["period"],
                           result["closing"], result["scope"], result["form_won"], result["status"], case.get("refixing"),
                           result["label"],
                           result.get("amount_won", ""), result.get("tolerance_won", ""), result.get("formula", ""),
                           result["reason"], result["account_check"], mapping["status"], mapping.get("upper_label", ""),
                           mapping.get("upper_amount", ""), (mapping.get("audit") or {}).get("label", ""),
                           (mapping.get("non_controlling") or {}).get("label", ""),
                           (mapping.get("non_controlling") or {}).get("amount", ""), mapping.get("derived_amount", ""),
                           result["source"], result["url"],
                           result.get("support_source", ""), result.get("support_url", ""),
                           case["body_url"], case["id"]])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch-prior", action="store_true", help="저장된 전년도 보고서가 없으면 DART에서 보충")
    args = parser.parse_args()
    with (LOGS / "review" / "human_review.csv").open(encoding="utf-8-sig", newline="") as f:
        shortlist = list(csv.DictReader(f))
    with connect() as conn, conn.cursor() as cur:
        review = build_cases(cur, shortlist, args.fetch_prior)
    cases, adjudications = apply_adjudications(review["cases"])
    form_ids = {case["form_id"] for case in cases}
    attachment_ids = {doc_id for case in cases for doc_id in case["attachments"].values()}
    attachment_ids.update(case["prior"]["document"] for case in cases if case.get("prior"))
    review = {"cases": cases, "forms": {k: v for k, v in review["forms"].items() if k in form_ids},
              "attachments": {k: v for k, v in review["attachments"].items() if k in attachment_ids}}
    data = json.dumps(review, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    template = (HERE / "template.html").read_text(encoding="utf-8")
    viewer = (HERE / "viewer.js").read_text(encoding="utf-8")
    output = HERE / "output" / "index.html"
    output.parent.mkdir(exist_ok=True)
    write_adjudications(output.with_name("llm_adjudications.csv"), adjudications)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as tmp:
        staged = Path(tmp.name)
        tmp.write(template.replace("/* REVIEW_VIEWER */", viewer, 1).replace("<!-- REVIEW_DATA -->", data, 1))
    try:
        staged.replace(output)
    finally:
        staged.unlink(missing_ok=True)
    past = [case for case in review["cases"] if case.get("prior")]
    found = sum(bool(case["prior"]["document"]) for case in past)
    print(f"검토 필요 {len(cases)}건 · 전년도 제출본 {found}/{len(past)}건 → {output}")


if __name__ == "__main__":
    main()
