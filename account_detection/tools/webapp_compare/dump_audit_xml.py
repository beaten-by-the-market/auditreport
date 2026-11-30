"""MySQL 에 저장된 감사보고서·연결감사보고서 원문 XML 을 파일로 꺼낸다 (읽기 전용).

    python dump_audit_xml.py <.env 경로> <출력 폴더>

- 원천: dart_periodic.pr_filing_xml  (body_gz = UTF-8 XML 을 gzip 한 것). 사업보고서 첨부만,
  같은 회사·결산기·종류(별도/연결)는 가장 최근 접수 하나(정정 최종본)만 꺼낸다.
  파일명 끝 _00760 = 감사보고서(별도), _00761 = 연결감사보고서. ACODE 와 같다.
- 출력: {접수번호}_sep.xml / {접수번호}_con.xml
- .env 에 MYSQL_HOST / MYSQL_PORT / MYSQL_USER / MYSQL_PASSWORD 가 있어야 한다. 접속은 READ ONLY 세션.
- 꺼낸 뒤 prep_fs_xml.py → compare_xml_batch.py 순서로 쓴다.
"""
import gzip, sys
from pathlib import Path

import pymysql


def read_env(path: str) -> dict:
    env = {}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            env[k.strip()] = v.strip().strip('"\'')
    return env


def main(env_path: str, out_dir: str) -> None:
    e = read_env(env_path)
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    conn = pymysql.connect(host=e.get('MYSQL_HOST', 'localhost'), port=int(e.get('MYSQL_PORT', '3306') or 3306),
                           user=e['MYSQL_USER'], password=e['MYSQL_PASSWORD'], charset='utf8mb4', read_timeout=600)
    try:
        with conn.cursor() as cur:
            cur.execute('SET SESSION TRANSACTION READ ONLY')
            # 사업보고서만, 같은 (회사, 결산기) 는 원문이 있는 가장 최근 접수(=최종본) 하나만
            cur.execute("""SELECT x.rcept_no, f.corp_code, f.period_end, x.file_name
                           FROM dart_periodic.pr_filing_xml x JOIN dart_periodic.pr_filing f USING (rcept_no)
                           WHERE f.doc_class='annual' AND x.file_name REGEXP '_0076[01][.]xml$'""")
            latest = {}
            for rcept, corp, pe, fname in cur.fetchall():
                kind = 'con' if fname.endswith('_00761.xml') else 'sep'
                k = (corp, pe, kind)
                if k not in latest or rcept > latest[k][0]:
                    latest[k] = (rcept, fname)
            n = 0
            for rcept, fname in sorted(latest.values()):
                cur.execute('SELECT body_gz FROM dart_periodic.pr_filing_xml WHERE rcept_no=%s AND file_name=%s', (rcept, fname))
                kind = 'con' if fname.endswith('_00761.xml') else 'sep'
                (out / f'{rcept}_{kind}.xml').write_bytes(gzip.decompress(cur.fetchone()[0]))
                n += 1
    finally:
        conn.close()
    print(f'{n}건 저장 → {out}')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
