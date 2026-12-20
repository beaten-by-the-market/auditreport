"""안내서 '엑셀 로직 보완 사항' 페이지(guide/excel.html)를 만든다.

    python -X utf8 guide_excel.py [결과 폴더]      기본: out/excel-vs-app

입력: excel_vs_app.py → items.csv, excel_vs_app_classify.py → classified.csv·classes.json.
원문 재무제표는 로컬 MySQL(읽기)의 보관 첨부에서 그리고(guide_render.Sources), 엑셀이 읽은 줄과 검증 도구가 읽은 줄을 칠한다.
페이지는 같은 첨부 감사보고서에서 엑셀 로직이 못 하던 것을 검증 도구가 어떻게 개선했는지만 보여 준다.
"""
from __future__ import annotations

import csv
import html as h
import json
import re
import sys
from pathlib import Path

from lxml import html

from guide_pages import shell
from guide_render import BORDER, PALETTE, ROWS, Sources, digits, excerpt, mark, norm_label, srcdoc, statement_kinds

WORK = Path(__file__).resolve().parent
REPO = WORK.parents[2]
GUIDE = REPO / 'yoo_html' / '2026-12-matching' / 'guide'
CORPUS = WORK / 'out' / 'corpus-audit'

ACCOUNT = {'법인세비용차감전계속사업이익': '법인세차감전 계속사업이익', '지배기업 소유주지분 순이익': '지배주주 순이익'}
SCOPE = {'con': '연결', 'sep': '별도'}
KINDS = {'자산총계': ('BS',), '부채총계': ('BS',), '자본총계': ('BS',), '자본금': ('BS',)}
XL, APP, MISS = 6, 3, 4          # 하이라이트 번호: 엑셀이 읽은 줄(주황) · 검증 도구가 읽은 줄(초록) · 엑셀이 못 알아본 줄(분홍)

