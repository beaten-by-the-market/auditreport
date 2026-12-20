"""s06 감사보고서 첨부가 없는 공시 → '기타공시첨부서류' 원문과 그 안의 파일(PDF 감사보고서)

    python scripts/s06_etc_attach.py [--limit N] [--retry]

대상 = s05 에서 감사보고서(sep) 첨부가 absent 인 대상 시장(코스닥·유가) 공시. 코스닥은 2024-01 ~ 2026-12 수집에서 55건, 모두 외국 법인
(엑세스바이오 · 코오롱티슈진 · 소마젠 …)이고 첨부가 '기타공시첨부서류' 하나뿐이다. 그 원문은 감사보고서 본문이 아니라
PDF 내려받기 링크만 있는 안내 쪽이다(예: 엑세스바이오 20240318900876 → '…_별도_감사보고서_FY2023_Final.pdf',
'…_연결_감사보고서_FY2023_Final.pdf').

  1) 고르기   att 에서 이름(공백 제거)이 '기타공시첨부서류' 인 것, 여럿이면 s05 와 같은 규칙(날짜 → [정정] → 목록 앞쪽)
             → au_attach (att_kind='etc'). 없으면 status='absent'.
  2) 원문     s05 와 같은 절차(첨부 화면 → 노드 → viewer.do) → au_attach_doc
  3) 파일     원문의 <a href="/report/download.do?dcmNo=…&flNm=…"> 를 순서대로 받는다 (kospi-charter R5-4·R5-8 과 같은 방식:
             Referer = viewer 주소, PDF 는 '%PDF' 로 시작하는지 확인). 같은 href 는 한 번만. → au_attach_file
             file_kind 는 파일 이름으로: '내부회계'(내부회계관리제도 운영보고서) → other, '연결'·consolidated → con,
             '별도'·'개별'·separate·standalone → sep, 표시 없음 → unknown (감사보고서가 하나뿐인 회사가 많다).
"""
import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, unquote_plus, urljoin, urlparse

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).parent))
from _common import DART_WEB, MKT_SQL, Http, connect, log, now, ungz  # noqa: E402
from s05_attach import fetch_attach_doc, pick  # noqa: E402

ETC_NAME = "기타공시첨부서류"


def file_kind(name: str) -> str:
    """파일 이름으로: 내부회계관리제도 보고서 → other, 연결 → con, 별도·개별·standalone → sep, 표시 없음 → unknown."""
    n = name.lower()
    if "내부회계" in n or "icfr" in n:
        return "other"
    if "연결" in n or "consolidated" in n:
        return "con"
    if "별도" in n or "개별" in n or "separate" in n or "standalone" in n:
        return "sep"
    return "unknown"


def file_links(html: str) -> list[tuple[str, str]]:
    """원문 안 download.do 링크 (주소, 파일 이름) — 나온 순서, 같은 주소는 한 번."""
    out, seen = [], set()
    for a in BeautifulSoup(html, "lxml").find_all("a", href=True):
        href = a["href"].strip()
        if "download.do" not in href:
            continue
        url = urljoin(DART_WEB + "/", href)
        if url in seen:
            continue
        seen.add(url)
        q = parse_qs(urlparse(url).query)
        name = unquote_plus(q.get("flNm", [""])[0]) or " ".join(a.get_text(" ").split())
        out.append((url, name))
    return out


