"""엑셀 2026 로직 ↔ 검증 도구 개선판(26.12) 로직 맞대결: 코스닥·유가 '감사보고서 제출' 공시 전수.
(엑셀은 코스닥에서 쓰던 엑셀이며, 유가는 같은 엑셀 로직을 적용했다면 어땠을지 보는 비교다.)

    python -X utf8 excel_vs_app.py <코퍼스 폴더> <재검증 결과 폴더> <출력 폴더>
    예) python -X utf8 excel_vs_app.py out/corpus-audit out/corpus-audit/recheck-se8 out/excel-vs-app

- 검증 도구: 재검증 결과(run_batch_K_*·run_batch_Y_*.jsonl)를 그대로 읽는다(화면 함수를 jsdom 으로 실제 호출한 결과).
- 엑셀: 같은 첨부 XML 의 재무제표 섹션을 '입력시트에 붙여넣은 행'으로 펼친 뒤
  account_detection/reference 의 계정 발견(account_finder)·금액 추출(value_extractor)을 돌리고,
  `검증` 시트 판정(부호 맞추기 → 원 단위 일치 또는 천원 단위 일치)을 그대로 적용한다.
- 출력: items.csv (공시 × 범위 × 계정 × 기간 한 줄), summary.json
"""
from __future__ import annotations

import csv
import gzip
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / 'account_detection' / 'reference'))
from account_finder import load_rules, find_accounts          # noqa: E402
from value_extractor import extract_group_values, align_sign   # noqa: E402

R = load_rules()
APP2XL = {'법인세비용차감전계속사업이익': '법인세차감전계속사업이익'}
# 엑셀이 다루는 계정(유가 서식의 '비지배지분 제외 자본총계' 등은 엑셀에 없어 비교하지 않는다)
XL_ACCOUNTS = {'자산총계', '부채총계', '자본총계', '자본금', '매출액', '영업이익', '법인세비용차감전계속사업이익', '당기순이익', '지배기업 소유주지분 순이익'}
UNIT_NAME = {1: '원', 1000: '천원', 1000000: '백만원'}
SCOPE = {'con': '연결', 'sep': '개별'}
CELL_TAGS = {'TD', 'TH', 'TE', 'TU'}
BLOCKS = {'TABLE-GROUP', 'LIBRARY', 'INSERTION', 'SECTION-2', 'SECTION-3'}
UNIT_RE = re.compile(r'단위\s*[:：]?\s*(백만원|천원|원)')
FACTOR = {'원': 1, '천원': 1000, '백만원': 1000000}


# ---------- 엑셀 입력시트 재현 (재무제표 섹션을 드래그해 붙여넣은 모양) ----------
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
            cs = max(1, int(td.get('COLSPAN', '1') or 1))
            rs = max(1, int(td.get('ROWSPAN', '1') or 1))
            row[c] = cell_text(td)                      # 병합 셀: 왼쪽 위 칸에만 값
            for rr in range(r, r + rs):
                for cc in range(c, c + cs):
                    occupied.add((rr, cc))
            c += cs
        width = max(row) + 1 if row else 1
        rows.append([row.get(i) or None for i in range(width)])
    return rows


# prepare.py·prepare_section.py 가 웹앱 입력용으로 끼워 넣은 문단(재무제표 이름·단위). 원문을 엑셀에 붙여넣을 때는
# 없는 줄이고, 원문 제목 바로 옆에 같은 제목이 한 번 더 생겨 엑셀의 제목 탐색을 끊으므로 엑셀 입력에서는 뺀다.
TITLE_LINE = re.compile(r'재무상태표|손익계산서|포괄손익계산서|자본변동표|현금흐름표')
UNIT_LINE = re.compile(r'\(단위: (원|천원|백만원|외화)\)')