# 개선 유형: (코드, 제목, 엑셀은 왜 틀렸나, 검증 도구는 무엇을 바꿨나)
TOPICS = [
    ('find', '계정 줄을 정확히 찾기', [
        ('X6', '계정명 표기가 조금만 달라도 못 찾던 경우',
         '엑셀은 계정마다 "꼭 들어갈 글자"와 "들어가면 안 되는 글자"로 줄을 찾습니다. "주당순이익"을 피하려고 "주"를 금지 글자로 두었기 때문에 '
         '"당기순이익(주석4)"처럼 주석 번호가 붙은 줄을 못 찾았고, "수익"·"보통주"처럼 규칙에 없는 표기도 못 찾았습니다.',
         '검증 도구는 계정명에서 번호·괄호·주석 번호·띄어쓰기를 먼저 지운 뒤, 인정하는 표기 목록과 통째로 비교합니다. 그래서 주석 번호가 붙어도 같은 계정으로 읽습니다.'),
        ('X1', '금액이 빈 제목 줄을 읽어 0이 되던 경우',
         '엑셀은 조건에 맞는 첫 줄을 씁니다. 포괄손익계산서 맨 위의 "Ⅰ. 당기순이익"이나 "지배기업의 소유주" 같은 소제목 줄을 먼저 만나면, 금액이 비어 있어 0으로 읽었습니다.',
         '검증 도구는 금액이 적힌 계정 줄만 후보로 보고, 같은 이름이 여러 번 나오면 표 안의 위치(구간·순서)로 하나를 고릅니다.'),
        ('X2', '이름이 비슷한 다른 계정 줄을 읽던 경우',
         '엑셀은 필요한 글자가 모두 들어 있으면 다른 계정 줄도 잡았습니다. 예를 들어 "계속영업주당이익"에는 "영업이익" 글자가 모두 들어 있어 영업이익으로 읽혔습니다.',
         '검증 도구는 글자가 들어 있는지가 아니라 계정명 전체가 인정 표기와 같은지로 판정합니다. "계속영업주당이익"은 영업이익 후보가 되지 않습니다.'),
        ('X8', '은행 손익계산서의 순이자손익을 당기순이익으로 읽던 경우',
         '은행·저축은행 손익계산서는 맨 위가 "순이자손익"입니다. 엑셀은 이 줄을 당기순이익으로 읽었습니다.',
         '검증 도구는 당기순이익 표기와 같은 줄만 당기순이익으로 봅니다.'),
    ]),
    ('place', '맞는 구간에서 찾기', [
        ('X4', '지배주주 순이익을 다른 구간에서 읽던 경우',
         '엑셀은 "당기순이익 줄 다음 ~ 포괄이익 귀속 줄 앞"에서 첫 "지배" 줄을 씁니다. 계속·중단영업으로 나뉜 표나 비슷한 이름의 줄이 앞에 있으면 '
         '다른 구간의 줄(중단영업 몫, 총포괄이익 몫 등)을 읽었습니다.',
         '검증 도구는 "당기순이익의 귀속" 구간을 찾아 그 안의 지배 줄을 쓰고, 계속·중단영업으로 나뉘면 두 몫을 더합니다. 그리고 지배 + 비지배 = 당기순이익인지 검산합니다.'),
        ('X9', '지배주주 순이익을 못 찾으면 당기순이익 값을 쓰던 경우',
         '엑셀은 지배주주 순이익 줄을 못 찾으면 따로 표시 없이 당기순이익 값을 썼습니다(값이 비면 0).',
         '검증 도구는 계속·중단영업 몫을 더하거나 자본변동표의 당기순이익 줄에서 지배 몫을 찾습니다. 근거가 없으면 확인 필요로 둡니다.'),
        ('X3', '자본금 자리에 납입자본 합계를 쓰던 경우',
         '재무상태표에 "자본금" 줄이 없으면 엑셀은 "납입자본" 줄을 그대로 썼습니다. 납입자본에는 주식발행초과금이 들어 있는 경우가 많아 자본금보다 훨씬 큽니다.',
         '검증 도구는 자본변동표의 "자본금" 열 기말 값을 찾아 자본금으로 씁니다(같은 줄의 합계가 자본총계와 맞는지 검산). 그 열도 없어 납입자본으로 비교할 수밖에 없으면, 금액이 같아도 일치로 확정하지 않고 "확인 필요"로 표시해 담당자가 주석의 자본금(발행주식수 × 액면가)을 확인하게 합니다.'),
    ]),
    ('column', '금액 열과 단위', [
        ('X5', '당기 금액 열을 잘못 고르던 경우',
         '엑셀은 숫자가 큰 열의 개수를 세어 "첫 번째 금액 열 = 당기"로 정합니다. 소계·합계 열이 나뉘어 열이 3개로 세어지거나 1기 회사처럼 기간이 하나뿐이면, '
         '빈 열이나 다른 열을 당기로 읽었습니다.',
         '검증 도구는 머리글(당기·전기·기수·날짜)을 읽어 당기 열을 정합니다. 머리글에 오기가 있으면 (당)·(전) 표시와 본문 금액 배치로 다시 확인합니다.'),
        ('X7', '단위가 백만원이거나 천원 반올림이 다르면 불일치가 되던 경우',
         '엑셀은 원 단위와 천원 단위 비교만 있습니다. 백만원 단위 보고서는 불일치로 나왔고, 천원 단위 보고서도 천원 미만을 버리고 적은 경우에는 엑셀이 반올림해 비교해 끝자리가 1 달라 불일치로 나왔습니다.',
         '검증 도구는 표에 적힌 단위를 읽어 원으로 바꾼 뒤 비교하고, 표시 단위의 반올림 차이는 허용합니다.'),
    ]),
    ('missed', '공시 숫자가 틀렸는데 일치로 나오던 경우', [
        ('S1', '손실을 양수로 공시해도 일치가 되던 경우',
         'DART 손익계산서는 "영업손실" 줄에 양수를 적는 일이 많아서, 엑셀은 읽은 값이 양수면 공시 값의 부호를 따라갔습니다. 그래서 손실을 양수로 잘못 공시해도 일치가 됐습니다.',
         '검증 도구는 매출총이익 − 판관비처럼 표 안의 계산으로 손익 방향을 먼저 정하고, 계산할 수 없을 때만 "영업손실"처럼 손실을 나타내는 계정명의 양수를 음수로 바꿔 비교합니다. 부호가 틀린 공시는 불일치로 나옵니다.'),
        ('S3', '총포괄이익의 지배 몫을 지배주주 순이익으로 공시해도 일치로 나오던 경우',
         '회사가 총포괄이익의 지배 몫을 지배주주 순이익 칸에 적었는데, 엑셀도 같은 줄을 읽어 일치로 판정했습니다.',
         '검증 도구는 당기순이익의 귀속 구분이 없고 비지배 몫이 0이면 당기순이익 전체를 지배주주 몫으로 봅니다. 총포괄이익 몫을 적은 공시는 불일치로 나옵니다.'),
        ('S4', '지배 몫을 두 곳에 다르게 적은 보고서에서 틀린 쪽을 공시해도 일치로 나오던 경우',
         '손익계산서에 지배 몫이 두 곳에 다른 금액으로 적혀 있었는데(한 곳은 비지배 몫이 없다고 적음), 엑셀은 첫 줄을 읽었고 공시도 그 값이라 일치로 판정했습니다.',
         "검증 도구는 같은 보고서의 자본변동표 '당기순이익' 줄에서 지배 소계를 읽어 어느 쪽이 맞는지 가립니다. 틀린 쪽을 적은 공시는 불일치로 나옵니다."),
        ('S2', '중단영업 몫이 빠진 지배주주 순이익이 일치로 나오던 경우',
         '계속·중단영업 귀속이 나뉜 표에서 엑셀은 첫 "지배" 줄(계속영업 몫)만 읽었고, 공시도 같은 값이라 일치로 판정했습니다.',
         '검증 도구는 계속·중단영업의 지배 몫을 더하고 지배 + 비지배 = 당기순이익으로 검산해, 중단영업 몫이 빠진 공시를 잡습니다.'),
    ]),
]
PREFER = {'X1': ['빅솔론'], 'X2': ['이랜텍'], 'X3': ['셀트리온제약', 'KX', '아시아경제'], 'X4': ['대원', '모두투어'],
          'X5': ['켄코아에어로스페이스', '기산텔레콤', '메디포스트'], 'X6': ['동양이엔피'], 'X7': ['하림지주'],
          'X8': ['푸른저축은행'], 'X9': ['유성티엔에스', '자연과환경', '디앤씨미디어'], 'S1': ['셀피글로벌'], 'S2': ['NH농우바이오'],
          'S3': ['삼익제약', '라닉스'], 'S4': ['퀀텀레일']}