def fetch_files(cur, http: Http, rcp: str, dcm: str, retry: bool) -> Counter:
    stat = Counter()
    cur.execute("SELECT html_gz, viewer_urls FROM au_attach_doc WHERE att_rcp_no=%s AND att_dcm_no=%s AND status='ok'",
                (rcp, dcm))
    got = cur.fetchone()
    if not got:
        return stat
    html, referer = ungz(got[0]), (json.loads(got[1] or "[]") or [DART_WEB])[0]
    for seq, (url, name) in enumerate(file_links(html)):
        cur.execute("SELECT status FROM au_attach_file WHERE att_rcp_no=%s AND att_dcm_no=%s AND file_seq=%s", (rcp, dcm, seq))
        old = cur.fetchone()
        if old and (old[0] == "ok" or not retry):
            stat[f"file_{old[0]}_kept"] += 1
            continue
        kind = file_kind(name)
        try:
            b = http.get(url, headers={"Referer": referer}).content
        except RuntimeError as e:
            cur.execute("""REPLACE INTO au_attach_file (att_rcp_no,att_dcm_no,file_seq,file_name,file_kind,status,url,error,fetched_at)
                           VALUES (%s,%s,%s,%s,%s,'error',%s,%s,%s)""", (rcp, dcm, seq, name[:300], kind, url, str(e)[:500], now()))
            stat["file_error"] += 1
            continue
        is_pdf = name.lower().endswith(".pdf")
        st = "ok" if (b.startswith(b"%PDF") or not is_pdf) and len(b) > 0 else "not_pdf"
        cur.execute("""REPLACE INTO au_attach_file (att_rcp_no,att_dcm_no,file_seq,file_name,file_kind,status,url,file_bytes,sha256,
                                                    body,fetched_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (rcp, dcm, seq, name[:300], kind, st, url, len(b), hashlib.sha256(b).hexdigest(), b, now()))
        stat[f"file_{st}_{kind}"] += 1
    return stat


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--retry", action="store_true", help="error 인 원문·파일을 다시 받는다")
    a = ap.parse_args()

    conn = connect()
    cur = conn.cursor()
    cur.execute(f"""SELECT f.rcept_no, f.corp_name, m.att_json FROM au_filing f
                    JOIN au_attach s ON s.rcept_no=f.rcept_no AND s.att_kind='sep' AND s.status='absent'
                    JOIN au_main m ON m.rcept_no=f.rcept_no
                    WHERE f.is_final=1 AND f.corp_cls IN {MKT_SQL} AND f.subject='self'
                      AND (NOT EXISTS (SELECT 1 FROM au_attach x WHERE x.rcept_no=f.rcept_no AND x.att_kind='etc')
                           {"OR TRUE" if a.retry else ""})
                    ORDER BY f.rcept_no""")
    todo = cur.fetchall()
    if a.limit:
        todo = todo[:a.limit]
    log(f"감사보고서 첨부 없는 공시 {len(todo)}건 → 기타공시첨부서류")

    http, stat = Http(delay=0.8), Counter()
    for i, (rno, name, att_json) in enumerate(todo, 1):
        cands = [x for x in json.loads(att_json or "[]") if re.sub(r"\s", "", x["name"]) == ETC_NAME]
        if not cands:
            cur.execute("""REPLACE INTO au_attach (rcept_no,att_kind,status,n_cands,picked_at) VALUES (%s,'etc','absent',0,%s)""",
                        (rno, now()))
            stat["etc_absent"] += 1
            conn.commit()
            continue
        p = pick(cands)
        st = fetch_attach_doc(cur, http, p["rcpNo"], p["dcmNo"], p["url"])
        cur.execute("""REPLACE INTO au_attach (rcept_no,att_kind,status,att_title,att_date,att_tags,att_rcp_no,att_dcm_no,
                                               url,n_cands,error,picked_at) VALUES (%s,'etc',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (rno, "ok" if st in ("ok", "empty") else "error", p["title"], p["date"], p["tags"] or None,
                     p["rcpNo"], p["dcmNo"], p["url"], len(cands), None if st != "error" else "원문 받기 실패", now()))
        stat[f"etc_{st}"] += 1
        if st != "error":
            stat.update(fetch_files(cur, http, p["rcpNo"], p["dcmNo"], a.retry))
        conn.commit()
        if i % 10 == 0:
            log(f"  {i}/{len(todo)} {dict(stat)}")
    log(f"끝 {dict(stat)}")


if __name__ == "__main__":
    main()
