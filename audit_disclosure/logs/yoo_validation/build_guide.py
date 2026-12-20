"""비IT 직원용 계정 라벨링 설명 자료를 만든다.

    python audit_disclosure/logs/yoo_validation/build_guide.py
입력: guide_content.py(계정 설명·사례 정의), out/results_orig.jsonl·results_new.jsonl, MySQL(읽기 전용: 공시 본문·첨부 원문)
출력: yoo_html/2026-12-matching/guide/index.html, separate.html, cases/*.html
"""
import html as h
import re
import json
import sys
from collections import Counter
from pathlib import Path

WORK = Path(__file__).resolve().parent
sys.path.insert(0, str(WORK))
from guide_render import Sources, excerpt, highlight_body, highlight_report, mark_title  # noqa: E402
from guide_pages import write_case, write_pages  # noqa: E402
from guide_inventory import REFERENCE_TOPICS, collapse_repeats, collect_cases, readable_account, write_inventory  # noqa: E402
from analyze import item_key  # noqa: E402

ROOT = WORK.parents[2]
OUT = ROOT / "yoo_html/2026-12-matching/guide"
FIELD_KEY = {"지배기업 소유주지분 순이익": "지배기업소유주지분순이익", "비지배지분 제외 자본총계": "비지배지분제외자본총계"}


def load_results():
    out = {}
    for v in ("orig", "new"):
        out[v] = {}
        for line in (WORK / f"out/results_{v}.jsonl").open(encoding="utf-8"):
            r = json.loads(line)
            out[v][r["id"]] = r
    return out


def find_item(rec, item, period):
    for i in rec["items"] if rec else []:
        if i["item"] == item and (i["period"] or "-") == (period or "-"):
            return i
    return None


def body_field_key(item):
    sec, name = item.split(".", 1)
    return ("con." if sec == "con" else "main.") + FIELD_KEY.get(name, name)


UNIT_FIELD = {
    "70567-36": ("cap_impair.자기자본[지배회사또는지주회사인경우에는비지배지분제외]", "T"),
    "70567-37": ("cap_impair.자기자본[지배회사또는지주회사인경우에는비지배지분제외]", "T-1"),
    "70567-38": ("cap_impair.자본금", "T"), "70567-39": ("cap_impair.자본금", "T-1"),
    "70567-46": ("pretax_loss.법인세비용차감전계속사업손실", "T"), "70567-47": ("pretax_loss.법인세비용차감전계속사업손실", "T-1"),
    "70567-48": ("pretax_loss.법인세비용차감전계속사업손실", "T-2"),
    "70567-52": ("pretax_loss.자기자본[지배회사또는지주회사인경우에는비지배지분포함]", "T"),
    "70567-55": ("op_loss.영업손실(지배회사인경우에는별도재무제표,지주회사인경우에는연결재무제표)", "T"),
    "70567-60": ("impair_ratio.손상차손비율50%이상여부", ""),
    "70567-56": ("op_loss.영업손실(지배회사인경우에는별도재무제표,지주회사인경우에는연결재무제표)", "T-1"),
    "91567-37": ("cap_impair.자본총계[지배회사또는지주회사인경우에는비지배지분제외]", "T"),
    "91567-38": ("cap_impair.자본총계[지배회사또는지주회사인경우에는비지배지분제외]", "T-1"),
}
ITEM_NAME = {"70567-36": "자기자본[비지배지분 제외]", "70567-37": "자기자본[비지배지분 제외] T-1", "70567-46": "세전계속사업손실(3개년 손실률)",
             "70567-47": "세전계속사업손실 T-1", "70567-55": "영업손실(5개년)", "70567-60": "손상차손 50% 의심", "70567-52": "자기자본[비지배지분 포함]"}


def doc_key(rec, filing, drt):
    if not drt:
        return None
    if "@" in drt:
        scope, end = drt.split("@")
        return next((p["key"] for p in rec.get("priors", []) if p["scope"] == scope and p["end"] == end), None)
    return (filing["docs"].get(drt) or {}).get("key")


