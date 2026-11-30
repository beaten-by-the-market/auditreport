"""상장사(유가증권·코스닥) 사업보고서 최종본 원문 → MySQL dart_periodic

    python collect_annual_reports.py list   [--env .env] [--bgn 20251201] [--end 20261130]
    python collect_annual_reports.py fetch  [--env .env] [--bgn ...] [--end ...] [--limit N]
    python collect_annual_reports.py status [--env .env] [--bgn ...] [--end ...]

대상
- OpenDART list.json: pblntf_ty=A, pblntf_detail_ty=A001(사업보고서), corp_cls=Y·K(유가·코스닥), last_reprt_at=Y(최종본)
- 보고서명에서 [기재정정] 같은 접두어를 뗀 뒤 '사업보고서 (' 로 시작하는 것만 (제출기한연장신고서 등 제외)
- 기간: 접수일 bgn~end. 기간 검색은 3개월 이내만 되므로 나눠서 조회한다.

저장 (규약: case-projects/low-pbr/docs/02-데이터저장.md — 같은 DB 를 쓰는 다른 스크립트와 같은 형식)
- 목록  dart_periodic.pr_filing      (doc_class='annual', rev_kind, period_end, stock_code, origin='opendart')
- 원문  dart_periodic.pr_filing_xml  document.xml ZIP 의 모든 파일을 file_seq 순으로, UTF-8 로 바꿔 gzip.
        본문(절 제목이 가장 많은 파일)은 is_main=1. 첨부(감사보고서 등)는 is_main=0.
- 상태  pr_filing.xml_status = ok | missing(014, 원문 없음) | error
- 이미 받은 접수번호는 건너뛴다(재실행 안전). 수집 대상 목록은 logs/targets_{bgn}_{end}.csv 에 남긴다.

주의: OpenDART 는 IP 단위로 차단한다. 같은 PC 에서 다른 OpenDART 수집과 동시에 돌리지 않는다. 호출 간격 1초.
"""
from __future__ import annotations

import argparse, calendar, csv, gzip, io, re, sys, time, zipfile
from datetime import date, timedelta
from pathlib import Path

import pymysql
import requests

HERE = Path(__file__).resolve().parent
LOGS = HERE / 'logs'
DEFAULT_ENV = r'C:\Users\Peter\Desktop\project_holding\.env'
LIST_URL = 'https://opendart.fss.or.kr/api/list.json'
DOC_URL = 'https://opendart.fss.or.kr/api/document.xml'
UA = {'User-Agent': 'Mozilla/5.0'}
DELAY = 1.0

# ── 보고서명 분류 (low-pbr s04_dart_filings.classify 와 같은 규칙) ──
_ANNUAL = re.compile(r'^사업보고서\s*(\(|$)')
REV_KIND = {'기재정정': 'content', '첨부추가': 'attach', '첨부정정': 'attach'}
_PREFIX = re.compile(r'^(?:\[[^\]]*\])+')
_TAGS = re.compile(r'\[([^\]]*)\]')
_PERIOD = re.compile(r'\((\d{4})[.\-](\d{1,2})(?:[.\-]\d{1,2})?\)')
FORMULA_RE = re.compile(r'<FORMULA-VERSION[^>]*>([^<]+)</FORMULA-VERSION>')
TITLE_RE = re.compile(r'<TITLE[\s>]')


def classify(nm: str):
    nm = (nm or '').strip()
    is_annual = bool(_ANNUAL.search(_PREFIX.sub('', nm)))
    pe = None
    m = _PERIOD.search(nm)
    if m and 1 <= int(m[2]) <= 12:
        y, mo = int(m[1]), int(m[2]); pe = date(y, mo, calendar.monthrange(y, mo)[1])
    rev = 'original'
    pm = _PREFIX.match(nm)
    tags = _TAGS.findall(pm.group(0)) if pm else []
    for t in tags:
        if t.strip() in REV_KIND:
            rev = REV_KIND[t.strip()]; break
    else:
        if tags:
            rev = 'other'
    return is_annual, pe, rev


