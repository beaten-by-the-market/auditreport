"""s03 코스닥 감사보고서제출 공시 본문 HTML → au_body

    python scripts/s03_body.py [--limit N] [--retry]

대상 = 최종본 · corp_cls IN _common.MARKETS(K·Y) · subject='self'(자회사의 주요경영사항 제외) 행의 rcept_no_new (본문이 담긴 공시). [첨부정정]은 s02 가 정한 원래 본문 번호다.
  1) 그 번호의 main.do 화면(au_main, 없으면 받아 넣음)에서 문서 노드(OpenDartReader sub_docs() 규칙 — 목차 노드,
     없으면 첫 viewDoc)를 찾는다. 감사보고서제출 공시는 보통 노드 없이 viewDoc("…","dcmNo","0","0","0","HTML") 하나다.
  2) viewer.do 를 받아 HTML 그대로 gzip 저장한다. 노드가 여럿이면 <!-- node k --> 로 이어 붙인다.
status: ok(표 1개 이상) · empty(받았지만 표 없음) · error(받지 못함).
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import MKT_SQL, Http, connect, fetch_doc, gz, log, main_url, now, ungz  # noqa: E402
from s02_main import save_main  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--retry", action="store_true", help="status 가 ok 가 아닌 본문도 다시 받는다")
    a = ap.parse_args()

    conn = connect()
    cur = conn.cursor()
    cur.execute(f"""SELECT DISTINCT f.rcept_no_new FROM au_filing f LEFT JOIN au_body b ON b.rcept_no=f.rcept_no_new
                    WHERE f.is_final=1 AND f.corp_cls IN {MKT_SQL} AND f.subject='self' AND f.rcept_no_new IS NOT NULL
                      AND (b.rcept_no IS NULL {"OR b.status<>'ok'" if a.retry else ""})
                    ORDER BY 1""")
    todo = [r[0] for r in cur.fetchall()]
    cur.execute(f"SELECT COUNT(*) FROM au_filing WHERE is_final=1 AND corp_cls IN {MKT_SQL} AND subject='self' AND rcept_no_new IS NULL")
    n_wait = cur.fetchone()[0]
    if a.limit:
        todo = todo[:a.limit]
    log(f"본문 대상 {len(todo):,}건" + (f" · rcept_no_new 미정(s02 먼저) {n_wait}건" if n_wait else ""))

    http, stat = Http(delay=0.8), Counter()
    for i, rno in enumerate(todo, 1):
        cur.execute("SELECT status, page_gz FROM au_main WHERE rcept_no=%s", (rno,))
        got = cur.fetchone()
        if not got or got[0] != "ok":
            save_main(cur, http, rno)
            conn.commit()
            cur.execute("SELECT status, page_gz FROM au_main WHERE rcept_no=%s", (rno,))
            got = cur.fetchone()
        if not got or got[0] != "ok":
            cur.execute("""REPLACE INTO au_body (rcept_no,status,main_url,error,fetched_at) VALUES (%s,'error',%s,%s,%s)""",
                        (rno, main_url(rno), f"화면 {got[0] if got else '없음'}", now()))
            conn.commit()
            stat["error"] += 1
            continue
        try:
            urls, html = fetch_doc(http, ungz(got[1]))
        except RuntimeError as e:
            cur.execute("""REPLACE INTO au_body (rcept_no,status,main_url,error,fetched_at) VALUES (%s,'error',%s,%s,%s)""",
                        (rno, main_url(rno), str(e)[:500], now()))
            conn.commit()
            stat["error"] += 1
            continue
        n_tables = html.lower().count("<table")
        st = "ok" if n_tables else "empty"
        dcm = urls[0].split("dcmNo=")[1].split("&")[0] if urls else None
        cur.execute("""REPLACE INTO au_body (rcept_no,status,dcm_no,main_url,viewer_url,viewer_urls,html_gz,html_bytes,
                                             n_tables,fetched_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (rno, st, dcm, main_url(rno), urls[0] if urls else None, json.dumps(urls), gz(html),
                     len(html.encode("utf-8")), n_tables, now()))
        conn.commit()
        stat[st] += 1
        if i % 100 == 0:
            log(f"  {i:,}/{len(todo):,} {dict(stat)}")
    log(f"끝 {dict(stat)}")


if __name__ == "__main__":
    main()