def item_maps(rec, filing, item, period, desc=None, reference=False):
    it = find_item(rec, item, period)
    if not it:
        return []
    if item.startswith("unit."):
        field, fper = UNIT_FIELD.get(item[5:], (None, None))
        name = ITEM_NAME.get(item[5:], item[5:])
    else:
        field, fper = body_field_key(item), period
        name = ("연결 " if item.startswith("con.") else "별도 ") + item.split(".", 1)[1]
    value = it.get("value")
    source_period = "T" if "@" in (it.get("drt") or "") else fper
    out = [{"source_period": source_period, "field": field, "period": fper, "doc": doc_key(rec, filing, it.get("drt")), "label": it.get("label") or "", "value": value,
            "doc_title": doc_title(it.get("drt")),
            "desc": desc or (it.get("label") or name)}]
    if it.get("stmt") == "SE" and it.get("rowLabel"):
        # 자본변동표에서 가져온 값: 자본변동표의 해당 줄(예: '2023.12.31(당기말)')에서 값 칸을 칠한다
        out[0].update(kinds={"CE"}, label=it["rowLabel"], desc=(desc or it.get("label") or name) + " · 자본변동표 '" + it["rowLabel"] + "' 줄")
    if reference and it.get("ref") and it["ref"].get("value") is not None:
        scope = item.split(".")[0]
        out.append({"field": field, "period": fper, "source_period": "T-1", "doc": (filing["docs"].get(scope) or {}).get("key"), "label": it.get("label") or "",
                    "value": it["ref"]["value"], "doc_title": "올해 감사보고서(전기 열은 참고)",
                    "desc": f"참고: 올해 보고서의 전기 비교표시 ↔ {it.get('label')}"})
    return out


def doc_title(drt):
    if not drt:
        return ""
    if "@" in drt:
        scope, end = drt.split("@")
        return f"{'연결' if scope == 'con' else '별도'} 감사보고서 ({end} 결산)"
    return f"{'연결' if drt == 'con' else '별도'} 감사보고서 (올해)"


BS_ACCOUNTS = ("자산총계", "부채총계", "자본총계", "자본금", "비지배지분 제외 자본총계", "70567-36", "70567-37", "70567-38", "70567-39",
               "70567-52", "70567-53", "70567-54", "91567-35", "91567-36", "91567-37", "91567-38", "91567-39", "91567-40")


def allowed_kinds(item):
    """공시 항목이 근거로 삼을 재무제표 종류: 재무상태표 항목은 BS, 손익 항목은 손익계산서·포괄손익계산서."""
    account = item.split(".", 1)[1] if "." in item else item
    return {"BS"} if account in BS_ACCOUNTS else {"IS", "CI"}


