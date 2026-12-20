"""실제 감사보고서 XML 여러 건으로 웹앱(kosdaq.html)과 엑셀 2026 로직을 끝까지(표 읽기→계정→금액) 비교한다.

    python compare_xml_batch.py <kosdaq.html> <재무제표 XML 폴더> <jsdom 모듈 경로> [출력 CSV]

- XML 폴더: prep_fs_xml.py 로 만든 {접수번호}_{sep|con}.xml 과 _header.json(DART 요약값)
- 웹앱: app_run_xml.js 가 jsdom 위에서 kosdaq.html 의 실제 함수를 호출 (표 묶기·열 판정·단위·부호 포함)
- 엑셀: XML 표를 '입력시트에 붙여넣은 행'으로 펼친 뒤 reference/account_finder + value_extractor 실행
  (병합 셀은 왼쪽 위 칸에만 값, 문단 P 는 한 줄, 앞 325줄만 판정 = 엑셀과 같음)
- 정답: 자산총계·부채총계·매출액은 DART 요약값(TOT_ASSETS/TOT_DEBTS/TOT_SALES, 백만원)과 ±1 백만원 비교
"""
from __future__ import annotations
import csv, json, re, subprocess, sys, collections
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'reference'))
from account_finder import load_rules, find_accounts          # noqa: E402
from value_extractor import extract_group_values               # noqa: E402

R = load_rules()
APP2XL = {'법인세비용차감전계속사업이익': '법인세차감전계속사업이익'}
TRUTH = {'자산총계': 'TOT_ASSETS', '부채총계': 'TOT_DEBTS', '매출액': 'TOT_SALES'}
CELL_TAGS = {'TD', 'TH', 'TE', 'TU'}
UNIT_RE = re.compile(r'단위\s*[:：]?\s*(백만원|천원|원)')
FACTOR = {'원': 1, '천원': 1000, '백만원': 1000000}


# ---------- 엑셀 입력시트 재현 ----------
def cell_text(el) -> str:
    return ''.join(el.itertext()).replace('\r', '').replace('\n', '').strip()


def table_rows(tbl) -> list[list]:
    trs = []
    for ch in tbl:
        if ch.tag in ('THEAD', 'TBODY'):
            trs += [tr for tr in ch if tr.tag == 'TR']
        elif ch.tag == 'TR':
            trs.append(ch)
    occupied: set[tuple[int, int]] = set()
    rows = []
    for r, tr in enumerate(trs):
        row: dict[int, str] = {}
        c = 0
        for td in tr:
            if td.tag not in CELL_TAGS:
                continue
            while (r, c) in occupied:
                c += 1
            cs = max(1, int(td.get('COLSPAN', '1') or 1)); rs = max(1, int(td.get('ROWSPAN', '1') or 1))
            row[c] = cell_text(td)                      # 병합 셀: 왼쪽 위 칸에만 값
            for rr in range(r, r + rs):
                for cc in range(c, c + cs):
                    occupied.add((rr, cc))
            c += cs
        width = max(row) + 1 if row else 1
        rows.append([row.get(i) or None for i in range(width)])
    return rows


def pasted_rows(xml_path: Path) -> list[list]:
    root = ET.parse(xml_path).getroot()
    sec = root.find('BODY/SECTION-1')
    out: list[list] = []

    def walk(node):
        for ch in node:
            if ch.tag == 'TABLE':
                out.extend(table_rows(ch))
            elif ch.tag in ('P', 'TITLE'):
                out.append([cell_text(ch) or None])
            elif ch.tag in ('TABLE-GROUP', 'LIBRARY', 'INSERTION'):
                walk(ch)
    walk(sec)
    return out


def unit_factor(rows) -> int:
    for r in rows:
        for v in r:
            m = UNIT_RE.search(str(v or ''))
            if m:
                return FACTOR[m.group(1)]
    return 1


