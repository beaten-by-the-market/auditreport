"""사례 목록용 메타(종목코드·회사명·결산기)와 DART 첨부 직접 링크(dcmNo)를 만든다.

    python fetch_filing_meta.py <.env 경로> <재무제표 XML 폴더> <출력 폴더> [--delay 0.7]

- 메타: dart_periodic.pr_filing (읽기 전용)  → <출력>/filing_meta.json
- 링크: DART 공개 페이지 main.do?rcpNo= 의 첨부 선택 목록에서 '감사보고서'·'연결감사보고서' 의 dcmNo
        → <출력>/dart_links.json  (이미 받은 접수번호는 건너뜀 = 캐시)
- DART 웹도 IP 단위로 차단하므로 OpenDART 수집과 동시에 돌리지 않는다.
"""
import argparse, json, re, sys, time, urllib.request
from pathlib import Path

import pymysql

sys.path.insert(0, str(Path(__file__).parent))
from dump_audit_xml import read_env  # noqa: E402

OPT = re.compile(r'<option value="rcpNo=(\d+)&amp;dcmNo=(\d+)"[^>]*>(.*?)</option>', re.S)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('env'); ap.add_argument('xml_dir'); ap.add_argument('out')
    ap.add_argument('--delay', type=float, default=0.7)
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    rcepts = sorted({p.name.split('_')[0] for p in Path(a.xml_dir).glob('*_*.xml')})
    e = read_env(a.env)
    conn = pymysql.connect(host=e.get('MYSQL_HOST', 'localhost'), port=int(e.get('MYSQL_PORT', '3306') or 3306),
                           user=e['MYSQL_USER'], password=e['MYSQL_PASSWORD'], charset='utf8mb4', database='dart_periodic')
    with conn.cursor() as cur:
        cur.execute('SET SESSION TRANSACTION READ ONLY')
        meta = {}
        for i in range(0, len(rcepts), 500):
            chunk = rcepts[i:i + 500]
            cur.execute(f"SELECT rcept_no, corp_code, corp_name, stock_code, report_nm, rcept_dt, period_end FROM pr_filing "
                        f"WHERE rcept_no IN ({','.join(['%s'] * len(chunk))})", chunk)
            for r in cur.fetchall():
                meta[r[0]] = dict(corp_code=r[1], corp_name=r[2], stock_code=r[3], report_nm=r[4], rcept_dt=r[5], period_end=str(r[6]))
    conn.close()
    (out / 'filing_meta.json').write_text(json.dumps(meta, ensure_ascii=False, indent=0), encoding='utf-8')
    print(f'메타 {len(meta)}/{len(rcepts)}건')

    lp = out / 'dart_links.json'
    links = json.loads(lp.read_text(encoding='utf-8')) if lp.exists() else {}
    todo = [r for r in rcepts if r not in links]
    print(f'링크: 캐시 {len(rcepts) - len(todo)}건, 새로 조회 {len(todo)}건', flush=True)
    for i, rc in enumerate(todo, 1):
        req = urllib.request.Request(f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rc}', headers={'User-Agent': 'Mozilla/5.0'})
        try:
            page = urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'replace')
        except Exception as ex:  # noqa: BLE001
            print('실패', rc, ex, flush=True); time.sleep(5); continue
        d = {}
        for _, dcm, name in OPT.findall(page):
            name = re.sub(r'\s+|&nbsp;|[\d.]{10}', '', name)
            if name in ('감사보고서', '연결감사보고서') and name not in d:
                d[name] = dcm
        links[rc] = d
        if i % 100 == 0:
            lp.write_text(json.dumps(links, ensure_ascii=False, indent=0), encoding='utf-8')
            print(f'  {i}/{len(todo)}', flush=True)
        time.sleep(a.delay)
    lp.write_text(json.dumps(links, ensure_ascii=False, indent=0), encoding='utf-8')
    print(f'링크 {len(links)}건 저장')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