def won(v, unit='원'):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return '—'
    return f'{x:,.0f}' + ('원' if unit in (None, '', '원') else f' {unit}')


# ---------- 원문 하이라이트 ----------
def find_row(root, tables_meta, kinds, label, value, prefer=None):
    """표 종류(kinds) 안에서 label(정규화 비교)·value(숫자)로 줄을 찾는다. label 이 없으면 값만으로 찾는다.
    prefer: 값만으로 찾을 때 우선할 줄 이름 정규식(예: 자본변동표의 '기말')."""
    kind_of = statement_kinds(root, tables_meta)
    want, num = norm_label(label or ''), digits(value)
    num = '' if not num or set(num) == {'0'} else num
    tables = [t for t in root.xpath('.//*[@data-review-table]') if not t.xpath('.//table')]
    pools = ([[t for t in tables if kind_of.get(t.get('data-review-table')) in kinds]] if kinds else []) + [tables]
    for pool in pools:
        label_hit = value_hit = loose_value = None
        for table in pool:
            for tr in table.xpath(ROWS):
                cells = [td for td in tr if isinstance(td.tag, str)]
                if not cells:
                    continue
                first = norm_label(cells[0].text_content())
                hit = [td for td in cells[1:] if num and digits(td.text_content()) == num]
                if want and first == want:
                    if hit or not num:
                        return tr, hit
                    label_hit = label_hit or (tr, [])
                if hit and not want:
                    if not prefer or re.search(prefer, first):
                        value_hit = value_hit or (tr, hit)
                    loose_value = loose_value or (tr, hit)
        if label_hit:
            return label_hit
        if value_hit or loose_value:
            return value_hit or loose_value
    return None, []


