"""공용 — 환경(.env) · MySQL · 요청 속도 제한 · 보고서명 해석 · DART 화면 해석

요청 규칙은 case-projects/kospi-charter/scripts/_common.py 의 Http 를 따른다.
  DART 웹(dart.fss.or.kr)은 IP 당 1분 100건이 한도 → 호스트마다 분당 80건, 최소 간격을 둔다.
  OpenDART 도 IP 단위로 막는다. 같은 PC 에서 다른 OpenDART·DART 수집과 동시에 돌리지 않는다.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import sys
import time
from collections import deque
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import pymysql
import requests

# 파이프(tee)로 내보낼 때 Windows 는 cp949 로 써서 '—' 같은 글자에서 죽는다 → 출력은 늘 UTF-8, 못 쓰는 글자는 바꿔 쓴다
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
ENV_PATH = os.environ.get("AUDIT_ENV", r"C:\Users\Peter\Desktop\project_holding\.env")
DB = "dart_audit"
# s02~s06 대상 시장 (OpenDART corp_cls). 코스닥(2026-12-18)에 이어 유가(같은 날 사용자 지시). 환경변수 AUDIT_MARKETS=K 처럼 바꿀 수 있다
MARKETS = tuple(m.strip() for m in os.environ.get("AUDIT_MARKETS", "K,Y").split(",") if m.strip())
MKT_SQL = "(" + ",".join(f"'{m}'" for m in MARKETS) + ")"
DART_WEB = "https://dart.fss.or.kr"
LIST_URL = "https://opendart.fss.or.kr/api/list.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


# ── 환경 · DB ───────────────────────────────────────────────────────────────
def read_env(path: str = ENV_PATH) -> dict[str, str]:
    env = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("\"'")
    return env


def connect(env: dict | None = None, database: str | None = DB):
    env = env or read_env()
    return pymysql.connect(host=env.get("MYSQL_HOST", "localhost"), port=int(env.get("MYSQL_PORT") or 3306),
                           user=env["MYSQL_USER"], password=env["MYSQL_PASSWORD"], database=database,
                           charset="utf8mb4", read_timeout=600, autocommit=False)


def gz(text: str) -> bytes:
    return gzip.compress(text.encode("utf-8"))


def ungz(b: bytes) -> str:
    return gzip.decompress(b).decode("utf-8")


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


def log(msg: str) -> None:
    print(f"{datetime.now():%H:%M:%S} {msg}", flush=True)


class Keys:
    """.env 의 DART_API_KEY* 를 차례로 쓴다. 한도 초과(020)면 다음 키."""

    def __init__(self, env: dict):
        ks = [v for k, v in sorted(env.items()) if k.startswith("DART_API_KEY") and v]
        self.keys, self.i = list(dict.fromkeys(ks)), 0
        if not self.keys:
            raise SystemExit(".env 에 DART_API_KEY 가 없습니다")

    @property
    def cur(self) -> str:
        return self.keys[self.i]

    def rotate(self) -> None:
        self.i += 1
        if self.i >= len(self.keys):
            raise SystemExit("모든 OpenDART 키가 한도를 넘었습니다 (020)")


# ── 요청 ─────────────────────────────────────────────────────────────────────
OFFLINE_MAX_WAIT = 6 * 3600     # 회선이 이보다 오래 끊기면 기다리기를 그만두고 평소 실패 처리로 넘긴다


def online() -> bool:
    """내 인터넷 회선이 살아 있나 — 공용 DNS(1.1.1.1·8.8.8.8) 53번 포트에 TCP 로 붙어 본다(데이터는 보내지 않음).
    DART 만 안 되는 경우(서버 오류·차단)와 회선이 끊긴 경우를 가르는 용도."""
    import socket

    for host in ("1.1.1.1", "8.8.8.8"):
        try:
            socket.create_connection((host, 53), timeout=5).close()
            return True
        except OSError:
            pass
    return False


def wait_until_online() -> bool:
    """회선이 끊겼으면 돌아올 때까지 15초 간격으로 기다리고 True. 회선이 살아 있으면(=DART 쪽 문제) 바로 False."""
    if online():
        return False
    t0 = time.time()
    log("인터넷 연결 끊김 — 돌아올 때까지 기다린다")
    while not online():
        if time.time() - t0 > OFFLINE_MAX_WAIT:
            log(f"{OFFLINE_MAX_WAIT // 3600}시간 넘게 끊김 — 기다리기를 그만둔다")
            return False
        time.sleep(15)
    log(f"인터넷 연결 돌아옴 ({time.time() - t0:.0f}초 끊김) — 같은 요청을 다시")
    time.sleep(5)
    return True


class Http:
    """호스트마다 순차로, 최소 간격과 분당 상한을 두고 부른다 (kospi-charter Http 와 같은 규칙)."""

    PER_MIN = {"dart.fss.or.kr": 80, "opendart.fss.or.kr": 80}
    _hosts: dict[str, dict] = {}

    def __init__(self, delay: float = 0.8, timeout: int = 60, tries: int = 4):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        self.delay, self.timeout, self.tries = delay, timeout, tries
        self.consec_fail = 0

    def _wait(self, url: str) -> None:
        host = urlparse(url).hostname or ""
        st = Http._hosts.setdefault(host, {"last": 0.0, "q": deque()})
        d = self.delay - (time.time() - st["last"])
        if d > 0:
            time.sleep(d)
        cap = self.PER_MIN.get(host)
        if cap:
            q = st["q"]
            while True:
                t = time.time()
                while q and t - q[0] >= 60:
                    q.popleft()
                if len(q) < cap:
                    break
                time.sleep(60 - (t - q[0]) + 0.2)
            q.append(time.time())
        st["last"] = time.time()

    def get(self, url: str, **kw) -> requests.Response:
        err, i = None, 0
        while i < self.tries:
            self._wait(url)
            try:
                r = self.s.get(url, timeout=self.timeout, **kw)
                if r.status_code in (429, 500, 502, 503, 504):
                    raise requests.HTTPError(f"HTTP {r.status_code}")
                r.raise_for_status()
                if not r.encoding or r.encoding.lower() == "iso-8859-1":
                    r.encoding = "utf-8"
                self.consec_fail = 0
                return r
            except (requests.ConnectionError, requests.Timeout) as e:
                err = e
                if wait_until_online():          # 내 회선이 끊긴 것 — 돌아온 뒤 같은 요청을 다시 (시도 횟수에 넣지 않음)
                    continue
            except Exception as e:  # noqa: BLE001 — 그 밖의 오류도 재시도
                err = e
            time.sleep(3 * (2 ** i))
            i += 1
        self.consec_fail += 1
        if self.consec_fail >= 5:
            log(f"연속 실패 {self.consec_fail}건 — 차단으로 보고 600초 쉰다")
            time.sleep(600)
            self.consec_fail = 0
        raise RuntimeError(f"GET 실패 {url}: {err}")


# ── 조회 창 ──────────────────────────────────────────────────────────────────
def windows(bgn: str, end: str):
    """3개월 단위 창 (OpenDART list.json 은 고유번호 없이 3개월까지만 검색된다). 1월 1일에서 시작하면 분기와 같다."""
    import calendar

    s = date(int(bgn[:4]), int(bgn[4:6]), int(bgn[6:]))
    e = date(int(end[:4]), int(end[4:6]), int(end[6:]))
    while s <= e:
        y, m = s.year, s.month + 2
        y, m = (y + 1, m - 12) if m > 12 else (y, m)
        w = min(date(y, m, calendar.monthrange(y, m)[1]), e)
        yield s.strftime("%Y%m%d"), w.strftime("%Y%m%d")
        s = w + timedelta(days=1)


# ── 보고서명 ─────────────────────────────────────────────────────────────────
_PREFIX = re.compile(r"^((?:\[[^\]]*\]\s*)*)")
_AUDIT = re.compile(r"^감사보고서\s*제출\s*(\(.*\))?$")
REV_KIND = {"기재정정": "content", "첨부정정": "attach", "첨부추가": "add"}


def clean_nm(nm: str) -> str:
    return " ".join((nm or "").split())


def parse_report_nm(nm: str) -> dict | None:
    """'감사보고서제출' 공시면 {rev_kind, subject, name_note}, 아니면 None.

    접두어([기재정정] 등)를 뗀 이름이 '감사보고서제출' 이고 뒤에는 괄호 설명만 올 수 있다.
    '기타경영사항(자율공시) (감사보고서 제출 지연)' · '…제출기한연장…' 같은 것은 이름이 이렇게 시작하지 않아 빠진다.
    """
    c = clean_nm(nm)
    m = _PREFIX.match(c)
    tags = [t.strip() for t in re.findall(r"\[([^\]]*)\]", m.group(1))]
    rest = c[m.end():].strip()
    a = _AUDIT.match(rest)
    if not a:
        return None
    rev = "original"
    for t in tags:
        if t in REV_KIND:
            rev = REV_KIND[t]
            break
    else:
        if tags:
            rev = "other"
    g = a.group(1) or ""
    note = re.sub(r"\)\s*\(", " / ", g)[1:-1].strip() or None if g else None   # '(가) (나)' → '가 / 나'
    subject = "subsidiary" if "자회사" in g else "self"
    return {"rev_kind": rev, "subject": subject, "name_note": note}


# ── DART 화면 해석 ───────────────────────────────────────────────────────────
def main_url(rcp_no: str, dcm_no: str | None = None) -> str:
    return f"{DART_WEB}/dsaf001/main.do?rcpNo={rcp_no}" + (f"&dcmNo={dcm_no}" if dcm_no else "")


def viewer_url(rcp: str, dcm: str, ele: str = "0", off: str = "0", length: str = "0", dtd: str = "HTML") -> str:
    return (f"{DART_WEB}/report/viewer.do?rcpNo={rcp}&dcmNo={dcm}&eleId={ele}"
            f"&offset={off}&length={length}&dtd={dtd}")


def select_options(html: str, sel_id: str) -> list[tuple[str, str]]:
    """<select id=sel_id> 의 (value, 제목). 'null' 옵션은 뺀다. (kospi-charter select_options 와 같은 규칙)"""
    from bs4 import BeautifulSoup

    sel = BeautifulSoup(html, features="lxml").find(id=sel_id)
    if not sel:
        return []
    out = []
    for opt in sel.find_all("option"):
        v = opt.get("value", "null")
        if v == "null":
            continue
        out.append((v, " ".join(opt.get_text(" ").replace("\xa0", " ").split())))
    return out


_ATT_TITLE = re.compile(r"^(\d{4})\.(\d{2})\.(\d{2})\s+((?:\[[^\]]*\]\s*)*)(.*)$")


def family_from_html(html: str) -> list[dict]:
    return [{"rcpNo": v.replace("rcpNo=", "")[-14:], "title": t} for v, t in select_options(html, "family")]


def att_from_html(html: str) -> list[dict]:
    """OpenDartReader attach_docs() 와 같은 목록 + 제목 해석 (kospi-charter parse_att_title 과 같은 규칙)."""
    rows = []
    for i, (v, title) in enumerate(select_options(html, "att")):
        q = dict(p.split("=", 1) for p in v.replace("&amp;", "&").split("&") if "=" in p)
        m = _ATT_TITLE.match(title)
        date_, tags, name = (f"{m[1]}{m[2]}{m[3]}", m[4].replace(" ", ""), m[5].strip()) if m else ("", "", title)
        rows.append({"title": title, "date": date_, "tags": tags, "name": name, "order": i,
                     "rcpNo": q.get("rcpNo"), "dcmNo": q.get("dcmNo"),
                     "url": main_url(q.get("rcpNo", ""), q.get("dcmNo"))})
    return rows


_Q = r"\s*['\"]([^'\"]*)['\"]\s*"
_VIEWDOC = re.compile(r"viewDoc\(" + ",".join([_Q] * 6))
_NODE = re.compile(
    r"node[12]\['text'\]\s*=\s*\"(.*?)\";\s*"
    r"node[12]\['id'\]\s*=\s*\"(\d+)\";\s*"
    r"node[12]\['rcpNo'\]\s*=\s*\"(\d+)\";\s*"
    r"node[12]\['dcmNo'\]\s*=\s*\"(\d+)\";\s*"
    r"node[12]\['eleId'\]\s*=\s*\"(\d+)\";\s*"
    r"node[12]\['offset'\]\s*=\s*\"(\d+)\";\s*"
    r"node[12]\['length'\]\s*=\s*\"(\d+)\";\s*"
    r"node[12]\['dtd'\]\s*=\s*\"(.*?)\";", re.S)


def first_viewdoc(html: str) -> dict | None:
    """화면이 처음 띄우는 viewDoc("rcpNo","dcmNo",eleId,offset,length,dtd). 숫자가 들어간 첫 호출."""
    for m in _VIEWDOC.finditer(html):
        if m[1].isdigit() and m[2].isdigit():
            return {"rcpNo": m[1], "dcmNo": m[2], "eleId": m[3] or "0", "offset": m[4] or "0",
                    "length": m[5] or "0", "dtd": m[6] or "HTML"}
    return None


def doc_nodes(html: str) -> list[dict]:
    """OpenDartReader sub_docs() 와 같은 규칙 (kospi-charter R5-3): 목차 노드 → 없으면 첫 viewDoc.
    노드가 겹치면(상위 절이 하위 절을 포함) 바깥 노드만 남긴다."""
    nodes = [{"title": " ".join(m[0].split()), "rcpNo": m[2], "dcmNo": m[3], "eleId": m[4],
              "offset": m[5], "length": m[6], "dtd": m[7]} for m in _NODE.findall(html)]
    if not nodes:
        v = first_viewdoc(html)
        nodes = [dict(v, title="")] if v else []
    nodes.sort(key=lambda n: (int(n["offset"]), -int(n["length"])))
    top, end = [], -1
    for n in nodes:
        if int(n["offset"]) >= end or int(n["length"]) == 0:
            top.append(n)
            end = int(n["offset"]) + int(n["length"])
    for n in top:
        n["url"] = viewer_url(n["rcpNo"], n["dcmNo"], n["eleId"], n["offset"], n["length"], n["dtd"])
    return top


def fetch_doc(http: Http, page_html: str) -> tuple[list[str], str]:
    """화면 HTML 의 노드마다 viewer.do 를 받아 (주소들, 이어 붙인 HTML)."""
    nodes = doc_nodes(page_html)
    urls, parts = [], []
    for k, n in enumerate(nodes, 1):
        h = http.get(n["url"]).text
        urls.append(n["url"])
        parts.append(h if len(nodes) == 1 else f"<!-- node {k}: {n['url']} -->\n{h}")
    return urls, "\n".join(parts)


def dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False)