def excel_side(xml_path: Path, kind: str) -> dict:
    statement = '연결' if kind == 'con' else '개별'
    rows = pasted_rows(xml_path)
    grid = [(r + [None] * 8)[:8] for r in rows]
    lines = [r[0] if r else None for r in grid]
    res = find_accounts(lines, R, statement)
    res_all = find_accounts(lines, R, statement, limit_to_excel_range=False)
    out = {'_rows': len(rows), '_factor': unit_factor(rows)}
    for g in R['accounts'][statement]:
        names = [a['name'] for a in g['accounts']]
        lns = {n: res.accounts[n].line for n in names}
        fb = {a['name']: a['fallback_values_from'] for a in g['accounts'] if a.get('fallback_values_from')}
        gv = extract_group_values(grid, lns, names, statement, g['group'], fb)
        for n in names:
            ln = lns[n]
            out[n] = {'line': ln, 'label': (str(lines[ln - 1]) if ln else None),
                      'via': res.accounts[n].via_fallback if ln else (fb.get(n) and f'값대체:{fb[n]}'),
                      'current': gv.current.get(n), 'prior': gv.prior.get(n),
                      'n_cols': len(gv.amount_cols),
                      'line_unlimited': res_all.accounts[n].line,
                      'errors': [e for e in gv.errors if e.startswith(n) or '금액열' in e]}
    return out


# ---------- 웹앱 실행 ----------
def app_side(html: str, xml_dir: str, jsdom: str) -> dict:
    p = subprocess.run(['node', str(Path(__file__).with_name('app_run_xml.js')), html, xml_dir, jsdom],
                       capture_output=True, text=True, encoding='utf-8')
    if p.returncode:
        raise SystemExit(p.stderr)
    return {d['file']: d for d in map(json.loads, p.stdout.splitlines())}


# ---------- 판정 ----------
def same(a, b) -> bool:
    return a is not None and b is not None and abs(abs(a) - abs(b)) < 0.5


def classify_app(a: dict | None, file_err) -> str:
    if file_err:
        return '재무제표 못읽음'
    if not a or not a.get('found'):
        return '못찾음'
    if a.get('ambiguous'):
        return '확인필요(동점)'
    if a.get('current') is None:
        return '값없음'
    return '찾음'


def classify_xl(x: dict | None) -> str:
    if not x or (x['line'] is None and not x.get('via')):
        return '못찾음'
    if x['current'] is None:
        return '값오류'
    return '찾음'


def _num(x):
    s = str(x or '').strip()
    if s in ('-', '–', '—'):
        return 0.0
    from value_extractor import excel_value
    y = excel_value(x)
    return float(y) if s and isinstance(y, (int, float)) else None


def parent_identity(xml_path: Path, xf: dict | None, ni: dict | None) -> str:
    """엑셀이 고른 지배주주 줄 검산: 같은 열의 근처 '비지배' 줄 값과 더해 당기순이익이 되는가."""
    if not xf or xf.get('via'):
        return '줄없음(당기순이익 값 대체)' if xf and xf.get('via') else '엑셀 못찾음'
    if xf['line'] is None or xf['current'] is None:
        return '엑셀 값오류'
    if not ni or ni.get('current') is None:
        return '검산불가(당기순이익 없음)'
    grid = [(r + [None] * 8)[:8] for r in pasted_rows(xml_path)]
    ln, a, t = xf['line'], float(xf['current']), float(ni['current'])
    col = next((c for c in range(1, 8) if _num(grid[ln - 1][c]) is not None and abs(_num(grid[ln - 1][c]) - a) < 1), None)
    nci = None
    if col is not None:
        for k in list(range(ln, min(ln + 4, len(grid)))) + list(range(max(0, ln - 4), ln - 1)):
            if grid[k][0] and '비지배' in str(grid[k][0]) and _num(grid[k][col]) is not None:
                nci = _num(grid[k][col]); break
    if nci is None:
        return '일치(비지배 줄 없음, 지배=순이익)' if abs(abs(a) - abs(t)) < 2 else '검산불가(비지배 줄 없음)'
    return '일치' if any(abs(abs(a + s * nci) - abs(t)) < 2 for s in (1, -1)) else '불일치'


def truth_ok(value, factor, summ) -> bool | None:
    if value is None or summ in (None, ''):
        return None
    try:
        s = float(summ)
    except ValueError:
        return None
    return abs(abs(value) * factor / 1e6 - s) <= 1.0