def pasted_rows(xml_text: str, strip_synthetic: bool = True) -> list[list]:
    root = ET.fromstring(xml_text)
    sections = root.findall('.//SECTION-1')

    def title(sec):
        t = sec.find('TITLE')
        return re.sub(r'\s+', '', cell_text(t)) if t is not None else ''
    sec = next((s for s in sections if '재무제표' in title(s) and not re.search('주석|감사보고서', title(s))),
               sections[0] if sections else None)
    out: list[list] = []

    def walk(node, top):
        for ch in node:
            if ch.tag == 'TABLE':
                inner = [t for t in ch.iter('TABLE') if t is not ch]
                if inner:                                # 바깥 표 안의 재무제표 표: 안쪽 표를 붙여넣은 모양
                    for t in inner:
                        if not any(u is not t for u in t.iter('TABLE')):
                            out.extend(table_rows(t))
                else:
                    out.extend(table_rows(ch))
            elif ch.tag == 'P' or (ch.tag == 'TITLE' and not top):
                t = cell_text(ch)
                if t:
                    out.append([t])
            elif ch.tag in BLOCKS:
                walk(ch, False)
    if sec is not None:
        walk(sec, True)
    if not strip_synthetic:
        return out
    # 단위 문단은 모두 빼고, 재무제표 이름 문단은 앞뒤 3줄 안에 같은 제목(띄어쓰기 무시)이 이미 있을 때만 뺀다.
    # 원문 제목이 문단이었던 문서는 그 문단 하나가 남는다.
    def compact(row):
        return re.sub(r'\s+', '', str(row[0] or '')) if len(row) == 1 or not any(row[1:]) else None
    keep = []
    for i, row in enumerate(out):
        t = row[0] if len(row) == 1 else None
        if t and UNIT_LINE.fullmatch(t):
            continue
        if t and TITLE_LINE.fullmatch(t):
            near = [compact(r) for r in keep[-6:]] + [compact(r) for r in out[i + 1:i + 4] if not (r[0] and TITLE_LINE.fullmatch(str(r[0])))]
            if any(n and t in n for n in near):
                continue
        keep.append(row)
    return keep


def unit_factor(rows) -> int:
    for r in rows:
        for v in r:
            m = UNIT_RE.search(str(v or ''))
            if m:
                return FACTOR[m.group(1)]
    return 1


def excel_side(xml_text: str, statement: str) -> dict:
    rows = pasted_rows(xml_text)
    grid = [(r + [None] * 8)[:8] for r in rows]
    lines = [r[0] if r else None for r in grid]
    res = find_accounts(lines, R, statement)
    out = {'_rows': len(rows), '_factor': unit_factor(pasted_rows(xml_text, strip_synthetic=False))}
    for g in R['accounts'][statement]:
        names = [a['name'] for a in g['accounts']]
        lns = {n: res.accounts[n].line for n in names}
        fb = {a['name']: a['fallback_values_from'] for a in g['accounts'] if a.get('fallback_values_from')}
        gv = extract_group_values(grid, lns, names, statement, g['group'], fb)
        for n in names:
            cur, pri = gv.current.get(n), gv.prior.get(n)
            if gv.first_period:                          # 오류검증 N26/N48: 1기면 2번째 금액열을 당기로, 전기는 0
                cur, pri = pri, 0.0
            ln = lns[n]
            via = None
            if ln is None and fb.get(n) and lns.get(fb[n]) is not None:
                via = f'값대체:{fb[n]}'
            elif ln is None and gv.current.get(n) == 0:
                via = '못찾음→0'
            row = grid[ln - 1] if ln else []
            out[n] = {'line': ln, 'label': str(lines[ln - 1]) if ln else None, 'via': via,
                      'row': ' | '.join(str(c) for c in row[1:] if c not in (None, '')),
                      'T': cur, 'T-1': pri, 'n_cols': len(gv.amount_cols),
                      'line_unlimited': None}
        if any(lns[n] is None for n in names):
            res_all = find_accounts(lines, R, statement, limit_to_excel_range=False)
            for n in names:
                out[n]['line_unlimited'] = res_all.accounts[n].line
    return out


# ---------- 엑셀 `검증` 시트 판정 ----------
def num(s):
    if s is None:
        return None
    t = str(s).replace(',', '').replace(' ', '').strip()
    if t in ('', '-', '–', '—'):
        return None
    neg = t.startswith('(') and t.endswith(')')
    t = t.strip('()')
    try:
        return -float(t) if neg else float(t)
    except ValueError:
        return None


def excel_round(x: float) -> float:                     # 엑셀 ROUND: 0.5 는 0 에서 먼 쪽
    return math.copysign(math.floor(abs(x) + 0.5), x)