def render_case(src, case):
    doc = src.statements(filings()[case['id']]['docs'][case['scope']]['key'])
    if not doc:
        return None
    kinds = KINDS.get(case['account'], ('IS', 'CI'))

    def app_row(root):
        label = case['app_label'] or ''
        synthetic = bool(re.search(r"\(.*(열|합산|줄).*\)", label))
        if synthetic and case['account'] == '자본금':
            return find_row(root, doc['tables'], ('CE',), '', case['app_value'], '기말')
        return find_row(root, doc['tables'], kinds, '' if synthetic else label, case['app_value'])

    def marked(which):
        root = html.fragment_fromstring(doc['markup'], create_parent='div')
        if which == 'xl' and case['xl_via'].startswith('값대체'):     # 엑셀이 대신 쓴 당기순이익 줄
            tr, cells = find_row(root, doc['tables'], kinds, '', case['xl_value'])
            number = XL
        elif which == 'xl' and case['xl_label']:
            tr, cells = find_row(root, doc['tables'], kinds, case['xl_label'], case['xl_value'])
            number = XL
        else:
            tr, cells = app_row(root)
            number = APP if which == 'app' else MISS   # 엑셀이 못 찾은 경우: 검증 도구가 찾은 줄을 '엑셀이 못 알아본 줄'로
        if tr is None:
            return excerpt(html.tostring(root, encoding='unicode')), []
        mark(root, tr, number, cells)
        return excerpt(html.tostring(root, encoding='unicode')), [number]
    left, lf = marked('xl')
    right, rf = marked('app')
    if not rf or not lf:
        return None
    return left, lf, right, rf, doc['css']


_F = None


def filings():
    global _F
    if _F is None:
        _F = {f['id']: f for f in json.loads((CORPUS / 'filings.json').read_text(encoding='utf-8'))}
    return _F


def verdict(c, side):
    if side == 'xl':
        return '일치' if c['xl_verdict'].startswith('일치') else '불일치' if c['xl_verdict'] == '불일치' else '값 없음'
    return {'ok': '일치', 'bad': '불일치', 'warn': '확인 필요'}[c['app_status']]


def key_tag(n, text):
    return f'<span class="mark-key" style="--badge:{PALETTE[(n - 1) % 6]};--edge:{BORDER[(n - 1) % 6]}">{text}</span>'


