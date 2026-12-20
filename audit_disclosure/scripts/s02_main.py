"""s02 DART 공시 화면(main.do) → au_main, [첨부정정] rcept_no_new 채우기

    python scripts/s02_main.py [--limit N] [--retry]

대상 = 최종본 · 회사 자신의 공시(subject='self', 자회사의 주요경영사항 제외) 중 [첨부정정] 행(시장 무관) ∪ 대상 시장(_common.MARKETS — 코스닥 K·유가 Y) 행. 화면을 한 번 열어 세 가지를 같이 읽는다.
  · family  <select id="family"> 본문 버전들 (최신이 맨 위, 공시 가족 전체)
  · att     <select id="att"> 첨부문서 (OpenDartReader attach_docs() 와 같은 목록, 공시 가족 전체)
  · 첫 viewDoc("rcpNo","dcmNo",…) = 화면이 띄우는 본문 문서 (s03 이 쓴다)

rcept_no_new (kospi-charter docs/01-수집사양.md R3 · seibro-api dart_report._get_rcept_no_new 그대로)
  [첨부정정]은 첨부만 갈아 끼운 공시라 화면에 본문이 없다(예: 피앤씨테크 20260320901791 은 화면에 [정정] 감사보고서만 뜬다).
  family 첫 옵션(가장 최근 본문)의 rcpNo 를 rcept_no_new 로 넣는다           → family_first
  그 번호가 rcept_no 보다 늦으면(첨부정정 뒤에 또 본문이 나옴)              → family_first_after_amend
  family 가 비어 있으면 rcept_no                                         → fallback_no_family
  화면을 받지 못하면 rcept_no                                            → fallback_not_fetched
  그 밖의 행(접두어 없음 · [기재정정] · [첨부추가])은 s01 이 rcept_no 로 채웠다 → self
  rcept_no_new 는 '본문이 담긴 공시' 포인터일 뿐, 어떤 행도 지우거나 배제하지 않는다.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import (MKT_SQL, Http, att_from_html, connect, dumps, family_from_html, first_viewdoc, gz, log, main_url,  # noqa: E402
                     now)


def save_main(cur, http: Http, rno: str) -> dict:
    """main.do 를 받아 au_main 에 넣고 {status, family, att, view} 를 돌려준다."""
    url = main_url(rno)
    try:
        html = http.get(url).text
    except RuntimeError as e:
        cur.execute("""REPLACE INTO au_main (rcept_no,status,url,error,fetched_at) VALUES (%s,'error',%s,%s,%s)""",
                    (rno, url, str(e)[:500], now()))
        return {"status": "error"}
    fam, att, v = family_from_html(html), att_from_html(html), first_viewdoc(html)
    st = "ok" if v else "no_viewdoc"
    cur.execute("""REPLACE INTO au_main (rcept_no,status,url,view_rcp_no,view_dcm_no,family_json,att_json,page_gz,fetched_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (rno, st, url, v and v["rcpNo"], v and v["dcmNo"], dumps(fam), dumps(att), gz(html), now()))
    return {"status": st, "family": fam, "att": att, "view": v}


def resolve_new(rno: str, res: dict) -> tuple[str, str]:
    if res["status"] == "error":
        return rno, "fallback_not_fetched"
    fam = res.get("family") or []
    if not fam:
        return rno, "fallback_no_family"
    new = fam[0]["rcpNo"]
    return new, ("family_first_after_amend" if new > rno else "family_first")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--retry", action="store_true", help="status 가 ok 가 아닌 화면도 다시 받는다")
    a = ap.parse_args()

    conn = connect()
    cur = conn.cursor()
    cur.execute(f"""SELECT f.rcept_no, f.rev_kind, f.corp_cls FROM au_filing f LEFT JOIN au_main m USING (rcept_no)
                    WHERE f.is_final=1 AND f.subject='self' AND (f.rev_kind='attach' OR f.corp_cls IN {MKT_SQL})
                      AND (m.rcept_no IS NULL {"OR m.status<>'ok'" if a.retry else ""}
                           OR (f.rev_kind='attach' AND f.rcept_no_new IS NULL)
                           {"OR f.rcept_no_new_src='fallback_not_fetched'" if a.retry else ""})
                    ORDER BY f.rcept_no""")
    todo = cur.fetchall()
    if a.limit:
        todo = todo[:a.limit]
    log(f"대상 {len(todo):,}건 (첨부정정 {sum(r[1] == 'attach' for r in todo)} · 시장별 {dict(Counter(r[2] for r in todo))})")

    http, stat = Http(delay=0.8), Counter()
    for i, (rno, rev, _) in enumerate(todo, 1):
        cur.execute("SELECT status, family_json FROM au_main WHERE rcept_no=%s", (rno,))
        got = cur.fetchone()
        if got and got[0] == "ok" and not a.retry:
            res = {"status": "ok", "family": json.loads(got[1] or "[]")}
        else:
            res = save_main(cur, http, rno)
        stat[res["status"]] += 1
        if rev == "attach":
            new, src = resolve_new(rno, res)
            cur.execute("UPDATE au_filing SET rcept_no_new=%s, rcept_no_new_src=%s WHERE rcept_no=%s", (new, src, rno))
            stat[src] += 1
        conn.commit()
        if i % 100 == 0:
            log(f"  {i:,}/{len(todo):,} {dict(stat)}")
    log(f"끝 {dict(stat)}")


if __name__ == "__main__":
    main()
