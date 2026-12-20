"""s05 대상 시장(코스닥·유가, 자회사의 주요경영사항 제외) 공시의 첨부 '감사보고서'·'연결감사보고서' 최신본 → au_attach (선택) · au_attach_doc (원문)

    python scripts/s05_attach.py [--limit N] [--retry]

절차는 kospi-charter 의 정관 첨부 수집(s04_charter.py, docs/01-수집사양.md R5)을 그대로 따른다.
  R5-1 첨부 목록  s02 가 받은 공시 화면(au_main.att_json) = <select id="att"> (OpenDartReader attach_docs() 와 같은 목록).
                 이 목록은 공시 가족 전체라 원본·정정본 어느 번호로 열어도 같다. [정정] 문서와 옛 문서가 함께 나온다.
  R5-2 고르기    제목 'YYYY.MM.DD [태그] 이름' 에서 이름(공백 제거)이 '감사보고서' → sep, '연결감사보고서' → con.
                 여럿이면 날짜가 가장 늦은 것 → 같은 날이면 [정정] 붙은 것 → 목록 앞쪽. 후보 수는 n_cands.
                 (예: 인지디스플레 [기재정정] 20260320902060 → 감사보고서는 2025.03.21 원본, 연결은 2026.03.20 [정정])
                 그 이름이 없으면 status='absent' (연결재무제표가 없는 회사 등) — 다시 시도하지 않는다.
  R5-3 원문      첨부 화면 main.do?rcpNo&dcmNo 의 목차 노드(sub_docs 규칙) → 없으면 첫 viewDoc → viewer.do HTML.
                 노드가 겹치면 바깥 노드만, 여럿이면 <!-- node k --> 로 이어 붙인다.
  R5-6 한 번만   문서(rcpNo·dcmNo)마다 한 번만 받는다(au_attach_doc). 여러 공시가 같은 문서를 가리키면 그대로 공유한다.
이미지·PDF 는 받지 않는다(감사보고서는 글·표 HTML).
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import MKT_SQL, Http, connect, dumps, fetch_doc, gz, log, now  # noqa: E402

KINDS = {"감사보고서": "sep", "연결감사보고서": "con"}


def pick(cands: list[dict]) -> dict:
    """kospi-charter s04_charter.pick 과 같은 규칙: 날짜 → [정정] → 목록 앞쪽."""
    return max(cands, key=lambda a: (a["date"], "[정정]" in a["tags"], -a["order"]))


def fetch_attach_doc(cur, http: Http, rcp: str, dcm: str, url: str) -> str:
    cur.execute("SELECT status FROM au_attach_doc WHERE att_rcp_no=%s AND att_dcm_no=%s", (rcp, dcm))
    got = cur.fetchone()
    if got and got[0] == "ok":
        return "ok"
    try:
        page = http.get(url).text
        urls, html = fetch_doc(http, page)
    except RuntimeError as e:
        cur.execute("""REPLACE INTO au_attach_doc (att_rcp_no,att_dcm_no,status,url,error,fetched_at)
                       VALUES (%s,%s,'error',%s,%s,%s)""", (rcp, dcm, url, str(e)[:500], now()))
        return "error"
    st = "ok" if urls and len(html) > 1000 else "empty"
    cur.execute("""REPLACE INTO au_attach_doc (att_rcp_no,att_dcm_no,status,url,viewer_urls,n_nodes,html_gz,html_bytes,fetched_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (rcp, dcm, st, url, dumps(urls), len(urls), gz(html), len(html.encode("utf-8")), now()))
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--retry", action="store_true", help="error 인 선택·문서를 다시 받는다")
    a = ap.parse_args()

    conn = connect()
    cur = conn.cursor()
    cur.execute(f"""SELECT f.rcept_no, m.att_json FROM au_filing f JOIN au_main m USING (rcept_no)
                    WHERE f.is_final=1 AND f.corp_cls IN {MKT_SQL} AND f.subject='self' AND m.status='ok'
                      AND (NOT EXISTS (SELECT 1 FROM au_attach x WHERE x.rcept_no=f.rcept_no)
                           {"OR EXISTS (SELECT 1 FROM au_attach x WHERE x.rcept_no=f.rcept_no AND x.status='error')" if a.retry else ""})
                    ORDER BY f.rcept_no""")
    todo = cur.fetchall()
    cur.execute(f"""SELECT COUNT(*) FROM au_filing f LEFT JOIN au_main m USING (rcept_no)
                   WHERE f.is_final=1 AND f.corp_cls IN {MKT_SQL} AND f.subject='self' AND (m.rcept_no IS NULL OR m.status<>'ok')""")
    n_nomain = cur.fetchone()[0]
    if a.limit:
        todo = todo[:a.limit]
    log(f"첨부 대상 공시 {len(todo):,}건" + (f" · 공시 화면 없음(s02 먼저/실패) {n_nomain}건" if n_nomain else ""))

    http, stat, other_names = Http(delay=0.8), Counter(), Counter()
    for i, (rno, att_json) in enumerate(todo, 1):
        att = json.loads(att_json or "[]")
        by_kind: dict[str, list] = {"sep": [], "con": []}
        for x in att:
            n = re.sub(r"\s", "", x["name"])
            if n in KINDS:
                by_kind[KINDS[n]].append(x)
            elif "감사보고서" in n:
                other_names[n] += 1
        for kind, cands in by_kind.items():
            if not cands:
                cur.execute("""REPLACE INTO au_attach (rcept_no,att_kind,status,n_cands,picked_at)
                               VALUES (%s,%s,'absent',0,%s)""", (rno, kind, now()))
                stat[f"{kind}_absent"] += 1
                continue
            p = pick(cands)
            st = fetch_attach_doc(cur, http, p["rcpNo"], p["dcmNo"], p["url"])
            cur.execute("""REPLACE INTO au_attach (rcept_no,att_kind,status,att_title,att_date,att_tags,att_rcp_no,att_dcm_no,
                                                   url,n_cands,error,picked_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (rno, kind, "ok" if st in ("ok", "empty") else "error", p["title"], p["date"], p["tags"] or None,
                         p["rcpNo"], p["dcmNo"], p["url"], len(cands), None if st != "error" else "원문 받기 실패", now()))
            stat[f"{kind}_{st}"] += 1
        conn.commit()
        if i % 50 == 0:
            log(f"  {i:,}/{len(todo):,} {dict(stat)}")
    log(f"끝 {dict(stat)}")
    if other_names:
        log("이름에 '감사보고서'가 들었지만 고르지 않은 첨부: " + ", ".join(f"{k}={v}" for k, v in other_names.most_common(15)))


if __name__ == "__main__":
    main()