def build_case(src, results, filings, case, number):
    filing = filings[case["filing"]]
    rec = results["new"].get(case["filing"])
    body = src.body(filing["body"])
    item = case["item"]
    maps = item_maps(rec, filing, item, case.get("period"), reference=case.get("reference"))
    if past := case.get("past_document"):
        maps[0].update(doc=past[0], doc_title=past[1], source_period="T", label=past[2], desc=past[2])
        if len(past) > 3:
            maps[0]["value"] = past[3]
    for match in maps:
        match.setdefault("kinds", allowed_kinds(item))
    for extra_item, period, desc in case.get("also", []):
        extra = item_maps(rec, filing, extra_item, period, desc=desc)
        for match in extra:
            match["kinds"] = allowed_kinds(extra_item)
        maps.extend(extra)
    for entry in case.get("manual", []):
        label, value, desc, scope = entry[:4]
        kinds = set(entry[4]) if len(entry) > 4 else allowed_kinds(item)  # 예: ("CE",) 자본변동표의 줄
        maps.append({"field": None, "period": None, "source_period": "T",
                     "doc": (filing["docs"].get(scope) or {}).get("key"), "label": label, "value": value,
                     "doc_title": doc_title(scope), "desc": desc, "kinds": kinds})

    left_places, right_docs, legend = [], {}, []
    # 표 밖 제목 문단을 보여 줘야 하는 사례: 제목을 1번으로 칠하고 처음 화면도 제목에서 시작한다
    title_mark = case.get("title_mark")
    if title_mark:
        legend.append((1, title_mark[1]))
    for n, match in enumerate(maps, 2 if title_mark else 1):
        if match["field"]:
            rows = src.field_rows(filing["body"], match["field"], prefix=match["field"].startswith("impair_ratio."))
            row = next((r for r in rows if r["period"] == match["period"]), None)
            if row:
                left_places.append((n, row["table"], row["row"], row["value"]))
        if match["doc"] and match["label"]:
            doc = right_docs.setdefault(match["doc"], {"title": match["doc_title"], "places": []})
            doc["places"].append((n, match["label"], match["value"], match["source_period"], match.get("kinds")))
        legend.append((n, match["desc"]))

    scope, account = item.split(".", 1)
    if scope == "unit":
        scope = "con" if account in ("70567-36", "70567-37", "70567-46", "70567-47", "70567-52", "91567-37") and filing["docs"].get("con", {}).get("key") else "sep"
    if not right_docs:
        key = (filing["docs"].get(scope) or {}).get("key")
        if key:
            right_docs[key] = {"title": doc_title(scope), "places": []}

    if body:
        left, left_found = highlight_body(body["markup"], left_places)
    else:
        left, left_found = "<p>보관된 공시 본문이 없습니다.</p>", []
    left_preview = excerpt(left)

    full_reports = []
    preview_reports = []
    prefer_bs = account in ("자산총계", "부채총계", "자본총계", "자본금", "비지배지분 제외 자본총계",
                            "70567-36", "70567-37", "70567-52", "91567-37")
    for key, report in right_docs.items():
        st = src.statements(key)
        if not st:
            continue
        if case["slug"] == "sep_ewha":
            report["places"] = [(1, "부채총계", None, None, {"BS"})]
        markup, found = highlight_report(st["markup"], report["places"], st.get("tables"))
        if title_mark and not full_reports:
            markup, titled = mark_title(markup, title_mark[0], 1)
            if titled:
                found = [1, *found]
        fallback = next((t["key"] for t in st["tables"] if t["kind"] in (("BS",) if prefer_bs else ("IS", "CI"))), None)
        full_reports.append((report["title"], markup, st["css"], found))
        preview_reports.append((report["title"], excerpt(markup, fallback), st["css"], found))

    if note := case.get("note_table"):
        scope, title, terms, row_label, value, caption = note
        key = (filing["docs"].get(scope) or {}).get("key")
        if key and (data := src.note_table(key, terms)):
            n = len(legend) + 1
            markup, css = data
            markup, found = highlight_report(markup, [(n, row_label, value, None)])
            full_reports.append((title, markup, css, found))
            preview_reports.append((title, excerpt(markup), css, found))
            legend.append((n, caption))

    orig = find_item(results["orig"].get(case["filing"]), item, case.get("period"))
    new = find_item(rec, item, case.get("period"))
    info = {"href": f"cases/{number:02d}_{case['slug']}.html", "slug": case["slug"], "title": case["title"],
            "group": case["group"], "orig": orig, "new": new, "company": filing["name"], "filing": case["filing"], "market": filing["market"],
            "item": item, "period": item_key(new)[1] if new else case.get("period") or "-",
            "explain": case["explain"], "legend": legend, "found_left": left_found,
            "found_right": sorted({n for report in full_reports for n in report[3]}), "maps": len(legend),
            "left": (left_preview, body["css"] if body else ""), "reports": preview_reports,
            "back": case.get("back", "index.html")}
    write_case(OUT, {**info, "left": (left, body["css"] if body else ""), "reports": full_reports})
    return info


DETAIL_CSS = (
    "body{margin:0;font:13px/1.5 'Malgun Gothic','Apple SD Gothic Neo',sans-serif;color:#15253a;background:#fff}"
    ".panes{display:grid;grid-template-columns:1fr 1fr;gap:8px;height:100vh;box-sizing:border-box;padding:6px}"
    ".pane{display:flex;flex-direction:column;border:1px solid #dbe3ec;border-radius:8px;min-width:0;overflow:hidden}"
    ".ph{padding:5px 10px;background:#f3f6fa;border-bottom:1px solid #dbe3ec;font-weight:700;font-size:12.5px}"
    ".ph small{font-weight:400;color:#55657a;margin-left:6px}"
    ".view{overflow:auto;flex:1;padding:8px}.empty{color:#55657a;padding:16px}"
    "table{border-collapse:collapse;max-width:100%}td,th{border:1px solid #d8dee6;padding:2px 5px}"
    ".map-cell{font-weight:700;box-shadow:inset 0 0 0 2px #111}"
    # 원문 표의 열 폭 비율이 계정명 칸을 지나치게 좁게 잡는 경우가 있어, 폭은 내용에 맞추고 계정명 칸에 최소 폭을 둔다
    ".view table{table-layout:auto!important;width:100%!important;max-width:none!important}.view col{width:auto!important}"
    ".view td:first-child,.view th:first-child{min-width:12em}.view td,.view th{word-break:keep-all;overflow-wrap:normal!important}"
    "@media(max-width:760px){.panes{grid-template-columns:1fr;height:auto}.view{max-height:60vh}}"
)


def detail_style():
    from guide_render import PALETTE as P, BORDER as B
    return "".join(
        f".map-{i + 1}{{background:{P[i % 6]} !important;outline:3px solid {B[i % 6]};outline-offset:-2px}}"
        f".map-{i + 1} > td:first-child::before{{content:'{i + 1}';display:inline-block;min-width:18px;margin-right:6px;padding:0 4px;"
        f"border-radius:9px;background:{B[i % 6]};color:#fff;font:700 11px/18px sans-serif;text-align:center}}"
        for i in range(6))


