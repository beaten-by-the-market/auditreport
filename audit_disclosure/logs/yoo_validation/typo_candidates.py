"""공시 오타 추정 목록: 계정 행이 확실한데 공시값이 근거 값과 '오타 모양'으로만 다른 항목.
근거 값 ① 첨부 감사보고서의 당기 값(올해 공시의 당기 칸)  ② 그 해 '감사보고서 제출' 공시의 같은 칸(과거 사업연도 칸)
Usage: python -X utf8 typo_candidates.py <run_batch 결과 폴더> <out.json>"""
import glob, json, re, sys
from collections import Counter

RES, OUT = sys.argv[1], sys.argv[2]
SKIP_REASON = re.compile(r"대체계정|금융업|리픽싱|외화|PDF|첨부 감사보고서 없음|단위서식|자본잠식률|손실률")


def to_int(text):
    s = re.sub(r"[\s,]", "", str(text or ""))
    neg = s.startswith("-") or s.startswith("(") or s.startswith("△")
    d = re.sub(r"[^\d]", "", s)
    if not d:
        return None
    return -int(d) if neg else int(d)


def pattern(a, b):
    """a = 공시값, b = 근거 값(같은 단위). 오타 모양이면 유형 이름, 아니면 None"""
    if a is None or b is None or a == b or abs(a - b) <= 2:   # 1~2원(표시 단위) 차이는 반올림
        return None
    if a == -b:
        return "부호 반대"
    x, y = str(abs(a)), str(abs(b))
    if (a < 0) != (b < 0):
        return None
    if len(x) == len(y):
        diff = [i for i in range(len(x)) if x[i] != y[i]]
        if len(diff) == 1:
            return "숫자 한 자리 다름"
        if len(diff) == 2 and diff[1] == diff[0] + 1 and x[diff[0]] == y[diff[1]] and x[diff[1]] == y[diff[0]]:
            return "이웃한 두 숫자 뒤바뀜"
        return None
    if abs(len(x) - len(y)) == 1:
        long, short = (x, y) if len(x) > len(y) else (y, x)
        if any(long[:i] + long[i + 1:] == short for i in range(len(long))):
            return "숫자 한 자리 빠짐" if len(x) < len(y) else "숫자 한 자리 더 들어감"
    return None


FACTORS = {"원": 1, "천원": 1000, "백만원": 1000000}


def scaled(draft, value, unit):
    """공시값(원)을 감사보고서 표시 단위로 맞춘다. 단위를 모르면 배율을 크기로 추정"""
    if unit in FACTORS:
        f = FACTORS[unit]
    else:
        if not value:
            return None, None
        ratio = abs(draft / value) if value else 0
        f = min((1, 1000, 1000000), key=lambda k: abs((ratio or 1) / k - 1))
    return (round(draft / f) if f > 1 else draft), f


out, seen = [], set()
rows = []
for f in sorted(glob.glob(f"{RES}/run_batch_*.jsonl")):
    for line in open(f, encoding="utf-8"):
        if line.strip():
            rows.append(json.loads(line))
by_id = {r["id"]: r for r in rows}