# ── 환경 ──
def read_env(path):
    env = {}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1); env[k.strip()] = v.strip().strip('"\'')
    return env


def connect(env):
    return pymysql.connect(host=env.get('MYSQL_HOST', 'localhost'), port=int(env.get('MYSQL_PORT', '3306') or 3306),
                           user=env['MYSQL_USER'], password=env['MYSQL_PASSWORD'], database='dart_periodic',
                           charset='utf8mb4', read_timeout=600, autocommit=False)


class Keys:
    def __init__(self, env):
        ks = [v for k, v in sorted(env.items()) if k.startswith('DART_API_KEY') and v]
        self.keys, self.i = list(dict.fromkeys(ks)), 0
        if not self.keys:
            raise SystemExit('.env 에 DART_API_KEY 가 없습니다')

    @property
    def cur(self):
        return self.keys[self.i]

    def rotate(self):
        self.i += 1
        if self.i >= len(self.keys):
            raise SystemExit('OpenDART 키 전부 한도 초과(020) — 내일 이어서 실행')


class Net:
    sess = requests.Session(); last = 0.0

    @classmethod
    def get(cls, url, **kw):
        kw.setdefault('headers', UA)
        for wait in (5, 20, 60, None):
            d = DELAY - (time.time() - cls.last)
            if d > 0:
                time.sleep(d)
            cls.last = time.time()
            try:
                r = cls.sess.get(url, **kw); r.raise_for_status(); return r
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError):
                if wait is None:
                    raise
                cls.sess.close(); cls.sess = requests.Session(); time.sleep(wait)


def windows(bgn: str, end: str):
    """3개월 이내 구간으로 나눈다 (list.json 기간 검색 제한)."""
    s = date(int(bgn[:4]), int(bgn[4:6]), int(bgn[6:])); e = date(int(end[:4]), int(end[4:6]), int(end[6:]))
    while s <= e:
        y, m = s.year, s.month + 2
        y, m = (y + 1, m - 12) if m > 12 else (y, m)
        w = min(date(y, m, calendar.monthrange(y, m)[1]), e)
        yield s.strftime('%Y%m%d'), w.strftime('%Y%m%d')
        s = w + timedelta(days=1)