def write_detail(src, results, filings, row, topic, index):
    """목록의 한 항목을 펼쳤을 때 보이는 좌우 비교 화면(공시 본문 ↔ 첨부 감사보고서 해당 재무제표)을 만든다.
    환경변수 GUIDE_REUSE_DETAILS=1 이면 이미 만든 화면을 그대로 쓴다(결과가 바뀌지 않았을 때 빠르게 재생성)."""
    import os
    name = f"detail/{topic}/{index:04d}_{row['id']}.html"
    if os.environ.get("GUIDE_REUSE_DETAILS") == "1" and (OUT / name).exists():
        return name
    filing = filings[row["id"]]
    rec = results["new"].get(row["id"])
    item = row["item"]
    maps = item_maps(rec, filing, item["item"], item.get("period"))
    left_places, right = [], None
    for n, match in enumerate(maps[:1], 1):
        if match["field"]:
            rows = src.field_rows(filing["body"], match["field"], prefix=match["field"].startswith("impair_ratio."))
            found = next((r for r in rows if r["period"] == match["period"]), None)
            if found:
                left_places.append((n, found["table"], found["row"], found["value"]))
        if match.get("doc"):
            right = (match["doc"], match.get("doc_title", ""), [(n, match["label"], match["value"], match.get("source_period"), allowed_kinds(item["item"]))])
    scope = item["item"].split(".")[0]
    if right is None and scope in ("con", "sep") and topic != "pdf":
        key = (filing["docs"].get(scope) or {}).get("key")
        title = doc_title(scope)
        # 직전·과거 기간은 그 해 감사보고서(근거 보고서)를 보여 준다
        if str(item.get("period") or "T") != "T" and rec:
            m = re.search(r"(\d{4}-\d{2}-\d{2}) 결산", item.get("reason") or "")
            prior = next((p for p in rec.get("priors", []) if m and p.get("scope") == scope and p.get("end") == m.group(1)), None)
            if prior and prior.get("key"):
                key, title = prior["key"], f"{doc_title(scope).split(' (')[0]} ({m.group(1)} 결산 · 그 해 보고서)"
        if key:
            right = (key, title, [])
    body = src.body(filing["body"])
    left = excerpt(highlight_body(body["markup"], left_places)[0]) if body else '<p class="empty">보관된 공시 본문이 없습니다.</p>'
    if topic == "pdf":
        right_html, right_title = '<p class="empty">감사보고서가 PDF로만 첨부되어 표를 읽을 수 없습니다. DART 원문에서 PDF를 확인해 주세요.</p>', "PDF 전용 첨부"
    elif right:
        st = src.statements(right[0])
        if st:
            kinds = allowed_kinds(item["item"])
            markup, _ = highlight_report(st["markup"], right[2], st.get("tables"))
            fallback = next((t["key"] for t in st["tables"] if t["kind"] in kinds), None)
            right_html, right_title = excerpt(markup, fallback), right[1]
        else:
            right_html, right_title = '<p class="empty">보관된 감사보고서 원문이 없습니다.</p>', right[1]
    else:
        right_html, right_title = '<p class="empty">대응하는 첨부 감사보고서가 없습니다.</p>', ""
    reason = h.escape(item.get("reason") or "")
    page = ("<!doctype html><html lang='ko'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<style>{DETAIL_CSS}{detail_style()}</style></head><body><div class='panes'>"
            f"<section class='pane'><div class='ph'>공시 본문<small>{h.escape(readable_account(row['account']))}{(' · ' + h.escape(str(row['period']))) if row['period'] else ''}</small></div><div class='view'>{left}</div></section>"
            f"<section class='pane'><div class='ph'>첨부 감사보고서<small>{h.escape(right_title)}</small></div><div class='view'>{right_html}</div></section>"
            f"</div><script>for(const v of document.querySelectorAll('.view')){{const m=v.querySelector('[data-map]');if(m)v.scrollTop=Math.max(0,m.offsetTop-v.clientHeight/3);}}</script>"
            "</body></html>")
    name = f"detail/{topic}/{index:04d}_{row['id']}.html"
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    return name