def comparison(src, case, why_xl, why_app):
    r = render_case(src, case)
    if not r:
        return None
    left, lf, right, rf, css = r
    unit = case['app_unit'] or '원'
    if case['xl_via'].startswith('값대체'):
        xl_read = f'지배 줄을 못 찾아 당기순이익 값을 대신 씀 → {won(case["xl_value"], unit)}'
    elif case['xl_via'] == '못찾음→0':
        xl_read = '지배 줄을 찾지 못해 0으로 처리'
    elif not case['xl_label']:
        xl_read = '계정 줄을 찾지 못함'
    else:
        xl_read = f'"{h.escape(case["xl_label"])}" 줄 → {won(case["xl_value"], unit) if case["xl_value"] else "값 없음"}'
    xl_key = key_tag(MISS, '엑셀이 못 알아본 줄') if MISS in lf else key_tag(XL, '엑셀이 읽은 줄')
    vx, va = verdict(case, 'xl'), verdict(case, 'app')
    return f"""<div class="comparison"><div class="panes">
<section class="pane" aria-label="엑셀"><div class="pane-head">엑셀 {xl_key}</div>
<dl class="pane-facts"><dt>읽은 값</dt><dd>{xl_read} · 판정 <b>{vx}</b></dd><dt>이유</dt><dd>{h.escape(why_xl)}</dd></dl>
<iframe data-form data-focus="{lf[0]}" title="엑셀이 읽은 줄" loading="lazy" sandbox="allow-same-origin" srcdoc="{srcdoc(left, css)}"></iframe>
</section><section class="pane" aria-label="검증 도구"><div class="pane-head">검증 도구 {key_tag(APP, '검증 도구가 읽은 줄')}</div>
<dl class="pane-facts"><dt>읽은 값</dt><dd>"{h.escape(case['app_label'] or '')}" 줄 → {won(case['app_value'], unit)} · 판정 <b>{va}</b></dd>
<dt>개선</dt><dd>{h.escape(why_app)}</dd></dl>
<iframe data-report data-labels="{APP}" data-focus="{APP}" title="검증 도구가 읽은 줄" loading="lazy" sandbox="allow-same-origin" srcdoc="{srcdoc(right, css)}"></iframe>
</section></div></div>"""


def pick_cases(cases, code):
    # 당기 사례를 먼저 쓰고, 전기에서만 생기는 유형(S4 등)은 전기 사례를 쓴다
    pool = [c for c in cases if c['class'] == code and c['period'] == 'T'] or [c for c in cases if c['class'] == code]
    names = PREFER.get(code, [])
    pool.sort(key=lambda c: (names.index(c['name']) if c['name'] in names else len(names), c['id']))
    return pool


def stat(num, label, note='', tone=''):
    return (f'<div class="stat {tone}"><b>{num}</b><span>{label}</span>'
            + (f'<small>{note}</small>' if note else '') + '</div>')


MARKETS = {'': '전체', 'K': '코스닥', 'Y': '유가'}


def mtext(values):
    """시장별 문구 {'': 전체, 'K': 코스닥, 'Y': 유가} → data-market-text 속성(guide.js가 선택에 맞춰 바꿈). 처음 보이는 값은 코스닥."""
    return f'<span data-market-text="{h.escape(json.dumps(values, ensure_ascii=False))}">{values["K"]}</span>'