# ── 1) 목록 ──
def cmd_list(args, env):
    keys = Keys(env); conn = connect(env); cur = conn.cursor()
    rows, dropped = [], []
    for b, e in windows(args.bgn, args.end):
        for cls in ('Y', 'K'):
            page = 1
            while True:
                r = Net.get(LIST_URL, params={'crtfc_key': keys.cur, 'bgn_de': b, 'end_de': e, 'pblntf_ty': 'A',
                                              'pblntf_detail_ty': 'A001', 'corp_cls': cls, 'last_reprt_at': 'Y',
                                              'page_no': page, 'page_count': 100}, timeout=30)
                jo = r.json(); st = jo.get('status')
                if st == '020':
                    keys.rotate(); continue
                if st == '013':
                    break
                if st != '000':
                    raise SystemExit(f'list.json {b}~{e} {cls} status={st} {jo.get("message")}')
                for x in jo['list']:
                    ok, pe, rev = classify(x['report_nm'])
                    (rows if ok else dropped).append({**x, '_pe': pe, '_rev': rev})
                if page >= int(jo.get('total_page', 1)):
                    break
                page += 1
            print(f'  {b}~{e} corp_cls={cls}: 누적 {len(rows)}건', flush=True)
    # 같은 접수번호가 두 구간에 걸쳐 나오는 일은 없지만 안전하게 중복 제거
    rows = list({x['rcept_no']: x for x in rows}.values())
    vals = [(x['rcept_no'], x['corp_code'], x['corp_name'], (x.get('stock_code') or '').strip() or None,
             x['report_nm'].strip(), x['rcept_dt'], x.get('flr_nm'), x.get('rm'), 'annual', x['_pe'], x['_rev'])
            for x in rows]
    cur.executemany("""INSERT INTO pr_filing (rcept_no, corp_code, corp_name, stock_code, report_nm, rcept_dt,
                         flr_nm, rm, doc_class, period_end, rev_kind) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON DUPLICATE KEY UPDATE stock_code=COALESCE(pr_filing.stock_code, VALUES(stock_code)),
                         report_nm=VALUES(report_nm), rm=VALUES(rm)""", vals)
    # 최종본 = 이번 수집 대상. 같은 (회사, 기준일) 의 다른 버전은 본문 버전 표시를 내린다(원문 미수집분만).
    for x in rows:
        cur.execute("""UPDATE pr_filing SET is_body_version = (rcept_no=%s)
                       WHERE corp_code=%s AND doc_class='annual' AND period_end=%s AND xml_status IS NULL""",
                    (x['rcept_no'], x['corp_code'], x['_pe']))
    conn.commit()
    LOGS.mkdir(exist_ok=True)
    out = LOGS / f'targets_{args.bgn}_{args.end}.csv'
    with open(out, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f); w.writerow(['rcept_no', 'corp_code', 'corp_name', 'stock_code', 'corp_cls', 'report_nm', 'rcept_dt', 'period_end', 'rev_kind'])
        for x in sorted(rows, key=lambda x: x['rcept_no']):
            w.writerow([x['rcept_no'], x['corp_code'], x['corp_name'], x.get('stock_code'), x['corp_cls'], x['report_nm'].strip(),
                        x['rcept_dt'], x['_pe'], x['_rev']])
    with open(LOGS / f'excluded_{args.bgn}_{args.end}.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f); w.writerow(['rcept_no', 'corp_name', 'corp_cls', 'report_nm', 'rcept_dt'])
        for x in dropped:
            w.writerow([x['rcept_no'], x['corp_name'], x['corp_cls'], x['report_nm'].strip(), x['rcept_dt']])
    cls_n = {c: sum(1 for x in rows if x['corp_cls'] == c) for c in ('Y', 'K')}
    rev_n = {k: sum(1 for x in rows if x['_rev'] == k) for k in ('original', 'content', 'attach', 'other')}
    print(f'사업보고서 최종본 {len(rows)}건 (유가 {cls_n["Y"]}, 코스닥 {cls_n["K"]}) · 버전 {rev_n} · 제외 {len(dropped)}건 → {out}')


def targets(args):
    p = LOGS / f'targets_{args.bgn}_{args.end}.csv'
    if not p.exists():
        raise SystemExit(f'{p} 없음 — 먼저 list 를 실행하세요')
    return [r['rcept_no'] for r in csv.DictReader(open(p, encoding='utf-8-sig'))]


# ── 2) 원문 (low-pbr s07_dart_docs.fetch_xml 과 같은 저장 형식) ──
def fetch_xml(conn, rcp: str, keys: Keys) -> str:
    cur = conn.cursor()
    cur.execute('SELECT COUNT(*) FROM pr_filing_xml WHERE rcept_no=%s', (rcp,))
    if cur.fetchone()[0]:
        cur.execute("UPDATE pr_filing SET xml_status='ok' WHERE rcept_no=%s AND xml_status IS NULL", (rcp,)); conn.commit()
        return 'skip'
    while True:
        r = Net.get(DOC_URL, params={'crtfc_key': keys.cur, 'rcept_no': rcp}, timeout=180)
        if r.content[:2] == b'PK':
            break
        st = re.search(r'<status>(\d+)</status>', r.text[:600]); st = st.group(1) if st else '?'
        if st == '020':
            keys.rotate(); continue
        status = 'missing' if st == '014' else 'error'
        cur.execute('UPDATE pr_filing SET xml_status=%s WHERE rcept_no=%s', (status, rcp)); conn.commit()
        return f'{status}({st})'
    files = []
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        for name in sorted(zf.namelist()):
            raw = zf.read(name)
            for enc in ('utf-8', 'cp949'):
                try:
                    files.append((name, raw.decode(enc), enc)); break
                except UnicodeDecodeError:
                    continue
            else:
                files.append((name, raw.decode('utf-8', errors='replace'), 'utf-8/replace'))
    prepared = []
    for seq, (name, text, enc) in enumerate(files):
        body = text.encode('utf-8'); fv = FORMULA_RE.search(text[:4000])
        prepared.append([rcp, seq, name[:300], 'xml', 0, enc, fv.group(1).strip() if fv else None,
                         len(TITLE_RE.findall(text)), len(body), gzip.compress(body, 6)])
    best = max(prepared, key=lambda p: (p[7], p[2] == f'{rcp}.xml', -p[1])); best[4] = 1
    cur.executemany('INSERT INTO pr_filing_xml (rcept_no,file_seq,file_name,source,is_main,encoding_used,'
                    'formula_version,title_cnt,raw_bytes,body_gz) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) '
                    'ON DUPLICATE KEY UPDATE body_gz=VALUES(body_gz)', [tuple(p) for p in prepared])
    cur.execute("UPDATE pr_filing SET xml_status='ok' WHERE rcept_no=%s", (rcp,))
    conn.commit()
    return f'ok({len(prepared)}파일)'


def cmd_fetch(args, env):
    keys = Keys(env); conn = connect(env)
    todo = targets(args)
    if args.limit:
        todo = todo[:args.limit]
    LOGS.mkdir(exist_ok=True)
    log = open(LOGS / f'fetch_{args.bgn}_{args.end}.log', 'a', encoding='utf-8')
    t0 = time.time(); n = len(todo)
    for i, rcp in enumerate(todo, 1):
        try:
            res = fetch_xml(conn, rcp, keys)
        except SystemExit:
            raise
        except Exception as e:  # 한 건 실패로 전체를 멈추지 않는다
            conn.rollback(); res = f'exception {type(e).__name__}: {e}'
            cur = conn.cursor(); cur.execute("UPDATE pr_filing SET xml_status='error' WHERE rcept_no=%s", (rcp,)); conn.commit()
        log.write(f'{time.strftime("%H:%M:%S")} {rcp} {res}\n'); log.flush()
        if i % 50 == 0 or i == n:
            el = time.time() - t0
            print(f'[{i}/{n}] {el/60:.1f}분 경과, 남은 예상 {el/i*(n-i)/60:.0f}분', flush=True)
    cmd_status(args, env)


def cmd_status(args, env):
    conn = connect(env); cur = conn.cursor(); todo = targets(args)
    fmt = ','.join(['%s'] * len(todo))
    cur.execute(f'SELECT COALESCE(xml_status,"미수집"), COUNT(*) FROM pr_filing WHERE rcept_no IN ({fmt}) GROUP BY 1', todo)
    st = dict(cur.fetchall())
    cur.execute(f'SELECT COUNT(DISTINCT rcept_no), COUNT(*), ROUND(SUM(LENGTH(body_gz))/1024/1024) FROM pr_filing_xml WHERE rcept_no IN ({fmt})', todo)
    nr, nf, mb = cur.fetchone()
    print(f'대상 {len(todo)}건 · 상태 {st} · 원문 {nr}건 {nf}파일 {mb}MB(gzip)')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['list', 'fetch', 'status'])
    ap.add_argument('--env', default=DEFAULT_ENV)
    ap.add_argument('--bgn', default='20251201'); ap.add_argument('--end', default='20261130')
    ap.add_argument('--limit', type=int, default=0)
    args = ap.parse_args(); env = read_env(args.env)
    {'list': cmd_list, 'fetch': cmd_fetch, 'status': cmd_status}[args.cmd](args, env)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