def supplement_examples(src, results, filings, spec, built, records):
    included = {case["group"] for case in built if case["back"] == "separate.html"}
    reused = {"refixing_note"}
    for topic in spec["separate"]:
        key = topic["id"]
        rows = records.get(key, [])
        if not rows or key in reused or (key in included and any(row["source"] for row in rows)):
            continue
        row = next((r for r in rows if r["item"].get("label") and r["period"] == "T"), rows[0])
        item = row["item"]
        case = {
            "slug": f"inventory_{key}", "group": key, "back": "separate.html",
            "title": f"{row['name']} · {readable_account(row['account'])}",
            "filing": row["id"], "item": row["account"], "period": item["period"],
            "explain": topic["instead"],
        }
        info = build_case(src, results, filings, case, len(built) + 1)
        row["source"] = info["href"]
        built.append(info)


PRIOR_NOTE = re.compile(r"'감사보고서 제출' 공시\([^)]*\)의 당기 값 [-\d,]+\((공시값과 같음|공시값과 다름)\)")


def prior_practice(results):
    """공시 본문 직전 사업연도 칸에서, 올해 보고서의 전기 수치와 작년 공시 값이 다를 때 회사가 어느 쪽을 적었는지 센다.
    판정 사유의 참고 문구(작년 공시 값과 같음/다름)와 판정(올해 보고서 전기 열 기준 일치/불일치)으로 가른다."""
    count, corps, years = Counter(), {"current": set(), "last": set()}, set()
    for result in results.values():
        for item in result["items"]:
            if item.get("period") != "T-1" or item["item"].startswith("unit."):
                continue
            reason = item.get("reason") or ""
            match = PRIOR_NOTE.search(reason)
            if not reason.startswith("올해 감사보고서의 전기 열과 비교했습니다") or not match:
                continue
            same_last = match.group(1) == "공시값과 같음"
            if item["status"] == "ok" and not same_last:
                kind = "current"
            elif item["status"] == "bad" and same_last:
                kind = "last"
            elif item["status"] == "bad":
                kind = "neither"
            else:
                continue                      # 두 값이 같아 어느 쪽을 적었는지 구분할 수 없음
            count[kind] += 1
            years.add(result["year"])
            if kind in corps:
                corps[kind].add(result["corp"])
    total = sum(count.values())
    if not total:
        return None
    pct = lambda k: round(100 * count[k] / total)
    span = f"{min(years)}~{max(years)}년 접수" if len(years) > 1 else f"{min(years)}년 접수"
    stats = {"span": span, "total": total, **{k: count[k] for k in ("current", "last", "neither")},
             "current_corps": len(corps["current"]), "last_corps": len(corps["last"])}
    (WORK / "out/prior_practice.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")
    return (f"실제 공시도 대부분 이렇게 적습니다. {span} 공시에서 올해 보고서의 전기 수치와 작년 공시 값이 서로 다른 "
            f"{total:,}칸 가운데 {pct('current')}%({stats['current_corps']:,}사)가 올해 보고서의 비교수치를 적었고, "
            f"작년 공시 값을 그대로 적은 경우는 {pct('last')}%({stats['last_corps']:,}사)였습니다.")


def add_prior_practice(spec, results):
    """검증로직 '직전·과거 사업연도 값'에 관행 수치를 넣는다(결과에서 매번 다시 계산)."""
    principle = prior_practice(results)
    if not principle:
        return
    for account in spec["accounts"]:
        if account["id"] == "prior":
            account["how"] = account["how"][:1] + [principle] + account["how"][1:]


def main():
    from guide_content import SPEC as spec  # noqa: E402
    filings = {x["id"]: x for x in json.loads((WORK / "filings.json").read_text(encoding="utf-8"))}
    results = load_results()
    src = Sources()
    built = []
    only = set(sys.argv[1:])
    cases = [case for case in spec["cases"] if case.get("back") != "separate.html" or case["group"] not in REFERENCE_TOPICS]
    for number, case in enumerate(cases, 1):
        if only and case["slug"] not in only:
            continue
        info = build_case(src, results, filings, case, number)
        built.append(info)
        print(number, case["slug"], "left", info["found_left"], "right", info["found_right"], "/", info["maps"], flush=True)
    if not only:
        records = collect_cases(results["new"], spec, built)
        records = {topic: rows for topic, rows in records.items() if topic not in REFERENCE_TOPICS}
        supplement_examples(src, results, filings, spec, built, records)
        full = records
        records = collapse_repeats(records)
        for topic, rows in records.items():
            for index, row in enumerate(rows):
                row["detail"] = write_detail(src, results, filings, row, topic, index)
        counts = write_inventory(OUT, records, full)
        index = [{k: v for k, v in b.items() if k not in {"left", "reports"}} for b in built]
        (WORK / "out/guide_build.json").write_text(json.dumps(index, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        add_prior_practice(spec, results["new"])
        write_pages(OUT, spec, built, counts)


if __name__ == "__main__":
    main()
