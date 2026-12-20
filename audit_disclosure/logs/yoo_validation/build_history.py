"""과거 '감사보고서 제출' 공시의 서식 값(당기 열)을 검증 도구에 내장할 데이터로 만든다. DB는 읽기만 한다.

    python -X utf8 audit_disclosure/logs/yoo_validation/build_history.py   (저장소 루트에서)

직전·과거 사업연도 공시값은 그 해 '감사보고서 제출' 공시의 같은 서식 칸 당기 값과 대조한다.
그래서 회사(고유번호)별로 공시마다 [접수번호, 접수일, 당기 결산일, 직전 결산일, {서식 칸: 당기 값}]을 담는다.
서식 칸 이름은 두 시장 화면이 함께 쓰는 공통 키다(audit-matching.js 의 HISTORY_KEYS 와 같아야 한다).
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path[:0] = ["audit_disclosure/scripts", "audit_disclosure/review", "audit_disclosure/logs/yoo_validation"]
from _common import connect, ungz  # noqa: E402
from snapshot_audit import historical_fields  # noqa: E402

OUT = Path("yoo_html/2026-12-matching/disclosure-history")
UPPER = ["자산총계", "부채총계", "자본총계", "비지배지분제외자본총계", "자본금", "매출액", "영업이익",
         "법인세비용차감전계속사업이익", "당기순이익", "지배기업소유주지분순이익"]
# 공시 본문 파싱 키(au_body_field.field_key) → 공통 서식 키
UNIT = [
    (r"^cap_impair\.자본잠식률", "unit|자본잠식률"),
    (r"^cap_impair\.(자기자본|자본총계)\[.*비지배지분제외\]", "unit|자기자본비지배제외"),
    (r"^cap_impair\.자본금$", "unit|자본금"),
    (r"^pretax_loss\.\(법인세비용차감전계속사업손실/자기자본\)×100\(%\)$", "unit|손실률"),
    (r"^pretax_loss\.법인세비용차감전계속사업손실$", "unit|세전손실"),
    (r"^pretax_loss\.리픽싱", "unit|리픽싱"),
    (r"^pretax_loss\.자기자본\[.*비지배지분포함\]", "unit|자기자본비지배포함"),
    (r"^op_loss\.영업손실", "unit|영업손실"),
]


def facts(fields):
    out = {}
    for label in UPPER:
        for sec, prefix in (("sep", "main."), ("con", "con.")):
            v = fields.get(prefix + label, {}).get("T")
            if v is None and label == "매출액":
                v = fields.get(prefix + "매출액(재화의판매및용역의제공에따른수익액에한함)", {}).get("T")
            if v not in (None, ""):
                out[f"{sec}|{label}"] = v
    for key, values in fields.items():
        for pattern, name in UNIT:
            if re.match(pattern, key) and values.get("T") not in (None, "") and name not in out:
                out[name] = values["T"]
    return out


def ymd(text):
    m = re.search(r"(\d{4})\D*(\d{1,2})\D*(\d{1,2})", str(text or ""))
    return f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}" if m else ""


def shift(date, days):
    from datetime import date as d, timedelta
    y, m, dd = int(date[:4]), int(date[4:6]), int(date[6:8])
    return (d(y, m, dd) + timedelta(days=days)).strftime("%Y-%m-%d")


def infer_end(received, months):
    """결산기간 칸이 없는 옛 서식: 그 회사 결산월 중 접수일보다 20일 이상 앞서고 15개월 이내인 가장 늦은 날짜"""
    hi, lo = shift(received, -20), shift(received, -460)
    y = int(received[:4])
    cands = [f"{yy}-{md}" for yy in (y - 2, y - 1, y) for md in months]
    cands = [c for c in cands if lo <= c <= hi and valid(c)]
    return max(cands) if cands else ""


def prev_end(end, months):
    """직전 결산일: 결산월 중 end 보다 20일 이상 앞선 가장 늦은 날짜"""
    y = int(end[:4])
    hi = shift(end.replace("-", ""), -20)
    cands = [f"{yy}-{md}" for yy in (y - 2, y - 1, y) for md in months]
    cands = [c for c in cands if c <= hi and valid(c)]
    return max(cands) if cands else ""


def valid(text):
    from datetime import date as d
    try:
        d(int(text[:4]), int(text[5:7]), int(text[8:10]))
        return True
    except ValueError:
        return False


def body_company(blob):
    """본문 첫 줄 '회사명/감사보고서 제출/(YYYY.MM.DD)'의 회사명 = 그 공시 당시 회사명(목록의 회사명은 지금 이름)"""
    text = re.sub(r"<style.*?</style>", " ", ungz(blob)[:20000], flags=re.S)
    text = re.sub(r"<[^>]+>|&nbsp;", " ", text)
    m = re.search(r"([^\s/{}:;][^/{}:;\r\n]{0,60}?)\s*/\s*감사보고서\s*제출\s*/", text)
    return m.group(1).strip() if m else ""


def main():
    corps = defaultdict(lambda: {"n": [], "f": []})
    with connect() as connection, connection.cursor() as db:
        db.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        db.execute("""
            SELECT f.rcept_no, f.rcept_no_new, f.corp_code, f.corp_name, f.corp_cls, f.rcept_dt, f.stock_code, f.report_nm
            FROM au_filing f
            WHERE f.is_final=1 AND f.subject='self' AND f.corp_cls IN ('Y','K')
            ORDER BY f.rcept_no""")
        filings = db.fetchall()
        bodies = sorted({row[1] or row[0] for row in filings})
        parsed, titles = {}, {}
        for start in range(0, len(bodies), 200):
            batch = bodies[start:start + 200]
            db.execute("SELECT rcept_no, html_gz FROM au_body WHERE status='ok' AND rcept_no IN (" + ",".join(["%s"] * len(batch)) + ")", batch)
            for rcept, blob in db.fetchall():
                parsed[rcept] = historical_fields(blob)
                titles[rcept] = body_company(blob)
            print(f"bodies {min(start + 200, len(bodies)):,}/{len(bodies):,}", flush=True)
    # 회사별 결산월(월-일): 결산기간 칸이 있는 공시에서 모은다. 없으면 12-31
    months = defaultdict(set)
    # 첨부 감사보고서의 결산일(2023년 이후 검증 스냅샷): 접수번호 → 당기 결산일
    report_end = {}
    snap = Path("audit_disclosure/logs/yoo_validation/out/corpus-audit")
    if (snap / "filings.json").exists() and (snap / "documents.json").exists():
        docs = json.loads((snap / "documents.json").read_text(encoding="utf-8"))
        for f in json.loads((snap / "filings.json").read_text(encoding="utf-8")):
            for scope in ("sep", "con"):
                key = (f["docs"].get(scope) or {}).get("key")
                dates = (docs.get(key) or {}).get("dates") or []
                if dates:
                    report_end[f["id"]] = dates[0]
                    break
    for rcept, body, corp, *_ in filings:
        fields = parsed.get(body or rcept) or {}
        for p in ("T", "T-1"):
            e = ymd(fields.get("main.결산기간_종료일", {}).get(p))
            if e:
                months[corp].add(e[5:])
    keys, index = [], {}
    total = with_values = inferred = 0
    # 1차: 서식 칸 → 공시 제목의 'YYYY 사업연도' → 접수일로 추정
    plan = []
    for rcept, body, corp, name, market, date, stock, report_nm in filings:
        fields = parsed.get(body or rcept)
        if not fields:
            plan.append(None)
            continue
        received = str(date).replace("-", "")
        md = sorted(months.get(corp) or {"12-31"})
        end_t = ymd(fields.get("main.결산기간_종료일", {}).get("T"))
        end_p = ymd(fields.get("main.결산기간_종료일", {}).get("T-1"))
        how = "form" if end_t else ""
        if not end_t:
            m = re.search(r"\((\d{4})\s*사업연도\)", report_nm or "")
            if m:
                cands = [f"{m[1]}-{x}" for x in md if valid(f"{m[1]}-{x}")]
                end_t, how = (max(cands) if cands else f"{m[1]}-12-31"), "title"
        if not end_t:
            end_t, how = infer_end(received, md), "inferred"
        plan.append([end_t, end_p, how, received, md])
    # 2차: 추정한 결산일만 첨부 감사보고서 결산일로 바로잡는다. 단 그 결산일을 같은 회사의 다른 공시가 이미 쓰고 있으면
    #      (예: 다른 연도 보고서가 잘못 첨부된 경우) 바꾸지 않는다. 늦게 낸 공시(예: 다보링크 2024-02의 2021·2022년 결산)는 바뀐다.
    taken = defaultdict(set)
    for row, p in zip(filings, plan):
        if p:
            taken[row[2]].add(p[0])
    for row, p in zip(filings, plan):
        if not p or p[2] != "inferred":
            continue
        rep_end = report_end.get(row[0], "")
        if rep_end and rep_end != p[0] and rep_end not in taken[row[2]]:
            taken[row[2]].discard(p[0])
            taken[row[2]].add(rep_end)
            p[0], p[2] = rep_end, "report"
    for (rcept, body, corp, name, market, date, stock, report_nm), p in zip(filings, plan):
        total += 1
        if not p:
            continue
        fields = parsed.get(body or rcept)
        end_t, end_p, how, received, md = p
        inferred += how == "inferred"
        if end_t and not end_p:
            end_p = prev_end(end_t, md)
        values = facts(fields)
        if not end_t or not values:
            continue
        with_values += 1
        encoded = {}
        for k, v in values.items():
            if k not in index:
                index[k] = len(keys)
                keys.append(k)
            encoded[index[k]] = v
        # 회사명은 처음 나온 순서(=시간 순)로 두고, 공시마다 그 당시 회사명 번호를 단다(스팩 합병 전 공시 구분용)
        at = titles.get(body or rcept) or name
        for n in (at, name):
            if n not in corps[corp]["n"]:
                corps[corp]["n"].append(n)
        corps[corp]["f"].append([rcept, received, end_t, end_p, market, encoded, corps[corp]["n"].index(at)])
    data = {"version": 1, "keys": keys,
            "corps": {c: {"n": v["n"], "f": sorted(v["f"], key=lambda x: (x[1], x[0]))} for c, v in corps.items()}}
    text = "window.YOO_DISCLOSURE_VALUES=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "disclosure-values.js").write_text(text, encoding="utf-8")
    (OUT / "disclosure-values.txt").write_text(text, encoding="utf-8")
    years = defaultdict(int)
    for c in data["corps"].values():
        for f in c["f"]:
            years[f[1][:4]] += 1
    print(json.dumps({"filings": total, "with_values": with_values, "inferred_end": inferred, "corps": len(data["corps"]), "keys": keys,
                      "by_year": dict(sorted(years.items())), "bytes": len(text.encode("utf-8"))}, ensure_ascii=False))


if __name__ == "__main__":
    main()
