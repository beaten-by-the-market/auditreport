"""s07 DeepSearch 재무 — 거래소 '감사보고서제출' 서식에 나오는 11개 계정을 연결·별도로 받아 → ds_fin_value

    python scripts/s07_deepsearch_fin.py [--scope con|sep] [--codes 005930,319660] [--limit-batches N] [--retry] [--no-gaap]
    python scripts/s07_deepsearch_fin.py --reparse      # 호출 없이 원본에서 값 테이블을 다시 만든다

나중에 거래소 서식 값(au_body_field)과 대조하려고 받는다. DART 요청은 보내지 않는다(DeepSearch 만).

대상   au_filing 에서 is_final=1 · subject='self' · corp_cls K·Y · stock_code 있음 → 고유 종목코드. 심볼은 'KRX:' + 종목코드.
호출   deepsearch 레포 skills/deepsearch 규칙을 따른다 (SKILL.md 규칙 1·4·5, B-1, C-4).
       - 재무는 GetFinancialStatements 로만 (자연어 재무 쿼리 금지).
       - 50개사를 한 번에: GetFinancialStatements(["KRX:a", "KRX:b", …], report_type="IFRS", consolidated=True|False,
         report_ids=["BalanceSheet","Income"], date_from=2022-01-01, date_to=2026-12-31)   (is_annual 기본 = 연간)
       - 키는 deepsearch 레포의 _ds_common.find_api_key() 가 찾는다. 키 값은 출력·로그·파일·인자 어디에도 쓰지 않는다.
       - 호출 사이 1.5초 이상 쉰다. 없는 종목코드는 오류 없이 빠진다(응답에 행이 없을 뿐).
       - 심볼은 따옴표로 감싼다. 안 감싸면 0088D0 같은 새 종목코드를 숫자로 읽어 묶음 전체가 실패한다.
기준   con = consolidated=True, sep = consolidated=False. 회계기준은 IFRS 를 먼저 부르고, IFRS 에 한 행도 없는 회사만
       report_type="GAAP" 로 다시 부른다. (IFRS 회사를 GAAP 로 부르면 NICE 가 GAAP 양식으로 바꾼 값이 나오므로 섞지 않는다.)
계정   이름(name_ko)을 정확히 맞춘다(부분일치 금지). account_id 는 업종마다 다르다(제조 11/5000 자산총계, 은행 A1/4000 …).
       재무상태표는 report_id 11·?1, 손익은 12·?2 (?=A 은행, B 증권, C 생보, D 손보, F 금융지주·종금, I 카드 …) 안에서만 찾는다.
       KEYS 의 후보 이름을 앞에서부터 보고 처음 있는 것을 쓴다. 매출은 금융업 손익(?2)이면 '영업수익'을 먼저 본다
       (보험사 2022 년에는 '수익'(9110) 이라는 다른 행이 있다). '[당기순이익]' 처럼 대괄호 붙은 참고 행은 쓰지 않는다.
       계정 행이 없으면 값을 넣지 않는다(DeepSearch 는 0 인 계정을 빼고 준다: 비지배지분 없는 회사, 매출 없는 바이오 등).
       ds_fin_period 에 그 결산기 재무제표가 있었는지 남기므로 '없음'과 '0'을 가를 수 있다.
단위   원. DeepSearch 값은 천원(또는 백만원) 단위에서 반올림돼 있다(삼성전자 연결 자산총계 514,531,948,000,000 vs 공시 …306,479).
재실행 ds_fin_company 에 (회사, 기준)이 있으면 건너뛴다. 묶음이 실패하면 ds_fin_batch 에 error 로 남고 그 회사들은
       ds_fin_company 에 안 들어가므로 다음 실행에서 다시 부른다. --retry 는 GAAP 까지 해 봐도 empty 인 회사를 다시 부른다.
       계정 규칙을 고치면 --reparse (원본에서 다시 만듦, 호출 없음).
원본   응답 그대로 logs/deepsearch/{scope}_{IFRS|GAAP}_{batch_id:05d}.json.gz (logs/ 는 git 제외 — DeepSearch 원시 값은 공개 저장소에 올리지 않는다).
한계   과거 연도 값은 원래 공시값과 재작성값이 섞여 있다(deepsearch 레포 research/restatement: 재작성된 회사·연도의 약 3/4 은
       재작성값, 구분 필드 없음). 외국 법인(9xxxxx)은 원화 환산값이다. 공시일 필드가 없다.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import LOGS, connect, dumps, log, now  # noqa: E402

DS_SCRIPTS = r"C:\Users\Peter\github\deepsearch\skills\deepsearch\scripts"
sys.path.insert(0, DS_SCRIPTS)
import _ds_common as ds  # noqa: E402

RAW = LOGS / "deepsearch"
BATCH = 50
PAUSE = 1.5                    # 호출 사이 최소 간격(초)
DATE_FROM, DATE_TO = "2022-01-01", "2026-12-31"

# (키, 표, {기준: 후보 name_ko 순서}) — 삼성전자·피에스케이·세아제강·KB금융·기업은행·미래에셋증권·삼성생명·삼성화재·
# 삼성카드·키움증권 2024 와 계정체계 xlsx(DeepSearch_재무계정체계_220706) 로 확인 (2026-12-19).
_ALL = ("con", "sep")
KEYS: list[tuple[str, str, dict[str, list[str]]]] = [
    ("assets",            "BS", dict.fromkeys(_ALL, ["자산총계"])),
    ("liabilities",       "BS", dict.fromkeys(_ALL, ["부채총계"])),
    ("equity",            "BS", dict.fromkeys(_ALL, ["자본총계"])),
    ("equity_parent",     "BS", dict.fromkeys(_ALL, ["지배기업소유주지분"])),
    ("nci",               "BS", dict.fromkeys(_ALL, ["비지배지분(소수주주지분)"])),
    ("capital",           "BS", dict.fromkeys(_ALL, ["자본금"])),
    # 제조 IFRS '수익' · 금융업 '영업수익' · GAAP '매출액'
    ("revenue",           "IS", dict.fromkeys(_ALL, ["수익", "영업수익", "매출액"])),
    ("op_income",         "IS", dict.fromkeys(_ALL, ["영업이익(손실)"])),
    # IFRS '…계속영업이익(손실)' · GAAP '…계속사업이익(손실)'
    ("pretax",            "IS", dict.fromkeys(_ALL, ["법인세비용차감전계속영업이익(손실)", "법인세비용차감전계속사업이익(손실)"])),
    # 연결 '총당기순이익'(금융업은 '총당기순이익(손실)') · 별도 '당기순이익(손실)'
    ("net_income",        "IS", {"con": ["총당기순이익", "총당기순이익(손실)", "당기순이익(손실)"],
                                 "sep": ["당기순이익(손실)", "총당기순이익", "총당기순이익(손실)"]}),
    ("net_income_parent", "IS", dict.fromkeys(_ALL, ["당기순이익지배기업지분"])),
]


def stmt_of(report_id: str) -> str | None:
    """report_id → 'BS'(재무상태표) / 'IS'(손익계산서) / None(현금흐름·자본변동 등)."""
    r = str(report_id or "")
    if r == "11" or (len(r) == 2 and r[0].isalpha() and r[1] == "1"):
        return "BS"
    if r == "12" or (len(r) == 2 and r[0].isalpha() and r[1] == "2"):
        return "IS"
    return None


def build_query(codes: list[str], scope: str, rtype: str) -> str:
    # 심볼은 따옴표로 감싼다: 따옴표 없이 KRX:0088D0 을 넣으면 '0088D0' 을 지수 표기 숫자(88.0)로 읽어
    # 묶음 전체가 AttributeError: 'Integer' object has no attribute 's' 로 실패한다 (2026-12-19).
    ents = ", ".join(f'"KRX:{c}"' for c in codes)
    return (f'GetFinancialStatements([{ents}], report_type="{rtype}", consolidated={scope == "con"}, '
            f'report_ids=["BalanceSheet","Income"], date_from={DATE_FROM}, date_to={DATE_TO})')


def extract(recs: list[dict], scope: str) -> tuple[dict, dict]:
    """응답 행 → (periods{(code, date): info}, values{(code, date, key): row})."""
    by_pd: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in recs:
        sym = str(r.get("symbol") or "")
        if not sym.startswith("KRX:") or not r.get("date"):
            continue
        by_pd[(sym[4:], str(r["date"])[:10])].append(r)
    periods, values = {}, {}
    for (code, d), rows in by_pd.items():
        idx: dict[tuple[str, str], dict] = {}
        rids = {"BS": None, "IS": None}
        for r in rows:
            st = stmt_of(r.get("report_id"))
            if st:
                rids[st] = rids[st] or str(r["report_id"])
                idx.setdefault((st, r.get("name_ko")), r)          # 같은 이름이 둘이면 앞의 것 (확인한 범위에서는 없음)
        nk = 0
        for key, st, cands in KEYS:
            names = cands[scope]
            if key == "revenue" and rids["IS"] not in (None, "12"):
                # 금융업 손익(A2·B2·C2·D2 …)은 '영업수익'이 매출. 보험사 2022 년에는 '수익'(C2/D2 9110) 이라는 다른 행이 따로 있다
                names = ["영업수익"] + [n for n in names if n != "영업수익"]
            for nm in names:
                r = idx.get((st, nm))
                if r is not None and r.get("value") is not None:
                    values[(code, d, key)] = r
                    nk += 1
                    break
        periods[(code, d)] = {"type_id": rows[0].get("type_id"), "bs": rids["BS"], "is": rids["IS"],
                              "n_rows": len(rows), "n_keys": nk, "entity": rows[0].get("entity_name")}
    return periods, values


def call(key: str, query: str) -> tuple[dict, list[dict]]:
    body = ds.compute(key, query, max_retries=3, retry_delay=10, timeout=300)
    pod = ds.result_pod(body)
    recs = (ds.dataframe_records(pod.get("content")) if pod else None) or []
    return body, recs


def run_batch(conn, key: str, codes: list[str], scope: str, rtype: str) -> tuple[str, int]:
    cur = conn.cursor()
    q = build_query(codes, scope, rtype)
    t0 = time.time()
    cur.execute("""INSERT INTO ds_fin_batch (fs_scope,report_type,n_codes,codes,query,status,started_at)
                   VALUES (%s,%s,%s,%s,%s,'running',%s)""", (scope, rtype, len(codes), dumps(codes), q, now()))
    bid = cur.lastrowid
    conn.commit()
    try:
        body, recs = call(key, q)
    except Exception as e:  # noqa: BLE001 — DeepSearchError·네트워크 등: 묶음을 error 로 남기고 다음 실행에서 다시
        cur.execute("UPDATE ds_fin_batch SET status='error', error=%s, sec=%s WHERE batch_id=%s",
                    (str(e)[:1000], round(time.time() - t0, 1), bid))
        conn.commit()
        return "error", 0
    RAW.mkdir(parents=True, exist_ok=True)
    raw = RAW / f"{scope}_{rtype}_{bid:05d}.json.gz"
    with gzip.open(raw, "wt", encoding="utf-8") as f:
        json.dump({"query": q, "fetched_at": str(now()), "response": body}, f, ensure_ascii=False)
    n_hit, n_val = store(cur, bid, codes, scope, rtype, recs)
    cur.execute("""UPDATE ds_fin_batch SET status='ok', n_rows=%s, n_hit_codes=%s, n_values=%s, raw_path=%s, sec=%s
                   WHERE batch_id=%s""", (len(recs), n_hit, n_val, str(raw.relative_to(LOGS.parent)).replace("\\", "/"),
                                          round(time.time() - t0, 1), bid))
    conn.commit()
    return "ok", n_val


def store(cur, bid: int, codes: list[str], scope: str, rtype: str, recs: list[dict]) -> tuple[int, int]:
    """응답 행 → ds_fin_period · ds_fin_value · ds_fin_company. (회사 수, 값 행 수)"""
    periods, values = extract(recs, scope)
    ts = now()
    for (code, d), p in periods.items():
        cur.execute("""REPLACE INTO ds_fin_period (stock_code,fs_scope,period_end,report_type,type_id,bs_report_id,is_report_id,
                       n_rows,n_keys,entity_name,batch_id,fetched_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (code, scope, d, rtype, p["type_id"], p["bs"], p["is"], p["n_rows"], p["n_keys"], p["entity"], bid, ts))
    rows = [(code, scope, d, k, str(r["report_id"]), str(r["account_id"]), r["name_ko"], r["value"], rtype,
             r.get("entity_name"), bid, ts) for (code, d, k), r in values.items()]
    if rows:
        cur.executemany("""REPLACE INTO ds_fin_value (stock_code,fs_scope,period_end,account_key,report_id,account_id,name_ko,
                           value,report_type,entity_name,batch_id,fetched_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", rows)
    hit = defaultdict(list)
    for (code, d) in periods:
        hit[code].append(d)
    for code in codes:
        ds_ = sorted(hit.get(code, []))
        if ds_:
            ent = periods[(code, ds_[-1])]["entity"]
            cur.execute("""REPLACE INTO ds_fin_company (stock_code,fs_scope,status,report_type,gaap_tried,entity_name,n_periods,
                           first_period,last_period,batch_id,updated_at) VALUES (%s,%s,'ok',%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (code, scope, rtype, int(rtype == "GAAP"), ent, len(ds_), ds_[0], ds_[-1], bid, ts))
        else:
            cur.execute("""REPLACE INTO ds_fin_company (stock_code,fs_scope,status,report_type,gaap_tried,batch_id,updated_at)
                           VALUES (%s,%s,'empty',NULL,%s,%s,%s)""", (code, scope, int(rtype == "GAAP"), bid, ts))
    return len(hit), len(rows)


def reparse(conn) -> None:
    """API 를 다시 부르지 않고 logs/deepsearch 원본에서 ds_fin_period·ds_fin_value·ds_fin_company 를 다시 만든다
    (계정 규칙을 고쳤을 때). 성공한 묶음을 batch_id 순서로 다시 넣으므로 마지막 상태는 수집 때와 같다."""
    cur = conn.cursor()
    cur.execute("SELECT batch_id, fs_scope, report_type, codes, raw_path FROM ds_fin_batch WHERE status='ok' ORDER BY batch_id")
    batches = cur.fetchall()
    for t in ("ds_fin_value", "ds_fin_period", "ds_fin_company"):
        cur.execute(f"DELETE FROM {t}")
    for bid, scope, rtype, codes, raw in batches:
        with gzip.open(LOGS.parent / raw, "rt", encoding="utf-8") as f:
            body = json.load(f)["response"]
        pod = ds.result_pod(body)
        recs = (ds.dataframe_records(pod.get("content")) if pod else None) or []
        n_hit, n_val = store(cur, bid, json.loads(codes), scope, rtype, recs)
        cur.execute("UPDATE ds_fin_batch SET n_hit_codes=%s, n_values=%s WHERE batch_id=%s", (n_hit, n_val, bid))
    conn.commit()
    log(f"원본 {len(batches)}개 묶음에서 다시 만듦")


def targets(cur) -> list[str]:
    cur.execute("""SELECT DISTINCT stock_code FROM au_filing
                   WHERE is_final=1 AND subject='self' AND corp_cls IN ('K','Y') AND stock_code IS NOT NULL AND stock_code<>''
                   ORDER BY stock_code""")
    return [r[0] for r in cur.fetchall()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=["con", "sep"], help="한 기준만 (기본: con 다음 sep)")
    ap.add_argument("--codes", help="쉼표로 종목코드 (시험용). 대상 목록 대신 이것만")
    ap.add_argument("--limit-batches", type=int, default=0, help="기준·회계기준마다 이만큼 묶음만")
    ap.add_argument("--retry", action="store_true", help="GAAP 까지 해 봐도 empty 인 회사를 IFRS 부터 다시")
    ap.add_argument("--no-gaap", action="store_true", help="GAAP 다시 부르기를 하지 않음")
    ap.add_argument("--batch", type=int, default=BATCH)
    ap.add_argument("--reparse", action="store_true", help="API 호출 없이 logs/deepsearch 원본에서 값 테이블을 다시 만든다")
    a = ap.parse_args()
    if a.reparse:
        reparse(connect())
        return

    key = ds.find_api_key()
    if not key:
        raise SystemExit("DeepSearch API 키를 찾지 못했습니다 (deepsearch 레포 루트 .env 의 API_KEY). 키 값은 출력하지 마세요.")
    conn = connect()
    cur = conn.cursor()
    codes = [c.strip() for c in a.codes.split(",") if c.strip()] if a.codes else targets(cur)
    log(f"대상 회사 {len(codes):,}개 · 기간 {DATE_FROM} ~ {DATE_TO} · 묶음 {a.batch}개사")

    last = [0.0]

    def paced(batch, scope, rtype):
        d = PAUSE - (time.time() - last[0])
        if d > 0:
            time.sleep(d)
        st, n = run_batch(conn, key, batch, scope, rtype)
        last[0] = time.time()
        return st, n

    t_all, stat = time.time(), Counter()
    for scope in ([a.scope] if a.scope else ["con", "sep"]):
        cur.execute("SELECT stock_code, status, gaap_tried FROM ds_fin_company WHERE fs_scope=%s", (scope,))
        done = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
        todo = [c for c in codes if c not in done or (a.retry and done[c][0] == "empty")]
        phases = [("IFRS", todo)]
        for rtype, lst in phases:
            batches = [lst[i:i + a.batch] for i in range(0, len(lst), a.batch)]
            if a.limit_batches:
                batches = batches[:a.limit_batches]
            log(f"[{scope} {rtype}] 회사 {len(lst):,}개 → 묶음 {len(batches)}개")
            for i, b in enumerate(batches, 1):
                st, n = paced(b, scope, rtype)
                stat[(scope, rtype, st)] += 1
                log(f"  [{scope} {rtype}] {i}/{len(batches)} {b[0]}~{b[-1]} {st} 값 {n:,}")
            if rtype == "IFRS" and not a.no_gaap:
                cur.execute("""SELECT stock_code FROM ds_fin_company WHERE fs_scope=%s AND status='empty' AND gaap_tried=0""",
                            (scope,))
                cand = set(r[0] for r in cur.fetchall())
                phases.append(("GAAP", [c for c in codes if c in cand]))
    log(f"끝 {time.time() - t_all:.0f}초 · 묶음 " + ", ".join(f"{k[0]}/{k[1]}/{k[2]} {v}" for k, v in sorted(stat.items())))

    cur.execute("""SELECT fs_scope, status, COALESCE(report_type,'-'), COUNT(*) FROM ds_fin_company
                   GROUP BY 1,2,3 ORDER BY 1,2,3""")
    for r in cur.fetchall():
        log(f"  회사 {r[0]} {r[1]} {r[2]}: {r[3]:,}")
    ne = sum(v for k, v in stat.items() if k[2] == "error")
    if ne:
        log(f"  이번 실행 실패 묶음 {ne}개 (ds_fin_batch.status='error') — 다시 돌리면 그 회사들을 다시 부른다")
    if not a.codes:
        cur.execute("SELECT fs_scope, COUNT(*) FROM ds_fin_company GROUP BY 1")
        got = dict(cur.fetchall())
        for sc in ("con", "sep"):
            if got.get(sc, 0) < len(codes):
                log(f"  {sc}: 아직 안 받은 회사 {len(codes) - got.get(sc, 0):,}개")


if __name__ == "__main__":
    main()