for r in rows:
    items = {(i["item"], i["period"]): i for i in r["items"]}
    for i in r["items"]:
        if i["item"].startswith("unit.") or not i.get("draft"):
            continue
        reason = i.get("reason") or ""
        if SKIP_REASON.search(reason) or not i.get("label"):
            continue
        draft = to_int(i["draft"])
        cat = i.get("category") or ""
        base = dict(id=r["id"], company=r["name"], market=r["market"], year=r["year"], item=i["item"], period=i["period"], label=i.get("label"))
        # ① 올해 공시 당기 칸 ↔ 첨부 감사보고서 당기 값
        if i["period"] == "T" and i["status"] == "bad":
            value = to_int(i.get("value"))
            if value is None:
                continue
            d, f = scaled(draft, value, i.get("unit"))
            kind = pattern(d, value)
            if kind and f > 1 and kind == "숫자 한 자리 다름" and abs(d - value) <= 1:
                kind = None  # 단위 반올림 차이
            if not kind and i.get("unit") == "원" and value and draft in (value * 1000, value * 1000000) :
                kind = "단위 착오(천 배·백만 배)"
            # 당기·전기 칸 뒤바뀜
            prior = items.get((i["item"], "T-1"))
            if not kind and prior and prior.get("ref") and prior["ref"].get("value") is not None:
                pv = to_int(prior["ref"]["value"])
                dp = to_int(prior.get("draft"))
                if pv is not None and dp is not None and scaled(draft, pv, i.get("unit"))[0] == pv and scaled(dp, value, i.get("unit"))[0] == value:
                    kind = "당기·전기 칸 뒤바뀜"
            if kind:
                out.append({**base, "kind": kind, "disclosed": draft, "evidence": value, "unit_factor": f,
                            "evidence_source": "첨부 감사보고서 당기 값", "suspect": r["id"], "suspect_note": "올해 공시"})
        # ② 과거 사업연도 칸 ↔ 그 해 공시 같은 칸
        elif cat in ("history_conflict", "history_mismatch", "history_restated"):
            m = re.search(r"공시\((\d{14})\)의 당기 값\(([-\d,]+)\)", reason)
            if not m:
                continue
            past_id, past = m.group(1), to_int(m.group(2))
            kind = pattern(draft, past)
            if not kind and past and draft in (past * 1000, past // 1000) and past % 1000 == 0 or (not kind and draft and past == draft * 1000):
                kind = "단위 착오(천 배)"
            if not kind:
                continue
            if cat == "history_restated":
                # 올해 공시값 = 올해 감사보고서 전기 열 → 그 해 공시가 의심
                suspect, note = past_id, "그 해 공시(올해 공시와 올해 감사보고서 전기 열이 같음)"
                shown, other, src = past, draft, f"올해 공시({r['id']})·올해 감사보고서 전기 열"
            elif cat == "history_mismatch":
                suspect, note = r["id"], "올해 공시(그 해 공시·감사보고서와 모두 다름)"
                shown, other, src = draft, past, f"그 해 공시({past_id})"
            else:
                # 감사보고서로 판단할 수 없는 기간: 그 해 공시가 자기 감사보고서와 일치했는지로 가린다
                pr = by_id.get(past_id)
                pi = next((x for x in (pr or {}).get("items", []) if x["item"] == i["item"] and x["period"] == "T"), None)
                if pi and pi["status"] == "ok":
                    suspect, note = r["id"], "올해 공시(그 해 공시는 그 해 감사보고서와 일치)"
                    shown, other, src = draft, past, f"그 해 공시({past_id})"
                else:
                    suspect, note = None, "두 공시 중 어느 쪽인지 판단 근거 없음"
                    shown, other, src = draft, past, f"그 해 공시({past_id})"
            out.append({**base, "kind": kind, "disclosed": shown, "evidence": other, "unit_factor": 1, "evidence_source": src,
                        "suspect": suspect, "suspect_note": note, "past_id": past_id, "category": cat})

# 정정 확인: 의심 공시가 '당기 칸'이면, 같은 회사·같은 결산일로 더 늦게 낸 공시(정정)가 있는지 과거 공시 데이터로 본다
HIST = json.loads(open("../../../yoo_html/2026-12-matching/disclosure-history/disclosure-values.js", encoding="utf-8").read().split("=", 1)[1].rstrip().rstrip(";"))
KEYS = HIST["keys"]
corp_of = {r["id"]: r.get("corp") for r in rows}


def history_key(item):
    scope, account = item.split(".", 1)
    return f"{scope}|{account.replace(' ', '')}"


for o in out:
    o["corrected"] = None
    if o.get("suspect") is None:
        continue
    corp = corp_of.get(o["id"])
    rec = (HIST["corps"].get(corp) or {}).get("f", [])
    mine = next((f for f in rec if f[0] == o["suspect"]), None)
    if not mine:
        continue
    o["fiscal_end"] = mine[2]
    later = [f for f in rec if f[2] == mine[2] and f[0] > mine[0]]
    if not later:
        o["corrected"] = False
        continue
    key = history_key(o["item"])
    idx = str(KEYS.index(key)) if key in KEYS else None
    fixed = [f for f in later if idx and to_int(f[5].get(idx)) is not None and to_int(f[5].get(idx)) != o["disclosed"]]
    # 당기 칸이 의심인 경우만 판단할 수 있다(과거 칸 값은 데이터에 없음)
    if o["period"] == "T" or o.get("category") == "history_restated":
        o["corrected"] = bool(fixed)
        o["correction_ids"] = [f[0] for f in later]

# 같은 의심 공시·항목·기간은 한 번만
uniq = {}
for o in out:
    key = (o.get("suspect") or o["id"], o["item"], o["period"] if o["suspect"] == o["id"] else "T", o["disclosed"])
    uniq.setdefault(key, o)
result = list(uniq.values())
json.dump(result, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
# 훑은 공시 수: 과거 공시 대조용 데이터 전체(2021~2026년)와 첨부 감사보고서와 대조한 공시
import os
meta = {"history": sum(len(c["f"]) for c in HIST["corps"].values()), "checked": len(rows),
        "history_years": sorted({f[1][:4] for c in HIST["corps"].values() for f in c["f"]})}
json.dump(meta, open(os.path.join(os.path.dirname(OUT), "typos_meta.json"), "w", encoding="utf-8"), ensure_ascii=False)
print(len(rows), "filings scanned", len(result), "candidates")
print(Counter(o["kind"] for o in result))
print(Counter(o["suspect_note"].split("(")[0] for o in result))
for o in sorted(result, key=lambda o: o["kind"])[:60]:
    print(o["kind"], o["company"], o["suspect"], o["item"], o["period"], o["disclosed"], "vs", o["evidence"], "|", o["evidence_source"][:30])
