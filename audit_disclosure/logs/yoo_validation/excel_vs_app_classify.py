"""excel_vs_app.py 결과(items.csv)에서 두 로직의 판정이 갈린 칸을 원인별로 나눈다.

    python -X utf8 excel_vs_app_classify.py <출력 폴더>     예) out/excel-vs-app

- 판정: 엑셀 = 원 단위 또는 천원 단위 일치면 '통과', 아니면(불일치·값 없음) '경고'.
        웹앱 = ok 면 '통과', bad 면 '불일치', warn 이면 '확인 필요'.
- 당기(T)로 원인을 정한다. 두 로직이 같은 줄·같은 열을 찾았는지는 당기에서 깨끗하게 드러난다.
  전기(T-1)는 웹앱이 작년 공시·작년 감사보고서와도 대조하므로(엑셀은 이번 보고서의 전기 열만 본다),
  같은 계정의 당기에 원인이 있으면 그 원인을 물려받고, 없으면 '직전 연도 대조 방식 차이'(P*)로 둔다.
- 결과: classified.csv (판정이 갈린 칸과 둘 다 경고한 칸, 원인 포함), classes.json (원인별 건수·공시 수)
- 원인 코드
  X* 엑셀만 틀림 (웹앱 통과·엑셀 경고)      W* 웹앱만 틀림 (엑셀 통과·웹앱 불일치)
  S* 웹앱만 공시 오류를 잡음                C* 웹앱이 사람 확인을 요청(엑셀 통과)
  P* 직전 연도(T-1) 대조 방식 차이           B* 둘 다 경고
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

LABEL = {
    'X1': '값이 없는 제목 줄을 집어 0으로 읽음',
    'X2': '다른 계정 줄을 집음(주당이익·계속영업이익·하위 매출 등)',
    'X3': '자본금 자리에 납입자본·자본금과 적립금 합계를 씀',
    'X4': '지배주주 순이익을 다른 위치(포괄이익 귀속·중단영업 등)에서 읽음',
    'X5': '맞는 줄을 찾았지만 금액 열을 잘못 고름(1기 회사·소계/합계 열)',
    'X6': '계정을 찾지 못함(이름에 주석 번호, 수익·보통주 등 규칙에 없는 표기)',
    'X7': '같은 값인데 단위 판정이 없어 경고(백만원·천원 반올림)',
    'X8': '은행 손익계산서에서 순이자손익을 당기순이익으로 읽음',
    'X9': '지배주주 순이익 줄을 못 찾아 당기순이익 값이나 0을 그대로 씀',
    'W1': '머리글 기수 오기·누락으로 당기·전기 열을 바꿔 읽음',
    'W3': '"손실(이익)" 표기의 부호를 반대로 해석',
    'W4': '재작성된 전기 값을 작년 감사보고서 값으로 판정',
    'W9': '기타',
    'S1': '공시 부호 오류(손실을 양수로 적음) — 엑셀은 부호를 맞춰 숨김',
    'S2': '계속·중단영업 지배주주 몫 합산(엑셀은 계속영업 몫만)',
    'S3': '총포괄이익의 지배 몫을 지배주주 순이익으로 공시 — 엑셀은 그 줄을 읽어 통과',
    'S4': '지배 몫이 두 곳에 다르게 적힌 보고서에서 틀린 쪽을 공시 — 자본변동표로 맞는 쪽을 가림',
    'C1': '납입자본으로 대신 비교 — 주식발행초과금 포함 여부 확인 요청',
    'C2': '후보 줄이 여럿이라 확인 요청',
    'C3': '작년 공시 값과 달라 확인 요청',
    'C4': '"손실(이익)" 표기라 손익 방향 확인 요청',
    'P1': '전기 값이 재작성·반올림돼 이번 보고서와 다르지만 작년 공시·감사보고서와 같음',
    'B1': '둘 다 경고 — 같은 값을 읽음(공시 값 오류 추정)',
    'B2': '둘 다 경고 — 서로 다른 값을 읽음',
}
GROUP = {'X': '엑셀만 틀림', 'W': '웹앱만 틀림', 'S': '웹앱만 공시 오류를 잡음', 'C': '웹앱이 확인 요청',
         'P': '직전 연도 대조 방식 차이', 'B': '둘 다 경고'}
FACT = {'원': 1, '천원': 1000, '백만원': 1000000}


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def same(a, b, tol=1.5):
    return a is not None and b is not None and abs(abs(a) - abs(b)) < tol


def compact(s):
    return re.sub(r'\s', '', s or '')


def in_row(value, row):
    if value is None or not row:
        return False
    cells = [c.strip().strip('()').replace(',', '') for c in row.split('|')]
    return any(c.lstrip('-').isdigit() and abs(abs(float(c)) - abs(value)) < 1.5 for c in cells)


def excel_cause(r, xv, av):
    acc, lab, xlab = r['account'], r['app_label'] or '', r['xl_label'] or ''
    if same(xv, av):
        return 'X7'
    if r['xl_via']:
        return 'X9'
    if xv is None:
        return 'X6'
    if re.search('순이자손익', xlab):
        return 'X8'
    if not re.search(r'\d', r['xl_row'] or ''):
        return 'X1'
    if acc == '자본금' and re.search('납입|적립금|자본금과', xlab):
        return 'X3'
    if in_row(av, r['xl_row']):
        return 'X5'
    if acc == '지배기업 소유주지분 순이익':
        return 'X4'
    return 'X2'


def app_cause(r, xv, av, other):
    acc, lab, xlab = r['account'], r['app_label'] or '', r['xl_label'] or ''
    if same(av, other) and not same(av, xv):
        return 'W1'
    d = num(r['draft'])
    if same(xv, av) and d and (av or 0) * d < 0:
        return 'W3' if re.search(r'손실\s*\(\s*이익\s*\)', lab) else 'S1'
    if acc == '지배기업 소유주지분 순이익' and '합산' in lab:
        return 'S2'
    if acc == '지배기업 소유주지분 순이익' and '자본변동표 당기순이익 줄의 지배 소계와 같은 귀속 구간' in (r.get('app_reason') or ''):
        return 'S4'
    if acc == '지배기업 소유주지분 순이익' and re.search('당기순', lab) and '지배' in xlab:
        # 당기: 지배 줄이 총포괄이익 귀속에만 있고 비지배가 0 → 당기순이익이 맞다(원문 확인: 라닉스·지엘팜텍·한국유니온제약·삼익제약)
        return 'S3' if r['period'] == 'T' else None
    return None


def classify(r, t_cause):
    """t_cause: 같은 공시·범위·계정의 당기 원인(전기 분류에 씀)."""
    xs = 'pass' if r['xl_verdict'].startswith('일치') else 'warn'
    a = r['app_status']
    if r['xl_verdict'] == '문서없음' or a not in ('ok', 'bad', 'warn') or (xs == 'pass' and a == 'ok'):
        return None
    xv, av, other = num(r['xl_value']), num(r['app_value']), num(r['xl_other'])
    t = r['period'] == 'T'
    if xs == 'warn' and a == 'ok':
        if t:
            return excel_cause(r, xv, av)
        return t_cause if t_cause and t_cause[0] == 'X' else 'P1'
    if a == 'bad' and xs == 'pass':
        if not t and t_cause and t_cause[0] in 'WS':
            return t_cause
        c = app_cause(r, xv, av, other)
        if c:
            return c
        return 'W4' if not t else 'W9'
    if a == 'warn' and xs == 'pass':
        return {'substitute_mismatch': 'C1', 'history_conflict': 'C3', 'sign_convention': 'C4'}.get(r['app_category'], 'C2')
    if xv is None or av is None:
        return 'B2'
    scaled = xv * float(r['xl_factor'] or 1), av * FACT.get(r['app_unit'], 1)
    return 'B1' if same(xv, av) or same(*scaled, 1500) else 'B2'


def main():
    out = Path(sys.argv[1])
    rows = [r for r in csv.DictReader((out / 'items.csv').open(encoding='utf-8-sig')) if r['xl_verdict'] != '문서없음']
    t_cause = {}
    for r in rows:
        if r['period'] == 'T':
            c = classify(r, None)
            r['class'] = c
            t_cause[(r['id'], r['scope'], r['account'])] = c
    for r in rows:
        if r['period'] == 'T-1':
            r['class'] = classify(r, t_cause.get((r['id'], r['scope'], r['account'])))
    picked = [r for r in rows if r.get('class')]
    for r in picked:
        r['class_label'] = LABEL[r['class']]
        r['group'] = GROUP[r['class'][0]]
    with (out / 'classified.csv').open('w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=list(picked[0]))
        w.writeheader()
        w.writerows(picked)

    def agg(items):
        return {'T': sum(1 for r in items if r['period'] == 'T'), 'T-1': sum(1 for r in items if r['period'] == 'T-1'),
                'filings': len({r['id'] for r in items}), 'companies': len({r['corp'] if 'corp' in r else r['name'] for r in items})}
    def summarize(rows_m, picked_m):
        by_class, by_group = defaultdict(list), defaultdict(list)
        for r in picked_m:
            by_class[r['class']].append(r)
            by_group[r['class'][0]].append(r)
        return {
            'compared': {**agg(rows_m), 'accounts': sorted({r['account'] for r in rows_m}),
                         'years': sorted({r['year'] for r in rows_m})},
            'agree_pass': agg([r for r in rows_m if r['xl_verdict'].startswith('일치') and r['app_status'] == 'ok']),
            'groups': {k: {'label': GROUP[k], **agg(v)} for k, v in sorted(by_group.items())},
            'classes': {k: {'label': LABEL[k], **agg(v)} for k, v in sorted(by_class.items())},
            'by_account': {g: dict(Counter(r['account'] for r in v if r['period'] == 'T')) for g, v in sorted(by_group.items())},
            'by_year': {g: dict(sorted(Counter(r['year'] for r in v).items())) for g, v in sorted(by_group.items())},
        }
    # 전체와 시장별(코스닥 K·유가 Y)
    result = summarize(rows, picked)
    result['markets'] = {m: summarize([r for r in rows if r.get('market', 'K') == m], [r for r in picked if r.get('market', 'K') == m])
                         for m in ('K', 'Y')}
    (out / 'classes.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    for k, v in result['groups'].items():
        print(f"{k} {v['label']:<16} 당기 {v['T']:>5} 전기 {v['T-1']:>5} 공시 {v['filings']:>5} 회사 {v['companies']:>4}")
    print()
    for k, v in result['classes'].items():
        print(f"{k} 당기 {v['T']:>5} 전기 {v['T-1']:>5} 공시 {v['filings']:>5} 회사 {v['companies']:>4}  {v['label']}")
    print('\n비교', result['compared']['T'], result['compared']['T-1'], result['compared']['filings'], result['compared']['companies'])
    print('둘 다 통과', result['agree_pass'])
    for m, v in result['markets'].items():
        print(m, '비교', v['compared']['T'], '엑셀만 틀림', v['groups'].get('X', {}).get('T'), '검증 도구만 틀림', v['groups'].get('W', {}).get('T', 0),
              '공시 오류', v['groups'].get('S', {}).get('T', 0))


if __name__ == '__main__':
    main()
