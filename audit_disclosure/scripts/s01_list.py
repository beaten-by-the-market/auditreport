"""s01 감사보고서제출 공시 목록 → au_filing  (OpenDART list.json)

    python scripts/s01_list.py [--bgn 20240101] [--end 오늘] [--force]

규칙
- 거래소공시 전체를 받는다: pblntf_ty=I, last_reprt_at=Y (= OpenDartReader final=True, 최종본만).
  고유번호 없이 기간 검색은 3개월까지라 3개월 창으로 나눈다. 시장(corp_cls)은 거르지 않는다.
- 그 안에서 보고서명 접두어([기재정정] 등)를 뗀 이름이 '감사보고서제출'(+ 괄호 설명)인 것만 남긴다 (_common.parse_report_nm).
  '감사보고서 제출 지연'·'제출기한 연장' 같은 기타경영사항은 이름이 달라 빠진다. 빠진 이름 중 '감사보고서'가 든 것은
  logs/list/{bgn}_{end}_rejected.csv 에 건수와 함께 남긴다.
- rev_kind: [기재정정]=content · [첨부정정]=attach · [첨부추가]=add · 접두어 없음=original.
- rcept_no_new (kospi-charter R3 · seibro-api _get_rcept_no_new 규칙): [첨부정정]이 아니면 자기 자신(self).
  [첨부정정]은 s02 가 DART 화면 family 첫 옵션으로 채운다.
- 재실행: 창이 끝난 뒤(end_de < 수집일) 받은 창은 건너뛴다(--force 로 다시). 다시 받은 창에서 이전에 있던 행이
  안 나오면(그 뒤 정정되어 최종본이 바뀜) is_final=0 으로 둔다. 행을 지우지 않는다.
- 받은 목록 원본(거래소공시 전체)은 logs/list/{bgn}_{end}.json.gz 에 남긴다.
"""
import argparse
import csv
import gzip
import json
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import LIST_URL, LOGS, Http, Keys, clean_nm, connect, log, now, parse_report_nm, read_env, windows  # noqa: E402