def main():
    html, xml_dir, jsdom = sys.argv[1:4]
    out_csv = sys.argv[4] if len(sys.argv) > 4 else None
    hdr = json.loads((Path(xml_dir) / '_header.json').read_text(encoding='utf-8'))
    app = app_side(html, xml_dir, jsdom)
    recs = []
    for fn, a in sorted(app.items()):
        kind = a['kind']
        xl = excel_side(Path(xml_dir) / fn, kind)
        summ = hdr.get(fn, {}).get('summary', {})
        company = hdr.get(fn, {}).get('company', '')
        accs = list(a['fields'].keys()) if a['fields'] else \
            [f for f in ['자산총계', '부채총계', '자본총계', '자본금', '매출액', '영업이익', '법인세비용차감전계속사업이익', '당기순이익']
             + (['지배기업 소유주지분 순이익'] if kind == 'con' else [])]
        for acc in accs:
            af = (a['fields'] or {}).get(acc)
            xf = xl.get(APP2XL.get(acc, acc))
            factor = (af or {}).get('factor') or xl['_factor']
            ast, xst = classify_app(af, a['error']), classify_xl(xf)
            rec = {'file': fn, 'company': company, 'kind': kind, 'account': acc,
                   'app': ast, 'xl': xst,
                   'app_label': (af or {}).get('label'), 'xl_label': (xf or {}).get('label'),
                   'xl_via': (xf or {}).get('via'),
                   'app_cur': (af or {}).get('current'), 'xl_cur': (xf or {}).get('current'),
                   'app_prev': (af or {}).get('previous'), 'xl_prev': (xf or {}).get('prior'),
                   'app_count': (af or {}).get('count'),
                   'diag_label': ((af or {}).get('diag') or {}).get('label'),
                   'diag_count': ((af or {}).get('diag') or {}).get('count'),
                   'xl_ncols': (xf or {}).get('n_cols'), 'xl_line': (xf or {}).get('line'),
                   'xl_line_unlimited': (xf or {}).get('line_unlimited'),
                   'factor': factor, 'file_error': a['error']}
            rec['agree_cur'] = same(rec['app_cur'], rec['xl_cur']) if ast == '찾음' and xst == '찾음' else None
            rec['agree_prev'] = same(rec['app_prev'], rec['xl_prev']) if ast == '찾음' and xst == '찾음' else None
            pf = (a.get('patched') or {}).get('fields', {}).get(acc)
            pst = classify_app(pf, (a.get('patched') or {}).get('error'))
            rec.update({'pat': pst, 'pat_label': (pf or {}).get('label'), 'pat_cur': (pf or {}).get('current'),
                        'pat_prev': (pf or {}).get('previous'), 'pat_via': (pf or {}).get('via')})
            rec['pat_agree_cur'] = same(rec['pat_cur'], rec['xl_cur']) if pst == '찾음' and xst == '찾음' else None
            if acc in TRUTH:
                rec['truth'] = summ.get(TRUTH[acc])
                rec['app_truth'] = truth_ok(rec['app_cur'], factor, rec['truth']) if ast == '찾음' else None
                rec['pat_truth'] = truth_ok(rec['pat_cur'], factor, rec['truth']) if pst == '찾음' else None
                rec['xl_truth'] = truth_ok(rec['xl_cur'], factor, rec['truth']) if xst == '찾음' else None
            if acc == '지배기업 소유주지분 순이익':
                rec['parent_check'] = parent_identity(Path(xml_dir) / fn, xf, xl.get('당기순이익'))
            recs.append(rec)
        # 엑셀에만 있는 계정(비지배지분·기타영업외비용)
        for extra in (['비지배지분'] if kind == 'con' else ['기타영업외비용']):
            xf = xl.get(extra)
            recs.append({'file': fn, 'company': company, 'kind': kind, 'account': extra, 'app': '(웹앱 항목 없음)',
                         'xl': classify_xl(xf), 'xl_label': (xf or {}).get('label'), 'xl_cur': (xf or {}).get('current'),
                         'xl_prev': (xf or {}).get('prior'), 'xl_line': (xf or {}).get('line')})

    if out_csv:
        keys = sorted({k for r in recs for k in r})
        with open(out_csv, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(recs)
    engines = {a.get('engine', 'original') for a in app.values()}
    report(recs, len(app), 'improved-26.12' in engines)


def report(recs, nfiles, improved=False):
    if improved:
        print("> 웹앱 = 개선판(26.12, yoo_html/2026-12-matching). 제안이 이미 반영된 버전이라 '현재'와 '제안' 열이 같습니다.\n")
    else:
        print("> 웹앱 = 26.11 베타 원본. '제안' 열은 app_run_xml.js 의 참고 구현(R1~R7·R15~R27)을 덧씌운 결과입니다.\n")
    print(f'# 실제 감사보고서 {nfiles}건 (별도 {sum(1 for r in recs if r["kind"]=="sep" and r["account"]=="자산총계")}, '
          f'연결 {sum(1 for r in recs if r["kind"]=="con" and r["account"]=="자산총계")})\n')
    order = ['자산총계', '부채총계', '자본총계', '자본금', '매출액', '영업이익', '법인세비용차감전계속사업이익',
             '당기순이익', '지배기업 소유주지분 순이익']
    print('## 1) 계정별 결과  [현재 웹앱] / [제안 반영 웹앱] / [엑셀2026],  금액일치 = 엑셀과 당기 금액이 같은 건수')
    print(f"{'계정':<16}{'대상':>4} | {'현재: 확정':>9}{'동점':>5}{'못찾음':>6}{'못읽음':>6}{'일치':>5} | "
          f"{'제안: 확정':>9}{'동점':>5}{'못찾음':>6}{'못읽음':>6}{'일치':>5} | {'엑셀: 찾음':>9}{'못찾음':>6}{'값오류':>6}")
    for acc in order:
        rs = [r for r in recs if r['account'] == acc]
        c = collections.Counter(r['app'] for r in rs); p = collections.Counter(r['pat'] for r in rs)
        x = collections.Counter(r['xl'] for r in rs)
        ag = sum(1 for r in rs if r.get('agree_cur') is True); pg = sum(1 for r in rs if r.get('pat_agree_cur') is True)
        print(f"{acc[:14]:<16}{len(rs):>4} | {c['찾음']:>9}{c['확인필요(동점)']:>5}{c['못찾음']+c['값없음']:>6}{c['재무제표 못읽음']:>6}{ag:>5} | "
              f"{p['찾음']:>9}{p['확인필요(동점)']:>5}{p['못찾음']+p['값없음']:>6}{p['재무제표 못읽음']:>6}{pg:>5} | "
              f"{x['찾음']:>9}{x['못찾음']:>6}{x['값오류']:>6}")
    print('\n## 2) DART 요약값(백만원) 대비 정답 수 (정답/오답/판정불가)')
    for acc in TRUTH:
        rs = [r for r in recs if r['account'] == acc and r.get('truth')]
        f = lambda k: (lambda c: f"{c[True]}/{c[False]}/{c[None]}")(collections.Counter(r.get(k) for r in rs))
        print(f"{acc:<8} 대상 {len(rs)}건 | 현재 웹앱 {f('app_truth')} | 제안 반영 {f('pat_truth')} | 엑셀 {f('xl_truth')}")
    rs = [r for r in recs if r['account'] == '지배기업 소유주지분 순이익']
    print('\n## 3) 지배주주 순이익: 엑셀 줄 검산(지배+비지배=당기순이익)과 웹앱 상태')
    for (chk, app, pat), n in sorted(collections.Counter((r['parent_check'], r['app'], r['pat']) for r in rs).items(), key=lambda z: -z[1]):
        print(f"  {n:>3}건  검산={chk:<24} 현재 웹앱={app:<10} 제안 반영={pat}")
    ok = [r for r in rs if r['parent_check'] == '일치' or r['parent_check'].startswith('일치(')]
    print(f"  검산 통과 {len(ok)}건 중  현재 웹앱 확정·같은 값 {sum(1 for r in ok if r.get('agree_cur'))}건,"
          f"  제안 반영 확정·같은 값 {sum(1 for r in ok if r.get('pat_agree_cur'))}건")


if __name__ == '__main__':
    main()