def excel_verdict(value, draft):
    d = num(draft)
    if d is None:
        return None
    if value is None:
        return '값없음'
    cmp = align_sign(value, d)
    if abs(cmp - d) < 0.5:
        return '일치'
    if excel_round(d / 1000) == cmp:
        return '일치(천원)'
    return '불일치'


# ---------- 공시 한 건 ----------
def load_report(dirs, key):
    for d in dirs:
        p = d / f'{key}.json.gz'
        if p.exists():
            return json.loads(gzip.decompress(p.read_bytes()))
    return None


def process(args):
    rec, dirs = args
    rows = []
    xl = {}
    for scope in ('con', 'sep'):
        key = (rec.get('docKeys') or {}).get(scope)
        if not key:
            continue
        data = load_report(dirs, key)
        if not data:
            continue
        try:
            xl[scope] = excel_side(data['xml'], SCOPE[scope])
        except Exception as e:                           # noqa: BLE001
            xl[scope] = {'_error': repr(e)[:200]}
    for it in rec['items']:
        if it['item'].startswith('unit.') or it['status'] in ('excluded',):
            continue
        scope, acc = it['item'].split('.', 1)
        if scope not in SCOPE or acc not in XL_ACCOUNTS:
            continue
        draft = it.get('draft')
        if num(draft) is None:
            continue
        side = xl.get(scope)
        x = (side or {}).get(APP2XL.get(acc, acc)) if side and '_error' not in side else None
        value = x[it['period']] if x else None
        factor = (side or {}).get('_factor') or 1
        rows.append({
            'id': rec['id'], 'corp': rec['corp'], 'name': rec['name'], 'market': rec['market'], 'year': rec['year'],
            'scope': scope, 'account': acc,
            'period': it['period'], 'draft': draft,
            'app_status': it['status'], 'app_category': it.get('category') or '', 'app_reason': (it.get('reason') or '')[:300],
            'app_value': (lambda v: None if v is None else int(v) if float(v).is_integer() else v)(num(it.get('value'))),
            'app_label': it.get('label'), 'app_unit': it.get('unit') or UNIT_NAME.get(factor, '원'), 'app_ti': it.get('ti'), 'app_ri': it.get('ri'),
            'xl_doc': 'ok' if x else ('error' if side and '_error' in side else ('none' if side is None else 'ok')),
            'xl_verdict': excel_verdict(value, draft) if side is not None else '문서없음',
            'xl_value': value, 'xl_value_won': value * factor if value is not None else None, 'xl_factor': factor,
            'xl_line': (x or {}).get('line'), 'xl_label': (x or {}).get('label'), 'xl_via': (x or {}).get('via'),
            'xl_row': (x or {}).get('row'), 'xl_other': x[{'T': 'T-1', 'T-1': 'T'}[it['period']]] if x else None,
            'xl_ncols': (x or {}).get('n_cols'), 'xl_line_unlimited': (x or {}).get('line_unlimited'),
            'xl_rows': (side or {}).get('_rows'),
        })
    return rows


def main():
    corpus, run, out = map(Path, sys.argv[1:4])
    out.mkdir(parents=True, exist_ok=True)
    filings = {f['id']: f for f in json.loads((corpus / 'filings.json').read_text(encoding='utf-8'))}
    dirs = [corpus / 'reports_section', HERE / 'reports_section', HERE / 'reports']
    jobs = []
    for fn in sorted(run.glob('run_batch_*.jsonl')):
        for line in fn.open(encoding='utf-8'):
            rec = json.loads(line)
            f = filings[rec['id']]
            rec['docKeys'] = {s: f['docs'][s]['key'] for s in ('con', 'sep')
                              if rec['docs'].get(s) == 'ok' and f['docs'].get(s, {}).get('key')}
            jobs.append((rec, dirs))
    rows = []
    with Pool() as pool:
        for i, part in enumerate(pool.imap_unordered(process, jobs, chunksize=20)):
            rows.extend(part)
            if i % 500 == 0:
                print(f'{i}/{len(jobs)}', file=sys.stderr)
    rows.sort(key=lambda r: (r['id'], r['scope'], r['account'], r['period']))
    with (out / 'items.csv').open('w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    matrix = Counter((r['xl_verdict'], r['app_status']) for r in rows)
    summary = {'filings': len(jobs), 'items': len(rows),
               'matrix': {f'{a}|{b}': n for (a, b), n in sorted(matrix.items())}}
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