def fetch_window(http: Http, keys: Keys, b: str, e: str) -> tuple[list[dict], int, int, bool]:
    rows, page, total, pages = [], 1, 0, 0
    while True:
        jo = None
        for _ in range(6):
            try:
                r = http.get(LIST_URL, params={"crtfc_key": keys.cur, "bgn_de": b, "end_de": e, "pblntf_ty": "I",
                                               "last_reprt_at": "Y", "page_no": page, "page_count": 100})
                jo = r.json()
            except (RuntimeError, ValueError) as ex:     # 끝내 못 받음 → 이 창은 partial, 다음 실행 때 다시
                log(f"받기 실패 {b}-{e} p{page}: {ex}")
                return rows, total, pages, False
            st = jo.get("status")
            if st == "020":
                log("키 한도(020) → 다음 키")
                keys.rotate()
                continue
            if st in ("800", "900", "901"):
                log(f"OpenDART {st} {jo.get('message')} — 30초 뒤 다시")
                time.sleep(30)
                continue
            break
        st = jo.get("status")
        if st == "013":
            return rows, 0, 0, True
        if st != "000":
            log(f"오류 {b}-{e} p{page}: {jo}")
            return rows, total, pages, False
        total, pages = int(jo["total_count"]), int(jo["total_page"])
        rows += jo["list"]
        if page % 50 == 0 or page == pages:
            log(f"  {b}-{e} {page}/{pages}쪽 ({len(rows):,}/{total:,})")
        if page >= pages:
            return rows, total, pages, True
        page += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bgn", default="20240101")
    ap.add_argument("--end", default=date.today().strftime("%Y%m%d"))
    ap.add_argument("--force", action="store_true", help="이미 받은 창도 다시 받는다")
    a = ap.parse_args()

    env = read_env()
    keys, http = Keys(env), Http(delay=1.0)
    conn = connect(env)
    cur = conn.cursor()
    (LOGS / "list").mkdir(parents=True, exist_ok=True)
    rejected = Counter()

    for b, e in windows(a.bgn, a.end):
        cur.execute("SELECT status, collected_at FROM au_list_window WHERE bgn_de=%s AND end_de=%s", (b, e))
        done = cur.fetchone()
        if done and done[0] == "done" and done[1].strftime("%Y%m%d") > e and not a.force:
            log(f"{b}-{e} 이미 받음 ({done[1]}) — 건너뜀")
            continue
        log(f"{b}-{e} 목록 받기")
        rows, total, pages, ok = fetch_window(http, keys, b, e)
        with gzip.open(LOGS / "list" / f"{b}_{e}.json.gz", "wt", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)

        t = now()
        keep, seen = [], set()
        for x in rows:
            p = parse_report_nm(x["report_nm"])
            if p is None:
                nm = clean_nm(x["report_nm"])
                if "감사보고서" in nm:
                    rejected[nm] += 1
                continue
            if x["rcept_no"] in seen:
                continue
            seen.add(x["rcept_no"])
            keep.append((x["rcept_no"], x["corp_code"], x["corp_name"], x.get("stock_code") or None,
                         x.get("corp_cls"), (x.get("rm") or "").strip() or None, clean_nm(x["report_nm"]),
                         p["rev_kind"], p["subject"], p["name_note"], x["rcept_dt"], x.get("flr_nm"),
                         None if p["rev_kind"] == "attach" else x["rcept_no"],
                         None if p["rev_kind"] == "attach" else "self", b, t, t))
        cur.executemany(
            """INSERT INTO au_filing (rcept_no, corp_code, corp_name, stock_code, corp_cls, rm, report_nm, rev_kind,
                                      subject, name_note, rcept_dt, flr_nm, rcept_no_new, rcept_no_new_src,
                                      list_bgn_de, first_seen_at, last_seen_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON DUPLICATE KEY UPDATE corp_name=VALUES(corp_name), stock_code=VALUES(stock_code),
                    corp_cls=VALUES(corp_cls), rm=VALUES(rm), report_nm=VALUES(report_nm), rev_kind=VALUES(rev_kind),
                    subject=VALUES(subject), name_note=VALUES(name_note), flr_nm=VALUES(flr_nm),
                    rcept_no_new=COALESCE(au_filing.rcept_no_new, VALUES(rcept_no_new)),
                    rcept_no_new_src=COALESCE(au_filing.rcept_no_new_src, VALUES(rcept_no_new_src)),
                    is_final=1, list_bgn_de=VALUES(list_bgn_de), last_seen_at=VALUES(last_seen_at)""", keep)
        n_gone = 0
        if ok:   # 창 전체를 받았을 때만: 이번에 안 나온 예전 행 = 그 뒤 정정되어 최종본이 아님
            n_gone = cur.execute("UPDATE au_filing SET is_final=0 WHERE list_bgn_de=%s AND last_seen_at<%s AND is_final=1",
                                 (b, t))
        cur.execute("""REPLACE INTO au_list_window (bgn_de,end_de,total_count,n_rows,n_audit,n_pages,status,collected_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (b, e, total, len(rows), len(keep), pages, "done" if ok else "partial", t))
        conn.commit()
        cls = Counter(k[4] for k in keep)
        log(f"{b}-{e} 거래소공시 {len(rows):,}건 중 감사보고서제출 {len(keep):,}건 {dict(cls)} · 최종본에서 빠진 예전 행 {n_gone}")
        with (LOGS / "list" / f"{b}_{e}_rejected.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["report_nm", "n"])
            w.writerows(rejected.most_common())
        rejected.clear()

    cur.execute("""SELECT corp_cls, rev_kind, COUNT(*) FROM au_filing WHERE is_final=1 GROUP BY 1,2 ORDER BY 1,2""")
    log("au_filing (최종본) 시장·정정구분: " + ", ".join(f"{c}/{k}={n}" for c, k, n in cur.fetchall()))


if __name__ == "__main__":
    main()