def build(out: Path):
    data = json.loads((out / 'classes.json').read_text(encoding='utf-8'))
    cases = list(csv.DictReader((out / 'classified.csv').open(encoding='utf-8-sig')))
    views = {'': data, **data['markets']}          # 전체 · 코스닥 · 유가
    src = Sources()
    fix_codes = [c for _, _, items in TOPICS for c, *_ in items if c[0] == 'X']
    s_codes = [c for _, _, items in TOPICS for c, *_ in items if c[0] == 'S']

    def count(m, codes):
        """공시 항목(공시 × 연결·별도 × 계정) 단위로 센다. 당기·전기는 올해 감사보고서의 같은 줄에서 읽으므로 한 항목으로 본다."""
        sel = [c for c in cases if c['class'] in codes and (not m or c['market'] == m)]
        return len({(c['id'], c['scope'], c['account']) for c in sel}), len({c['id'] for c in sel})

    def span(m):
        years = views[m]['compared'].get('years') or []
        return f"{years[0]}~{years[-1]}년" if len(years) > 1 else (f"{years[0]}년" if years else '')

    def market_name(m):
        return '코스닥·유가' if not m else MARKETS[m]

    w_codes = sorted({c['class'] for c in cases if c['class'].startswith('W')})
    tiles = []
    for m in MARKETS:
        C = views[m]['compared']
        x_n, x_f = count(m, [c for c in fix_codes if c != 'X7'])
        u_n, u_f = count(m, ['X7'])
        s_n, s_f = count(m, s_codes)
        w_f = count(m, w_codes)[1]

        def row(label, xl_f, items, app_note=''):
            # 검증 도구 칸: 엑셀 칸과 같은 공시를 검증 도구로 본 결과(이 칸들은 정의상 검증 도구가 맞게 판정한 칸)
            return (f'<tr><th scope="row">{label}<small>공시 항목 {items:,}개</small></th>'
                    f'<td class="xs-xl">{xl_f:,}건</td><td class="xs-arrow" aria-hidden="true">→</td>'
                    f'<td class="xs-app">0건{f"<small>{app_note}</small>" if app_note else ""}</td></tr>')
        only_app = '엑셀은 맞게 읽었는데 검증 도구만 잘못 읽은 공시는 없습니다.' if not w_f else f'엑셀은 맞게 읽었는데 검증 도구만 잘못 읽은 공시가 {w_f:,}건 있습니다.'
        tiles.append(f"""<div data-market-view="{m}"{'' if m == 'K' else ' hidden'}>
<p class="xs-lead">{market_name(m)} 감사보고서 제출 공시 <b>{C["filings"]:,}건</b>({C["companies"]:,}사 · {span(m)} 접수)을 같은 첨부 감사보고서로 두 로직에 돌려 비교했습니다.</p>
<table class="xl-score"><thead><tr><th scope="col"><span class="sr-only">구분</span></th><th scope="col">기존 엑셀</th><th aria-hidden="true"></th><th scope="col">개선 로직을 반영한 검증 도구</th></tr></thead><tbody>
{row('계정을 찾지 못했거나 다른 계정을 읽은 공시', x_f, x_n)}
{row('단위 때문에 불일치로 나온 공시', u_f, u_n)}
{row('공시 숫자가 틀렸는데 일치로 나온 공시', s_f, s_n, '모두 불일치로 표시' if s_f else '')}
</tbody></table>
<p class="small xs-note">※ 오른쪽 칸은 기존 엑셀 칸과 같은 공시를 검증 도구로 본 결과입니다. {only_app}</p>
</div>""")

    nav = [('summary', '한눈에 보기')] + [(key, title) for key, title, _ in TOPICS] + [('method', '비교 방법')]
    parts = [f"""<div class="intro" id="summary"><h1>엑셀 로직을 보완한 부분</h1>
<p>코스닥 감사보고서 검증 엑셀(2026-02-23 판, 25사업연도용)의 계정 찾기·판정 로직을 그대로 옮겨, 검증 도구와 <b>같은 첨부 감사보고서</b>로 돌려 보았습니다.
엑셀로는 잘못 읽거나 못 읽던 값을 검증 도구가 어떤 로직으로 바로 읽게 됐는지 정리했습니다. 유가 공시는 같은 엑셀 로직을 적용했다면 어땠을지 보여 줍니다.</p></div>
{"".join(tiles)}
<p class="body-copy">아래 사례마다 <b>왼쪽은 엑셀 로직으로 읽은 줄과 그 이유</b>, <b>오른쪽은 검증 도구가 바꾼 로직과 읽은 줄</b>입니다. 원문 재무제표에 각 로직이 읽은 줄을 칠했습니다.
유형별 숫자는 공시 항목(공시 × 연결·별도 × 계정) 단위로 셉니다. 직전 사업연도 값도 두 로직 모두 올해 감사보고서의 같은 줄에서 읽으므로, 줄을 잘못 읽으면 당기·전기가 함께 틀려 한 항목으로 봅니다.</p>"""]
    for key, title, items in TOPICS:
        rows, blocks = [], []
        for code, head, why_xl, why_app in items:
            stats = {m: dict(zip(('items', 'filings'), count(m, [code]))) for m in MARKETS}
            if not stats['']['items']:
                continue
            market_blocks = []
            for mk in ('K', 'Y'):
                pool = pick_cases([c for c in cases if c['market'] == mk], code)
                block = case = None
                for candidate in pool[:12]:
                    block = comparison(src, candidate, why_xl, why_app)
                    if block:
                        case = candidate
                        break
                if not block:
                    continue
                others = sorted({c['name'] for c in pool} - {case['name']})
                more = (f'<p class="small">같은 유형의 다른 {MARKETS[mk]} 회사: {h.escape(", ".join(others[:12]))}{" 등" if len(others) > 12 else ""}</p>'
                        if others else '')
                market_blocks.append(f"""<div class="market-case" data-case-market="{mk}"{'' if mk == 'K' else ' hidden'}>
<p class="small"><b>{MARKETS[mk]} 사례</b> · {h.escape(case['name'])} {SCOPE[case['scope']]} {ACCOUNT.get(case['account'], case['account'])}
({case['year']}년 접수, 공시 값 {won(case['draft'])})</p>{block}{more}</div>""")
            if not market_blocks:
                print('사례 없음', code, file=sys.stderr)
                continue
            counts = mtext({m: f"공시 항목 {v['items']:,}개 · 공시 {v['filings']:,}건" for m, v in stats.items()})
            blocks.append(f"""<section class="improvement" id="{code}" data-market-section><h3>{h.escape(head)}</h3>
<p class="small">{counts}</p>{"".join(market_blocks)}</section>""")
            rows.append(f'<tr><td><a href="#{code}">{h.escape(head)}</a></td>'
                        f'<td class="numeric">{mtext({m: f'{v["items"]:,}' for m, v in stats.items()})}</td>'
                        f'<td class="numeric">{mtext({m: f'{v["filings"]:,}' for m, v in stats.items()})}</td></tr>')
        if blocks:
            parts.append(f"""<section class="topic" id="{key}" data-market-section><h2>{h.escape(title)}</h2>
<table class="reference-table"><thead><tr><th>개선한 유형</th><th class="numeric">공시 항목</th><th class="numeric">공시</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table>{"".join(blocks)}</section>""")
    target = mtext({m: f"{span(m)} 접수 {market_name(m)} '감사보고서 제출' 공시 중 첨부 재무제표를 읽을 수 있는 "
                       f"{views[m]['compared']['filings']:,}건({views[m]['compared']['companies']:,}사)." for m in MARKETS})
    parts.append(f"""<section class="topic" id="method"><h2>비교 방법</h2>
<dl class="reason">
<dt>대상</dt><dd>{target}
연결·별도의 자산총계·부채총계·자본총계·자본금·매출액·영업이익·법인세차감전 계속사업이익·당기순이익과 연결 지배주주 순이익.</dd>
<dt>엑셀</dt><dd>2026-02-23 엑셀의 계정 찾기(계산용시트), 금액 열 판정(오류검증 시트), 판정(검증 시트)을 옮긴 참고 구현에, 같은 첨부 재무제표를
엑셀 입력시트에 붙여넣은 모양으로 넣었습니다. 부호를 맞춘 뒤 원 단위 또는 천원 단위로 같으면 일치로 보았습니다.
이 엑셀은 코스닥 검증에 쓰던 것이라, 유가 공시는 같은 엑셀 로직을 적용했다면 어땠을지 보는 비교입니다.</dd>
<dt>검증 도구</dt><dd>검증 도구 화면(코스닥·유가)의 함수를 그대로 불러 전수 검증한 결과입니다.</dd>
<dt>분류</dt><dd>두 로직이 읽은 줄과 값을 비교해 원인을 나누었고, 엑셀이 일치로 판정한 공시 오류는 원문을 한 칸씩 열어 확인했습니다.</dd>
</dl>
<p class="small">재현: <code>audit_disclosure/logs/yoo_validation/excel_vs_app.py</code> → <code>excel_vs_app_classify.py</code> → <code>guide_excel.py</code></p>
</section>""")
    page = shell('엑셀 로직을 보완한 부분', '엑셀 로직 보완 사항', nav, ''.join(parts), market_filter=True)
    (GUIDE / 'excel.html').write_bytes(page.encode('utf-8'))
    print(GUIDE / 'excel.html')


if __name__ == '__main__':
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else WORK / 'out' / 'excel-vs-app')
