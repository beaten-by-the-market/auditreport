"""웹앱 개발자 전달 자료(webapp_handoff/) 생성: 사례 CSV 2개 + HTML 4쪽.

    python build_handoff.py --kosdaq <kosdaq.html> --fs <재무제표 XML 폴더> --raw <원문 XML 폴더>
                            --detail <compare_xml_batch 결과.csv> --meta <filing_meta.json>
                            --links <dart_links.json> --out <출력 폴더>

- 원문 렌더링은 XML 에서 직접 그린다(DART 뷰어 모양). 코드 인용은 kosdaq.html·app_run_xml.js 의 실제 줄 번호.
- filing_meta.json: {접수번호: {corp_name, stock_code, report_nm, period_end}}  (dart_periodic.pr_filing)
- dart_links.json:  {접수번호: {"감사보고서": dcmNo, "연결감사보고서": dcmNo}}  (DART 공개 페이지의 첨부 목록)
- 결과물은 외부 파일·인터넷 없이 열린다(DART 원문 링크만 인터넷 필요).
"""
from __future__ import annotations

import argparse, collections, csv, html, json, re
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
CELL_TAGS = {'TD', 'TH', 'TE', 'TU'}
STMT_WORDS = ['포괄손익계산서', '손익계산서', '재무상태표', '자본변동표', '현금흐름표']
PAGE = {'W': '2_웹앱만_놓친_유형.html', 'B': '3_웹앱과_엑셀_모두_놓친_유형.html'}
APP_VERSION = 'kosdaq.html (Version 26.11 · 베타)'
ACC_P = '지배기업 소유주지분 순이익'
ACC_PBT = '법인세비용차감전계속사업이익'
esc = html.escape


# ───────────────────────── 웹앱 계정명 정규화 (kosdaq.html 과 같은 정규식) ─────────────────────────
_PFX = r'(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]+|[IVXLCDM]+|\d+|[①②③④⑤⑥⑦⑧⑨⑩])'


def app_norm(raw: str) -> str:
    """findDrtField 가 비교하는 형태 = auditLabel(normLabel(stripNoteRef(원문)))."""
    s = re.sub(r'\s*[\(\[（［]\s*주석\s*[^\)\]）］]*[\)\]）］]', '', str(raw or ''), flags=re.I)
    s = re.sub(r'\s+', ' ', s).strip()                                                    # stripNoteRef
    s = re.sub(r'&cr;', '', s, flags=re.I).strip()
    s = re.sub(r'^(?:' + _PFX + r'\s*[.．、:)）-]\s*)+', '', s, flags=re.I).strip()          # stripItemPrefix
    s = re.sub(r'\s+', '', re.sub(r'&cr;', '', s, flags=re.I))
    s = re.sub(r'[\-·ㆍ:：\[\]\(\)（）]', '', s)                                            # normLabel
    s = re.sub(r'\(?\s*주석\s*\d+(?:[,.\s]+\d+)*\s*\)?', '', s)
    s = re.sub(r'\s+', '', s)
    s = re.sub(r'^(?:' + _PFX + r'[.．、:)）-])+', '', s, flags=re.I)
    s = re.sub(r'^[\-·ㆍ]+', '', s)
    s = re.sub(r'[()（）\[\]：:]', '', s)
    return s.replace('이익순손실', '이익손실')                                              # auditLabel


# ───────────────────────── XML → 줄 (compare_xml_batch.pasted_rows 와 같은 순서) ─────────────────────────
def cell_text(el) -> str:
    return ''.join(el.itertext()).replace('\r', '').replace('\n', '').strip()


def table_trs(tbl):
    out = []
    for ch in tbl:
        if ch.tag in ('THEAD', 'TBODY'):
            out += [(tr, ch.tag) for tr in ch if tr.tag == 'TR']
        elif ch.tag == 'TR':
            out.append((ch, 'TBODY'))
    return out


class Doc:
    def __init__(self, path: Path):
        root = ET.parse(path).getroot()
        self.nodes: list[tuple[str, ET.Element]] = []
        self.lines: list[dict] = []          # 1부터 세는 엑셀 입력시트 행 = index+1
        self._walk(root.find('BODY/SECTION-1'))

    def _walk(self, node):
        for ch in node:
            if ch.tag == 'TABLE':
                ni = len(self.nodes); self.nodes.append(('TABLE', ch))
                for k, (tr, part) in enumerate(table_trs(ch)):
                    first = next((c for c in tr if c.tag in CELL_TAGS), None)
                    self.lines.append({'node': ni, 'k': k, 'tr': tr, 'part': part,
                                       'label': cell_text(first) if first is not None else ''})
            elif ch.tag in ('P', 'TITLE'):
                ni = len(self.nodes); self.nodes.append((ch.tag, ch))
                self.lines.append({'node': ni, 'k': None, 'tr': None, 'part': None, 'label': cell_text(ch)})
            elif ch.tag == 'PGBRK':
                self.nodes.append(('PGBRK', ch))
            elif ch.tag in ('TABLE-GROUP', 'LIBRARY', 'INSERTION'):
                self._walk(ch)

    def find(self, pred, start=0):
        return [i + 1 for i, l in enumerate(self.lines) if i + 1 > start and pred(l['label'])]

    def title_before(self, ln: int) -> tuple[str, str]:
        """ln 앞의 가장 가까운 재무제표 제목 줄과 그 근처 단위."""
        for i in range(ln - 1, -1, -1):
            n = re.sub(r'\s+', '', self.lines[i]['label'])
            if any(w in n for w in STMT_WORDS) and len(n) < 30:
                unit = ''
                for j in range(i, min(i + 8, len(self.lines))):
                    tr = self.lines[j]['tr']
                    txt = cell_text(tr) if tr is not None else self.lines[j]['label']
                    m = re.search(r'\(?\s*단위\s*[:：]?\s*[^)]*\)?', txt)
                    if m:
                        unit = m.group(0).strip(); break
                return self.lines[i]['label'], unit
        return '', ''


# ───────────────────────── DART 모양 렌더링 ─────────────────────────
ROLE_TEXT = {'target': '정답 줄', 'app': '웹앱이 함께 후보로 본 줄', 'ref': '기준 줄',
             'wrong': '엑셀이 잘못 쓴 줄', 'appok': '웹앱이 찾은 줄'}


def _cell_html(td, badge: str = '', drop_rowspan=False) -> str:
    tag = 'th' if td.tag == 'TH' else 'td'
    attrs = []
    for a in ('COLSPAN', 'ROWSPAN'):
        v = td.get(a)
        if v and v != '1' and not (drop_rowspan and a == 'ROWSPAN'):
            attrs.append(f'{a.lower()}="{esc(v)}"')
    al = (td.get('ALIGN') or '').lower()
    if al in ('right', 'center', 'left'):
        attrs.append(f'style="text-align:{al}"')
    txt = esc(cell_text(td)) or '&nbsp;'
    return f'<{tag} {" ".join(attrs)}>{txt}{badge}</{tag}>'


def _ncols(tbl) -> int:
    best = 1
    for tr, _ in table_trs(tbl):
        best = max(best, sum(int(c.get('COLSPAN', '1') or 1) for c in tr if c.tag in CELL_TAGS))
    return best


def render_table(tbl, show: set[int] | None, roles: dict[int, tuple[str, str]], max_rows=None) -> str:
    """show: 보여줄 본문 행 번호(k) 집합. None 이면 전체(max_rows 까지). roles: k → (역할, 꼬리표)."""
    trs = table_trs(tbl); nc = _ncols(tbl); out = ['<table class="dart-t">']
    skipped = 0; shown_body = 0
    for k, (tr, part) in enumerate(trs):
        is_head = part == 'THEAD'
        visible = is_head or (show is None and (max_rows is None or shown_body < max_rows)) or (show is not None and k in show)
        if not visible:
            skipped += 1; continue
        if skipped:
            out.append(f'<tr class="skip"><td colspan="{nc}">⋯ {skipped}개 행 생략 ⋯</td></tr>'); skipped = 0
        role, note = roles.get(k, ('', ''))
        cells = [c for c in tr if c.tag in CELL_TAGS]
        parts = []
        for ci, c in enumerate(cells):
            badge = f'<span class="badge b-{role}">◀ {esc(note)}</span>' if role and ci == 0 else ''
            parts.append(_cell_html(c, badge, drop_rowspan=show is not None))
        out.append(f'<tr class="{"r-" + role if role else ""}">{"".join(parts)}</tr>')
        if not is_head:
            shown_body += 1
    if skipped:
        out.append(f'<tr class="skip"><td colspan="{nc}">⋯ {skipped}개 행 생략 ⋯</td></tr>')
    out.append('</table>')
    return ''.join(out)


def dart_figure(doc: Doc, focus: list[tuple[int, str, str]], case: dict, before=2, after=2,
                caption_note: str = '') -> str:
    """focus: [(엑셀 행 번호, 역할, 꼬리표)]. 같은 표의 행은 한 표로, 다른 표는 이어서 그린다."""
    by_node = collections.OrderedDict()
    for ln, role, note in sorted(focus):
        l = doc.lines[ln - 1]
        by_node.setdefault(l['node'], []).append((l['k'], role, note))
    title, unit = doc.title_before(min(f[0] for f in focus))
    body = []
    for ni, items in by_node.items():
        tbl = doc.nodes[ni][1]; trs = table_trs(tbl)
        show = set()
        for k, _, _ in items:
            show.update(range(max(0, k - before), min(len(trs), k + after + 1)))
        # 머리글이 TBODY 에 있는 표: '과목/구분' 행까지 보여 준다
        for k, (tr, part) in enumerate(trs[:4]):
            if part == 'TBODY' and re.search(r'과\s*목|구\s*분', cell_text(tr)):
                show.update(range(0, k + 1)); break
        body.append(render_table(tbl, show, {k: (r, n) for k, r, n in items}))
    used = sorted({r for _, r, _ in focus}, key=list(ROLE_TEXT).index)
    legend = ''.join(f'<span class="lg b-{r}"></span>{ROLE_TEXT[r]}' for r in used)
    return (f'<figure class="dart"><figcaption><span class="dt">{esc(case["company"])} · {esc(case["report"])}'
            f'{" · " + esc(re.sub(r"  +", " ", title)) if title else ""}{" · " + esc(unit) if unit else ""}</span>'
            f'<a href="{esc(case["url"])}" target="_blank" rel="noopener">DART 원문 열기 ↗</a></figcaption>'
            f'<div class="dart-body">{"".join(body)}</div>'
            f'<div class="legend">{legend}{(" · " + caption_note) if caption_note else ""}</div></figure>')


def structure_figure(doc: Doc, start_node: int, end_node: int, case: dict, mark_p: str, caption: str) -> str:
    """노드 순서(P / TABLE / PGBRK)를 태그 표시와 함께 그린다 — 표 묶기(extractStmts) 설명용."""
    items = []
    for ni in range(start_node, end_node + 1):
        kind, el = doc.nodes[ni]
        if kind == 'PGBRK':
            items.append('<div class="node pg"><span class="tag">&lt;PGBRK&gt;</span><span>페이지 나눔 — 웹앱은 여기서 표 묶음(그룹)을 끊습니다</span></div>')
        elif kind in ('P', 'TITLE'):
            t = cell_text(el)
            hl = ' hl' if mark_p and mark_p in re.sub(r'\s+', '', t) else ''
            items.append(f'<div class="node p{hl}"><span class="tag">&lt;{kind}&gt;</span><div class="ptext">{esc(t) or "(빈 문단)"}</div>'
                         + ('<span class="badge b-wrong">◀ 제목이 여기(문단)에 있습니다</span>' if hl else '') + '</div>')
        else:
            t = cell_text(el)
            hl = ' hl' if mark_p and mark_p in re.sub(r'\s+', '', t) else ''
            items.append(f'<div class="node t{hl}"><span class="tag">&lt;TABLE&gt;</span>'
                         f'{render_table(el, None, {}, max_rows=4)}'
                         + ('<span class="badge b-target">◀ 제목이 표 안에 있습니다</span>' if hl else '') + '</div>')
    return (f'<figure class="dart struct"><figcaption><span class="dt">{esc(case["company"])} · {esc(case["report"])} · {esc(caption)}</span>'
            f'<a href="{esc(case["url"])}" target="_blank" rel="noopener">DART 원문 열기 ↗</a></figcaption>'
            f'<div class="dart-body">{"".join(items)}</div></figure>')


# ───────────────────────── 코드 인용 ─────────────────────────
class Src:
    def __init__(self, path: Path, label: str):
        self.lines = path.read_text(encoding='utf-8').split('\n'); self.label = label

    def line_of(self, needle: str, after: int = 0) -> int:
        for i in range(after, len(self.lines)):
            if needle in self.lines[i]:
                return i + 1
        raise KeyError(f'{self.label}: {needle!r} 없음')

    def block(self, needle: str, after: int = 0) -> tuple[int, int]:
        s = self.line_of(needle, after); depth = 0; seen = False
        for i in range(s - 1, len(self.lines)):
            for ch in self.lines[i]:
                if ch == '{': depth += 1; seen = True
                elif ch == '}': depth -= 1
            if seen and depth <= 0:
                return s, i + 1
        return s, s

    def render(self, ranges: list[tuple[int, int]], hl: list[str], caption: str) -> str:
        rows = []; prev = None
        for s, e in ranges:
            if prev is not None and s > prev + 1:
                rows.append('<span class="ln gap">⋮</span><span class="gap"></span>')
            for n in range(s, e + 1):
                t = self.lines[n - 1]
                cls = ' class="hl"' if any(h in t for h in hl) else ''
                rows.append(f'<span class="ln">{n}</span><span{cls}>{esc(t) or " "}</span>')
            prev = e
        return (f'<figure class="code"><figcaption>{esc(self.label)} · {esc(caption)}</figcaption>'
                f'<pre>{"".join(rows)}</pre></figure>')


# ───────────────────────── 자료 읽기·분류 ─────────────────────────
def fnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def fmt(v) -> str:
    x = fnum(v)
    return '—' if x is None else f'{int(round(x)):,}'


def load(args):
    det = list(csv.DictReader(open(args.detail, encoding='utf-8-sig')))
    meta = json.loads(Path(args.meta).read_text(encoding='utf-8'))
    links = json.loads(Path(args.links).read_text(encoding='utf-8'))
    by = collections.defaultdict(dict)
    for r in det:
        by[r['file']][r['account']] = r
    cases = {}
    for fn in sorted(by):
        rc, kind = fn[:-4].split('_')
        m = meta.get(rc, {}); rep = '연결감사보고서' if kind == 'con' else '감사보고서'
        dcm = links.get(rc, {}).get(rep)
        url = f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rc}' + (f'&dcmNo={dcm}' if dcm else '')
        pe = str(m.get('period_end', ''))
        cases[fn] = {'file': fn, 'rcept': rc, 'kind': kind, 'report': rep, 'stock': m.get('stock_code', ''),
                     'company': m.get('corp_name') or next(iter(by[fn].values()))['company'],
                     'period': pe[:7].replace('-', '.'), 'url': url, 'rows': by[fn], 'codes': []}
    return cases


def classify(cases):
    unassigned = []
    for c in cases.values():
        rows = c['rows']; codes = []
        if any(r['app'] == '재무제표 못읽음' for r in rows.values()):
            codes.append('W1')
        p = rows.get(ACC_P)
        if p:
            chk = p.get('parent_check', '')
            if p['app'] == '확인필요(동점)' and chk.startswith('일치'): codes.append('W2')
            elif p['app'] == '못찾음' and chk.startswith('일치'): codes.append('W3')
            elif chk.startswith('줄없음') and p['pat'] == '찾음': codes.append('W6')
            elif chk.startswith('줄없음'): codes.append('B3')
            elif chk == '엑셀 값오류': codes.append('B1')
        if rows[ACC_PBT]['app'] in ('못찾음', '값없음') and rows[ACC_PBT]['xl'] == '찾음': codes.append('W4')
        if rows['자본금']['app'] == '못찾음' and rows['자본금']['xl'] == '찾음': codes.append('W5')
        if rows['당기순이익']['app'] == '못찾음' and rows['당기순이익']['xl'] == '못찾음': codes.append('B2')
        if rows['매출액']['app'] == '못찾음' and rows['매출액']['xl'] == '못찾음': codes.append('B4')
        c['codes'] = sorted(set(codes))
        # 분류 누락 점검: 현재 웹앱이 확정 못 한 계정은 반드시 어떤 유형에 들어가야 한다
        for acc, r in rows.items():
            if r['app'] not in ('찾음', '(웹앱 항목 없음)', '재무제표 못읽음') and not codes:
                unassigned.append((c['file'], acc, r['app']))
    if unassigned:
        Path('unassigned_cases.json').write_text(json.dumps(unassigned, ensure_ascii=False, indent=0), encoding='utf-8')
        raise SystemExit(f'분류 안 된 사례 {len(unassigned)}건 → unassigned_cases.json (유형을 추가한 뒤 다시 실행)')


def raw_parse_fail(raw_dir: Path, files) -> set[str]:
    bad = set()
    for fn in files:
        try:
            ET.parse(raw_dir / fn)
        except ET.ParseError:
            bad.add(fn)
    return bad


# ───────────────────────── 공통 HTML ─────────────────────────
CSS = r"""
:root{--bg:#f6f6f3;--panel:#fff;--text:#1d1d1f;--muted:#5d6166;--line:#e1e1dc;--accent:#1f5fbf;--accent-soft:#e8f0fc;
--code-bg:#f4f5f7;--code-hl:#fff4c2;--chip:#eef0f3;
--r-target:#d6f0da;--r-app:#ffe6bf;--r-ref:#dbe7ff;--r-wrong:#ffd5d5;--r-appok:#e6dcff}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#17181a;--panel:#212226;--text:#e9e9ea;--muted:#a3a6ab;--line:#34363b;
--accent:#7fb0ff;--accent-soft:#1f2b3f;--code-bg:#1b1c1f;--code-hl:#4a4320;--chip:#2c2e33}}
:root[data-theme="dark"]{--bg:#17181a;--panel:#212226;--text:#e9e9ea;--muted:#a3a6ab;--line:#34363b;--accent:#7fb0ff;--accent-soft:#1f2b3f;--code-bg:#1b1c1f;--code-hl:#4a4320;--chip:#2c2e33}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.7 -apple-system,"Malgun Gothic","Apple SD Gothic Neo","Noto Sans KR",sans-serif}
a{color:var(--accent)}
header.top{position:sticky;top:0;z-index:5;background:var(--panel);border-bottom:1px solid var(--line)}
header.top .in{max-width:1120px;margin:0 auto;padding:10px 16px;display:flex;gap:18px;align-items:center;flex-wrap:wrap}
header.top b{font-size:14px}
header.top nav{display:flex;gap:4px;flex-wrap:wrap}
header.top nav a{font-size:13px;text-decoration:none;color:var(--muted);padding:4px 10px;border-radius:6px}
header.top nav a.on,header.top nav a:hover{background:var(--accent-soft);color:var(--accent)}
main{max-width:1120px;margin:0 auto;padding:24px 16px 80px}
h1{font-size:26px;line-height:1.35;margin:8px 0 6px}
h2{font-size:20px;margin:40px 0 10px}
h3{font-size:16px;margin:26px 0 8px}
p{margin:8px 0}
.lead{color:var(--muted);margin-bottom:20px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:20px 22px;margin:18px 0}
.type{scroll-margin-top:70px}
.type>h2{margin-top:0;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.code-chip{font:600 13px/1 ui-monospace,Consolas,monospace;background:var(--accent);color:#fff;border-radius:6px;padding:5px 8px}
.meta{display:flex;gap:8px;flex-wrap:wrap;margin:4px 0 12px}
.meta span{background:var(--chip);border-radius:999px;padding:2px 10px;font-size:13px;color:var(--muted)}
table.plain{border-collapse:collapse;width:100%;font-size:14px;margin:8px 0}
table.plain th,table.plain td{border-bottom:1px solid var(--line);padding:7px 8px;text-align:left;vertical-align:top}
table.plain th{font-weight:600;color:var(--muted);font-size:13px;background:var(--panel)}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.wrap{overflow-x:auto}
details{margin:10px 0}
summary{cursor:pointer;color:var(--accent);font-weight:600}
.note{border-left:3px solid var(--accent);background:var(--accent-soft);padding:10px 14px;border-radius:0 8px 8px 0;margin:12px 0}
.warn{border-left-color:#c77700;background:color-mix(in srgb,#c77700 12%,var(--panel))}
kbd,code{font-family:ui-monospace,Consolas,monospace;font-size:.92em;background:var(--chip);padding:1px 5px;border-radius:4px}
/* DART 원문 */
figure{margin:14px 0}
figure.dart{border:1px solid var(--line);border-radius:10px;overflow:hidden;background:#fff;color:#000}
figure.dart figcaption,figure.code figcaption{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;
  padding:8px 12px;font-size:13px;background:#eef1f5;color:#333;border-bottom:1px solid #d9dde3}
figure.dart figcaption a{font-weight:600;color:#1f5fbf;white-space:nowrap}
.dart-body{padding:14px;overflow-x:auto;font:13px/1.5 "굴림",Gulim,"Malgun Gothic",sans-serif}
table.dart-t{border-collapse:collapse;min-width:520px;margin:0 auto 6px}
table.dart-t th,table.dart-t td{border:1px solid #8c8c8c;padding:3px 8px;white-space:nowrap}
table.dart-t th{background:#e4e4e4;font-weight:normal;text-align:center}
table.dart-t tr.skip td{text-align:center;color:#888;background:#fafafa;font-size:12px;border-left:none;border-right:none}
tr.r-target td{background:var(--r-target)} tr.r-app td{background:var(--r-app)} tr.r-ref td{background:var(--r-ref)}
tr.r-wrong td{background:var(--r-wrong)} tr.r-appok td{background:var(--r-appok)}
.badge{display:inline-block;margin-left:8px;font:600 11px/1.6 -apple-system,"Malgun Gothic",sans-serif;padding:0 6px;border-radius:4px;color:#222;white-space:nowrap}
.b-target{background:#9fdcaa}.b-app{background:#ffc979}.b-ref{background:#a9c6ff}.b-wrong{background:#ff9f9f}.b-appok{background:#c9b5ff}
.legend{padding:6px 12px 10px;font-size:12px;color:#555;display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.legend .lg{display:inline-block;width:12px;height:12px;border-radius:3px;margin-left:8px}
.legend .lg.b-target{background:var(--r-target);border:1px solid #9fdcaa}.legend .lg.b-app{background:var(--r-app);border:1px solid #ffc979}
.legend .lg.b-ref{background:var(--r-ref);border:1px solid #a9c6ff}.legend .lg.b-wrong{background:var(--r-wrong);border:1px solid #ff9f9f}
.legend .lg.b-appok{background:var(--r-appok);border:1px solid #c9b5ff}
.struct .node{display:flex;gap:10px;align-items:flex-start;padding:6px 4px;border-bottom:1px dashed #ddd;flex-wrap:wrap}
.struct .node.hl{background:#fff6d6}
.struct .tag{font:12px ui-monospace,Consolas,monospace;color:#6b4ea0;background:#f1ecfb;border-radius:4px;padding:1px 6px;flex:none}
.struct .pg{color:#8a5a00;background:#fff3df}
.struct .ptext{white-space:pre-wrap}
.struct table.dart-t{margin:0}
/* 코드 */
figure.code{border:1px solid var(--line);border-radius:10px;overflow:hidden;background:var(--code-bg)}
figure.code figcaption{background:var(--chip);color:var(--muted);border-bottom:1px solid var(--line)}
figure.code pre{margin:0;padding:10px 0;overflow-x:auto;font:12.5px/1.55 ui-monospace,Consolas,"D2Coding",monospace;
  display:grid;grid-template-columns:max-content 1fr}
figure.code .ln{color:var(--muted);text-align:right;padding:0 10px 0 12px;user-select:none;opacity:.7}
figure.code pre span:not(.ln){white-space:pre-wrap;word-break:break-all;padding-right:12px}
figure.code .hl{background:var(--code-hl)}
figure.code .gap{color:var(--muted)}
.two{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media (max-width:820px){.two{grid-template-columns:1fr}h1{font-size:22px}}
.fixok{color:#1b7f3a;font-weight:600}
.toc a{text-decoration:none}
"""

NAV = [('index.html', '처음'), ('1_사례목록.html', '1. 사례 목록'), (PAGE['W'], '2. 웹앱만 놓친 유형'),
       (PAGE['B'], '3. 웹앱·엑셀 모두 놓친 유형')]


def page(title: str, current: str, body: str, script: str = '') -> str:
    nav = ''.join(f'<a href="{h}"{" class=on" if h == current else ""}>{t}</a>' for h, t in NAV)
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)}</title>'
            f'<style>{CSS}</style></head><body><header class="top"><div class="in"><b>감사보고서 공시 검증 웹앱 · 개선 사례집</b>'
            f'<nav>{nav}</nav></div></header><main>{body}</main>{script}</body></html>')


# ───────────────────────── 사례 표 ─────────────────────────
def app_text(r) -> str:
    a = r['app']
    if a == '찾음': return f'찾음: {esc(r["app_label"])}'
    if a == '확인필요(동점)': return f'확인 필요 (후보 {r["app_count"]}개)'
    if a == '재무제표 못읽음': return '재무제표를 못 읽음'
    return '못 찾음'


def xl_text(r) -> str:
    if r['xl'] == '찾음':
        if r.get('xl_via', '').startswith('값대체'):
            return f'(줄 없음) 당기순이익 값 대체 = {fmt(r["xl_cur"])}'
        return f'{esc(r["xl_label"])} = {fmt(r["xl_cur"])}'
    if r['xl'] == '값오류':
        return f'{esc(r["xl_label"])} → 값 오류'
    return '못 찾음'


def pat_text(r) -> str:
    if r['pat'] == '찾음':
        same = r.get('pat_agree_cur') == 'True'
        return f'<span class="{"fixok" if same else ""}">찾음 = {fmt(r["pat_cur"])}{" (엑셀과 같음)" if same else ""}</span>'
    return '확인 필요로 남음'


def case_table(cs: list[dict], acc: str | None, show_label=True) -> str:
    head = ('<tr><th>종목코드</th><th>종목명</th><th>보고서</th><th>결산</th>' + ('<th>원문 표기</th>' if show_label else '') +
            '<th>현재 웹앱</th><th>엑셀 2026</th><th>제안 반영 웹앱</th><th>원문</th></tr>')
    rows = []
    for c in cs:
        r = c['rows'][acc] if acc else None
        cells = [esc(c['stock']), esc(c['company']), esc(c['report']), esc(c['period'])]
        if show_label:
            cells.append(esc(r['xl_label']) if r and r['xl_label'] else '—')
        cells += [app_text(r) if r else '', xl_text(r) if r else '', pat_text(r) if r else '',
                  f'<a href="{esc(c["url"])}" target="_blank" rel="noopener">DART ↗</a>']
        rows.append('<tr>' + ''.join(f'<td>{x}</td>' for x in cells) + '</tr>')
    return f'<div class="wrap"><table class="plain">{head}{"".join(rows)}</table></div>'


# ───────────────────────── 쪽 만들기 ─────────────────────────
TYPES = {
    'W1': ('재무제표 제목이 표가 아니라 문단에 있는 문서', '전 계정'),
    'W2': ('지배주주 순이익: 같은 계정명이 두 번 나와 후보가 2개', '지배기업 소유주지분 순이익'),
    'W3': ('지배주주 순이익: 별칭에 없는 표기', '지배기업 소유주지분 순이익'),
    'W4': ('법인세차감전이익: 별칭에 없는 표기', '법인세비용차감전계속사업이익'),
    'W5': ('자본금: 대체계정(보통주자본금·납입자본)', '자본금'),
    'W6': ('지배주주 순이익: 귀속 구분 자체가 없는 연결 손익계산서', '지배기업 소유주지분 순이익'),
    'B1': ('지배주주 순이익이 계속영업·중단영업 두 줄로 나뉨', '지배기업 소유주지분 순이익'),
    'B2': ('손익계산서에 당기순이익 합계 줄이 없음 (포괄손익계산서에만 있음)', '당기순이익 · 지배기업 소유주지분 순이익'),
    'B3': ('총포괄이익의 귀속만 있고 당기순이익의 귀속은 없음', '지배기업 소유주지분 순이익'),
    'B4': ('은행 손익계산서 서식 (매출액 줄 없음)', '매출액'),
}


def build(args):
    out = Path(args.out); (out / 'data').mkdir(parents=True, exist_ok=True)
    cases = load(args); classify(cases)
    K = Src(Path(args.kosdaq), f'웹앱 {APP_VERSION}')
    F = Src(HERE / 'app_run_xml.js', '제안 반영 참고 구현 app_run_xml.js')
    fs = Path(args.fs)
    bad_xml = raw_parse_fail(Path(args.raw), cases.keys())
    docs: dict[str, Doc] = {}

    def doc(c):
        if c['file'] not in docs:
            docs[c['file']] = Doc(fs / c['file'])
        return docs[c['file']]

    by_code = collections.defaultdict(list)
    for c in cases.values():
        for code in c['codes']:
            by_code[code].append(c)
    for v in by_code.values():
        v.sort(key=lambda c: (c['company'], c['rcept'], c['kind']))

    def ln(c, acc):
        x = c['rows'][acc].get('xl_line')
        return int(x) if x else None

    def pick(code, acc, label_norm):
        for c in by_code[code]:
            if re.sub(r'\s+', '', c['rows'][acc].get('xl_label') or '') == label_norm:
                return c
        return by_code[code][0]

    # ── CSV + 1쪽 ──────────────────────────────────────────
    cols = ['종목코드', '종목명', '보고서구분', '결산기', '접수번호', 'DART_URL', '유형코드', '원문XML_파싱오류']
    allrows = []
    for c in sorted(cases.values(), key=lambda c: (c['company'], c['rcept'], c['kind'])):
        allrows.append([c['stock'], c['company'], c['report'], c['period'], c['rcept'], c['url'],
                        ';'.join(c['codes']), 'Y' if c['file'] in bad_xml else 'N'])
    probs = [r for r in allrows if r[6]]
    for name, rows in (('전체_사례.csv', allrows), ('문제_사례.csv', probs)):
        with open(out / 'data' / name, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f); w.writerow(cols); w.writerows(rows)
    (out / '1_사례목록.html').write_text(page_list(cols, allrows, probs), encoding='utf-8')

    # ── 2쪽: 웹앱만 놓친 유형 ─────────────────────────────
    S = []
    # W1
    c = next(x for x in by_code['W1'] if x['kind'] == 'sep')
    d = doc(c)
    p_idx = next(i for i, (k, el) in enumerate(d.nodes) if k == 'P' and '재무상태표' in re.sub(r'\s+', '', cell_text(el)))
    s0 = max(i for i in range(p_idx) if d.nodes[i][0] == 'PGBRK') if any(d.nodes[i][0] == 'PGBRK' for i in range(p_idx)) else p_idx - 1
    e0 = next(i for i in range(p_idx + 1, len(d.nodes)) if d.nodes[i][0] == 'TABLE' and len(table_trs(d.nodes[i][1])) > 8)
    for normal in sorted((x for x in cases.values() if not x['codes'] and x['kind'] == 'sep'), key=lambda x: x['file']):
        dn = doc(normal)
        t_idx = next((i for i, (k, el) in enumerate(dn.nodes) if k == 'TABLE' and len(table_trs(el)) <= 2
                      and re.sub(r'\s+', '', cell_text(el)) == '재무상태표'), None)
        if t_idx is not None:
            break
    n0 = max([i for i in range(t_idx) if dn.nodes[i][0] == 'PGBRK'] or [t_idx - 1])
    n1 = next(i for i in range(t_idx + 1, len(dn.nodes)) if dn.nodes[i][0] == 'TABLE' and len(table_trs(dn.nodes[i][1])) > 8)
    s, e = K.block('function extractStmts(xmlDoc){')
    fs_, fe = F.block('function extractStmtsPatched(xmlDoc)')
    S.append(type_section('W1', by_code['W1'], f"""
<p>웹앱은 감사보고서의 <b>재무제표 SECTION 안 표들을 <code>PGBRK</code>(페이지 나눔)로 묶은 뒤</b>, 각 묶음의 글자에 "재무상태표"·"손익계산서" 같은 제목이 있는지 보고 어느 재무제표인지 정합니다.
그런데 이 문서들은 제목 <code>재 무 상 태 표</code> 가 표(<code>&lt;TABLE&gt;</code>)가 아니라 <b>문단(<code>&lt;P&gt;</code>)</b>에 들어 있습니다.
웹앱은 표의 글자만 이어 붙여 제목을 찾기 때문에 어느 묶음에서도 제목을 찾지 못하고, 결국 <b>"재무제표를 찾지 못했습니다"</b>로 멈춥니다. 이 문서는 모든 계정이 검증되지 않습니다.</p>
<p>엑셀은 붙여넣은 모든 줄(문단 포함)에서 제목 글자를 찾기 때문에 같은 문서를 정상적으로 읽었습니다.</p>""",
        figs=[structure_figure(dn, n0, n1, normal, '재무상태표', '보통 문서: 제목이 표 안에 있음'),
              structure_figure(d, s0, e0, c, '재무상태표', '이 유형: 제목이 문단에 있음')],
        code_html=K.render([(s, e)], ["if(c.tagName==='TABLE')cur.push(c)", 'const gt=normLabel(grp.map'],
                      'extractStmts — 묶음 제목을 TABLE 글자로만 판정'),
        why="""<p>노란 줄을 보면 묶음(<code>cur</code>)에는 <code>TABLE</code>만 들어가고, 제목 판정(<code>gt</code>)도 그 표들의 글자로만 합니다.
문단은 아예 무시되므로 제목이 문단에 있으면 판정할 글자가 없습니다. 아래쪽의 <code>INSERTION</code> 대체 경로도 이 문서들에는 해당 태그가 없어 동작하지 않습니다.</p>""",
        fix=F.render([(fs_, fe)], ["else if (c.tagName === 'P') text +="], 'extractStmtsPatched'),
        fix_note='같은 페이지(PGBRK 사이)의 문단 글자도 제목 판정에 넣으면 됩니다. 이렇게 고친 코드로 3건 모두 정상적으로 읽히고 모든 계정 값이 엑셀과 같았습니다.',
        acc=None))

    # W2
    figs = []
    for c in by_code['W2'][:2]:
        d = doc(c); t = ln(c, ACC_P); ni = ln(c, '당기순이익')
        same = d.find(lambda s, L=re.sub(r'\s+', '', d.lines[t - 1]['label']): re.sub(r'\s+', '', s) == L, start=t)
        foc = [(ni, 'ref', '당기순이익 (범위 시작)'), (t, 'target', '정답: 당기순이익의 귀속')] + [(x, 'app', '총포괄이익의 귀속 (웹앱 후보 2)') for x in same[:1]]
        figs.append(dart_figure(d, foc, c, before=1, after=2))
    a1, a2 = K.block('function auditAttributionContext(previous, label)')
    b1, b2 = K.block('function auditAttributionScore(target, context)')
    fd = K.line_of('function findDrtField(sec, f)')
    c1 = K.line_of('attributionContext = auditAttributionContext', fd); c2 = K.line_of('cand.sort(', fd)
    p1, p2 = F.block('function findParentProfitPatched(sec)')
    S.append(type_section('W2', by_code['W2'], """
<p>연결 손익계산서 아래에는 보통 "당기순이익의 귀속"과 "총포괄이익의 귀속"이 차례로 나오고, 둘 다 <code>지배기업 소유주지분</code>이라는 <b>똑같은 계정명</b>을 씁니다.
공시에 필요한 것은 앞쪽(당기순이익의 귀속)입니다.</p>
<p>웹앱은 <code>당기순이익의 귀속:</code> 같은 <b>"귀속" 머리줄</b>이 있을 때만 앞뒤를 구분합니다. 이 14건은 머리줄 없이 <code>당기순이익</code>·<code>총포괄이익</code> 줄 바로 아래에 지배/비지배가 붙어 있어서
두 줄이 같은 점수가 되고, 웹앱은 <b>"후보 2개 → 확인 필요"</b>로 둡니다.</p>
<p>엑셀은 계정명이 아니라 <b>위치</b>로 구분합니다. "당기순이익 줄 다음부터 <code>포괄…귀속</code> 줄 전까지" 범위에서 <code>지배</code>가 들어간 첫 줄을 씁니다. 14건 모두 엑셀이 찾은 값이 "지배 + 비지배 = 당기순이익" 검산을 통과했습니다.</p>""",
        figs=figs,
        code_html=K.render([(a1, a2), (b1, b2), (c1 - 1, c1 + 2), (c2, c2 + 9)],
                      ['(귀속|배분)', 'amb = top.length > 1'], 'auditAttributionContext · findDrtField'),
        why="""<p>문맥(<code>attributionContext</code>)은 계정명에 <code>귀속</code>이나 <code>배분</code>이 있는 줄에서만 바뀝니다(노란 줄).
머리줄이 없으면 문맥이 끝까지 비어 있어 가산점이 0이고, 두 후보가 같은 100점이 됩니다. 마지막에 최고점 후보가 둘 이상이면 <code>ambiguous</code>가 됩니다.</p>""",
        fix=F.render([(p1, p2)], ["if (n.includes('포괄') && /(귀속|배분)/.test(n)) return null;",
                                  "if (n.includes('지배') && !/(비지배|계속|중단)/.test(n))"], 'findParentProfitPatched'),
        fix_note=('당기순이익 필드 위치를 기준으로 범위를 정하고, 범위 끝은 "첫 <code>포괄</code> 줄"이 아니라 "<code>포괄</code>과 <code>귀속/배분</code>이 함께 든 줄"로 합니다. '
                  '당기순이익 다음에 기타포괄손익 항목이 먼저 나오는 서식이 있기 때문입니다. 이 코드로 14건 모두 엑셀 값과 같아졌습니다.'),
        acc=ACC_P))

    # W3
    variants = collections.Counter(re.sub(r'\s+', ' ', c['rows'][ACC_P]['xl_label']).strip() for c in by_code['W3'])
    vt = ''.join(f'<tr><td>{esc(v)}</td><td><code>{esc(app_norm(v))}</code></td><td class="num">{n}</td></tr>'
                 for v, n in variants.most_common())
    alias_list = ', '.join(f'<code>{a}</code>' for a in ['지배기업소유주지분', '지배기업의소유주에게귀속되는당기순이익', '지배기업소유주지분순이익'])
    figs = []
    for lab in ['지배기업의소유주지분', '지배기업주주지분', '1.지배기업지분에게귀속되는당기순이익(손실)']:
        c = pick('W3', ACC_P, lab); d = doc(c)
        figs.append(dart_figure(d, [(ln(c, '당기순이익'), 'ref', '당기순이익'), (ln(c, ACC_P), 'target', '정답 (웹앱은 못 찾음)')], c, before=1, after=1))
    al1, al2 = K.block('const AUDIT_ITEM_ALIASES = {')
    m1, m2 = K.block('function auditMatchScore(label, aliases, custom = [])')
    S.append(type_section('W3', by_code['W3'], f"""
<p>웹앱은 계정명을 정규화(공백·번호·괄호 제거)한 뒤 <b>별칭 목록과 글자가 완전히 같을 때만</b> 그 계정으로 인정합니다. 지배주주 순이익의 별칭은 {alias_list} 3개뿐입니다.</p>
<p>실제 연결감사보고서 38건은 이 3개와 한 글자라도 다른 표기를 썼습니다. <code>지배기업<b>의</b> 소유주지분</code>처럼 조사 하나만 들어가도 못 찾습니다.
엑셀은 "<code>지배</code>가 들어 있고 <code>비·계·법·차·포</code>가 없는 줄"이라는 글자 포함 규칙과 위치 범위를 함께 써서 38건을 모두 찾았고, 검산도 모두 통과했습니다.</p>
<h3>실제로 쓰인 표기 {len(variants)}종</h3>
<div class="wrap"><table class="plain"><tr><th>원문 표기</th><th>웹앱 정규화 결과 (별칭과 비교되는 글자)</th><th class="num">건수</th></tr>{vt}</table></div>
<p class="note">표기가 이렇게 다양해서 <b>별칭을 늘리는 방식으로는 따라갈 수 없습니다.</b> W2와 같은 위치 범위 판정(<code>findParentProfitPatched</code>)을 쓰면 이 38건도 함께 해결됩니다.</p>""",
        figs=figs,
        code_html=K.render([(al1, al2), (m1, m2)], ["'지배기업 소유주지분 순이익'", 'exact(aliases)', "normalized === '연결' + key"],
                      'AUDIT_ITEM_ALIASES · auditMatchScore'),
        why="""<p>점수는 완전일치(100점)와 "<code>연결</code>+별칭", "별칭+<code>합계</code>"(70점)뿐입니다. 위 표의 정규화 결과 중 별칭 3개와 똑같은 것이 하나도 없어서 모두 0점, 즉 "못 찾음"이 됩니다.</p>""",
        fix=F.render([(p1, p2)], ["if (n.includes('지배') && !/(비지배|계속|중단)/.test(n))"], 'findParentProfitPatched (W2와 같은 코드)'),
        fix_note='범위 안에서 "<code>지배</code> 포함, <code>비지배·계속·중단</code> 제외"로 판정합니다. 이 코드로 38건 모두 엑셀 값과 같아졌습니다.',
        acc=ACC_P))

    # W4
    variants = collections.Counter(re.sub(r'\s+', ' ', c['rows'][ACC_PBT]['xl_label']).strip() for c in by_code['W4'])
    vt = ''.join(f'<tr><td>{esc(v)}</td><td><code>{esc(app_norm(v))}</code></td><td class="num">{n}</td></tr>'
                 for v, n in variants.most_common())
    figs = []
    for lab in ['법인세차감전순이익(손실)', 'V.당기법인세차감전순이익', '법인세비용차감전계속영업이익(손실)', 'XI.법인세비용차감순전이익']:
        c = pick('W4', ACC_PBT, lab)
        figs.append(dart_figure(doc(c), [(ln(c, ACC_PBT), 'target', '정답 (웹앱은 못 찾음)')], c, before=1, after=1))
    pl = K.line_of("'법인세비용차감전계속사업이익':[", K.line_of('const PROFIT_LOSS_LABEL_RULES'))
    pl2 = K.line_of('세전손익', pl)
    ali = K.line_of("'법인세비용차감전계속사업이익': [")
    al3 = K.line_of("'법인세비용차감전계속사업이익':PROFIT_LOSS_LABEL_RULES")
    l1, l2 = K.block('function auditLabel(value)')
    x1, x2 = F.block('const EXTRA_ALIASES = {')
    S.append(type_section('W4', by_code['W4'], f"""
<p>W3과 같은 완전일치 문제입니다. 법인세차감전이익은 별칭이 19개로 많은 편이고 <code>법인세차감전순이익</code>도 들어 있습니다.
그런데 실제로 가장 흔한 표기인 <code>법인세차감전순이익<b>(손실)</b></code>은 정규화하면 <code>법인세차감전순이익손실</code>이 되고, 이 글자는 별칭에 없습니다.
별칭에는 "비용"이 들어간 <code>법인세비용차감전순이익손실</code>만 있습니다.</p>
<p>엑셀은 "<code>법인세차감전</code> 여섯 글자가 모두 들어 있으면" 인정하므로 14건을 모두 찾았습니다.</p>
<h3>실제로 쓰인 표기</h3>
<div class="wrap"><table class="plain"><tr><th>원문 표기</th><th>웹앱 정규화 결과</th><th class="num">건수</th></tr>{vt}</table></div>""",
        figs=figs,
        code_html=K.render([(ali, ali + 2), (pl, pl2), (al3, al3), (l1, l2)], ["'법인세비용차감전순이익손실'", "법인세차감전순이익',polarity", '이익순손실'],
                      'AUDIT_ITEM_ALIASES · PROFIT_LOSS_LABEL_RULES · ALIASES · auditLabel'),
        why="""<p>별칭은 <code>AUDIT_ITEM_ALIASES</code>와, <code>ALIASES</code>를 거쳐 들어오는 <code>PROFIT_LOSS_LABEL_RULES</code>의 라벨을 합친 것입니다.
<code>법인세차감전순이익</code>·<code>법인세차감전순손실</code>·<code>법인세차감전순손익</code>은 있지만 <code>법인세차감전순이익손실</code>은 없습니다.
<code>auditLabel</code>의 <code>이익순손실→이익손실</code> 치환도 이 표기에는 해당하지 않습니다.</p>
<p><code>XI.법인세비용차감순전이익</code>은 회사가 글자 순서를 잘못 쓴 것입니다(차감<b>전순</b> → 차감<b>순전</b>). 별칭으로는 잡을 수 없고, 엑셀처럼 글자 포함 판정을 하면 잡힙니다.</p>""",
        fix=F.render([(x1, x2)], ["'법인세차감전순이익손실'", "'당기법인세차감전순이익'", "'법인세비용차감전계속영업이익손실'"], 'EXTRA_ALIASES'),
        fix_note=('표기 8개를 추가하면 14건 중 13건이 해결됩니다(오기 1건 제외). 손실 표기의 부호 처리를 위해 <code>PROFIT_LOSS_LABEL_RULES</code>에 '
                  '<code>법인세차감전순이익손실</code>(neutral)·<code>법인세비용차감전계속영업손실</code>(loss) 등을 넣는 방식도 좋습니다. 그러면 별칭에도 자동으로 들어갑니다.'),
        acc=ACC_PBT))

    # W5
    c = by_code['W5'][0]
    vl1 = K.line_of('const found=findDrtField(f.sec,f);', K.line_of('function verifyAll(){'))
    ca = F.line_of('const CAPITAL_FALLBACK'); r1 = F.line_of("if (!found && f.label === '자본금')")
    S.append(type_section('W5', by_code['W5'], """
<p>자본금 줄 대신 <code>보통주자본금</code>(또는 <code>납입자본</code>)만 적은 회사가 있습니다. 웹앱의 자본금 별칭은 <code>자본금</code> 하나뿐이고 대체계정이 없어서 못 찾습니다.</p>
<p>엑셀은 오류검증 시트에서 <code>IFERROR(자본금, 납입자본)</code>으로 대체계정을 두었고, 글자 포함 판정이라 <code>보통주자본금</code>도 "자본금" 글자를 포함해서 찾았습니다.</p>""",
        figs=[dart_figure(doc(c), [(ln(c, '자본금'), 'target', '정답 (웹앱은 못 찾음)')], c, before=2, after=2)],
        code_html=K.render([(K.line_of("'자본금': ['자본금']"), K.line_of("'자본금': ['자본금']")), (K.line_of('const ALIASES={'), K.line_of('const ALIASES={') + 1),
                       (vl1 - 1, vl1 + 1)], ["'자본금'", 'const found=findDrtField(f.sec,f);'], 'AUDIT_ITEM_ALIASES · ALIASES · verifyAll'),
        why='<p>자본금 별칭이 <code>자본금</code> 하나이고, <code>verifyAll</code>은 <code>findDrtField</code>가 못 찾으면 바로 "확인 필요"로 넘어갑니다. 대체계정을 시도하는 단계가 없습니다.</p>',
        fix=F.render([(ca, ca), (r1, r1 + 6)], ["CAPITAL_FALLBACK"], 'CAPITAL_FALLBACK · runFieldPatched 의 자본금 처리'),
        fix_note='자본금을 못 찾았을 때만 <code>납입자본</code>·<code>보통주자본금</code>을 찾고, 결과에 "대체계정으로 찾음"을 표시합니다. 같은 함수는 단위서식 70567-38 검증에도 쓸 수 있습니다.',
        acc='자본금'))

    # W6
    c = next(x for x in by_code['W6'] if 'W1' not in x['codes']); d = doc(c); n = ln(c, '당기순이익')
    nf1, nf2 = F.block('function parentFromNetIncomeIfNoNci(sec)')
    v2 = K.line_of("reason='DRT에서 대응 항목 또는 값을 자동으로 찾지 못했습니다.'")
    S.append(type_section('W6', by_code['W6'], """
<p>비지배지분이 없는 연결재무제표는 손익계산서에 "당기순이익의 귀속" 구분 자체를 적지 않는 경우가 많습니다. 이때는 <b>당기순이익 전액이 지배주주 몫</b>입니다.</p>
<p>웹앱은 지배주주 줄을 찾지 못하므로 "확인 필요"로 둡니다. 엑셀은 오류검증 시트에서 지배주주 줄이 없으면 당기순이익 값을 그대로 쓰게 되어 있어(<code>E24</code>) 이 6건에서는 결과적으로 맞았습니다.</p>
<p class="note warn">다만 엑셀의 이 대체는 <b>조건 없이</b> 일어납니다. 비지배지분이 실제로 있는데 귀속 표시 방식이 달라 줄을 못 찾은 경우에도 당기순이익을 써서 틀린 값을 냅니다. 이 경우는 3쪽 <a href="{PAGE_B}#B3">B3</a>에서 다룹니다. 웹앱에 옮길 때는 아래처럼 <b>손익계산서에 <code>비지배</code> 줄이 하나도 없을 때만</b> 대체해야 합니다.</p>""".replace('{PAGE_B}', PAGE['B']),
        figs=[dart_figure(d, [(n, 'target', '당기순이익 = 지배주주 몫')], c, before=1, after=6,
                          caption_note='당기순이익 아래에 지배/비지배 귀속 줄이 없습니다')],
        code_html=K.render([(v2 - 2, v2 + 1)], ['DRT에서 대응 항목 또는 값을 자동으로 찾지 못했습니다'], 'verifyAll'),
        why='<p>지배주주 줄을 못 찾으면 다른 정보 없이 "확인 필요"가 됩니다. 손익계산서에 비지배지분이 아예 없다는 사실을 활용하지 않습니다.</p>',
        fix=F.render([(nf1, nf2)], ["includes('비지배')) return null", "via: '귀속 구분 없음 → 당기순이익'"], 'parentFromNetIncomeIfNoNci'),
        fix_note='6건 모두 당기순이익 값을 "귀속 구분 없음"으로 표시해 확정합니다. 비지배 줄이 있는 B3의 2건은 이 조건에 걸려 확인 필요로 남습니다(올바른 동작).',
        acc=ACC_P))

    toc_w = ''.join(f'<li><a href="#{k}"><b>{k}</b> {esc(TYPES[k][0])}</a> — {len(by_code[k])}건</li>' for k in ['W1', 'W2', 'W3', 'W4', 'W5', 'W6'])
    intro = f"""<h1>2. 웹앱이 놓쳤지만 엑셀은 잡아낸 유형</h1>
<p class="lead">실제 감사보고서 180건에서 현재 웹앱({esc(APP_VERSION)})은 값을 확정하지 못했지만, 엑셀 2026 로직은 맞는 값을 찾은 경우를 여섯 가지 유형으로 나눴습니다.
유형마다 원문이 어떻게 생겼는지, 웹앱 코드의 어느 부분 때문에 빠졌는지, 어떻게 고치면 되는지를 순서대로 적었습니다.</p>
<div class="card"><ul class="toc">{toc_w}</ul>
<p>"제안 반영 웹앱"은 각 유형 끝의 참고 코드를 넣어 같은 180건을 다시 돌린 결과입니다. 코드는 <code>account_detection/tools/webapp_compare/app_run_xml.js</code>에 있고, 원래 웹앱 함수를 그대로 쓰면서 필요한 부분만 바꿨습니다.</p>
<p>원문 그림의 색: <span class="badge b-target">정답 줄</span> <span class="badge b-app">웹앱이 함께 후보로 본 줄</span> <span class="badge b-ref">기준 줄</span> <span class="badge b-wrong">엑셀이 잘못 쓴 줄</span></p></div>"""
    (out / PAGE['W']).write_text(page('2. 웹앱만 놓친 유형', PAGE['W'], intro + ''.join(S)), encoding='utf-8')

    # ── 3쪽: 모두 놓친 유형 ──────────────────────────────
    S = []
    c = by_code['B1'][0]; d = doc(c); n = ln(c, '당기순이익'); x = ln(c, ACC_P)
    cont = [i for i in d.find(lambda s: '지배기업' in s and '계속영업' in s and '포괄' not in s, n)][:1]
    S.append(type_section('B1', by_code['B1'], """
<p>당기순이익의 귀속을 <b>계속영업손익과 중단영업손익으로 나눠</b> 적은 서식입니다. 지배주주 몫이 두 줄(<code>지배기업의 소유주 계속영업손실</code>, <code>지배기업의 소유주 중단영업손실</code>)로 나뉘어 있어서 <b>정답은 두 줄의 합</b>입니다.</p>
<p>웹앱은 두 표기 모두 별칭에 없어서 못 찾았습니다. 엑셀은 <code>계</code> 글자를 제외 규칙에 넣어 계속영업 줄은 건너뛰었지만, 그다음 <code>중단영업손실</code> 줄을 잡았고 그 값이 <code>-</code>라서 값 오류가 났습니다.</p>""",
        figs=[dart_figure(d, [(n, 'ref', '당기순손실'), *[(i, 'target', '정답의 일부 ①') for i in cont], (x, 'wrong', '엑셀이 잡은 줄 (정답의 일부 ②)')], c, before=1, after=2)],
        code_html=None, why='',
        fix=None,
        fix_note=('제안 반영 코드도 <code>계속·중단</code>이 든 줄은 건너뛰므로 확인 필요로 남깁니다. 잘못된 값을 내지 않는다는 점에서는 안전합니다. '
                  '자동으로 처리하려면 범위 안의 "지배 + 계속영업", "지배 + 중단영업" 줄을 찾아 더하는 규칙을 추가하면 됩니다. 이 서식은 180건 중 1건이라 합산을 자동화할지, 확인 필요로 둘지 업무 판단이 필요합니다.'),
        acc=ACC_P))

    c = by_code['B2'][0]; d = doc(c)
    cont = d.find(lambda s: '계속영업당기순' in re.sub(r'\s+', '', s))[:1]
    disc = d.find(lambda s: '중단영업당기순' in re.sub(r'\s+', '', s))[:1]
    comp_title = d.find(lambda s: '포괄손익계산서' in re.sub(r'\s+', '', s))
    ni2 = d.find(lambda s: re.sub(r'\s+', '', s).startswith('당기순이익'), comp_title[0] if comp_title else 0)[:1]
    es = K.line_of('if(k&&!res[k])res[k]=grp;')
    S.append(type_section('B2', by_code['B2'], """
<p>연결 손익계산서와 연결 포괄손익계산서를 <b>따로</b> 작성한 회사입니다. 손익계산서는 <code>계속영업당기순이익</code>과 <code>중단영업당기순손실</code>에서 끝나고, 합계인 <code>당기순이익(손실)</code>은 포괄손익계산서의 첫 줄에만 있습니다.</p>
<p>웹앱은 "손익계산서" 제목이 있는 <b>첫 묶음만</b> IS로 쓰기 때문에 포괄손익계산서의 당기순이익 줄을 보지 않습니다. 엑셀도 손익계산서 구간이 두 번째 제목에서 끝나서 찾지 못했습니다. 당기순이익을 못 찾으니 지배주주 순이익도 범위 기준을 잡을 수 없습니다.</p>""",
        figs=[dart_figure(d, [*[(i, 'target', '계속영업') for i in cont], *[(i, 'target', '중단영업') for i in disc], *[(i, 'target', '합계 = 정답 (별도 표)') for i in ni2]], c, before=1, after=1)],
        code_html=K.render([(es - 1, es)], ['if(k&&!res[k])res[k]=grp;'], 'extractStmts — 같은 종류의 두 번째 묶음은 버림'),
        why='<p><code>if(k&amp;&amp;!res[k])</code> 때문에 IS 로 판정된 두 번째 묶음(포괄손익계산서)은 버려집니다.</p>',
        fix=None,
        fix_note=('손익계산서와 포괄손익계산서가 따로 있으면 IS 묶음을 합치는 방법이 있습니다. 단, 그러면 같은 <code>당기순이익</code>이 두 표에 나와 후보가 둘이 되므로 '
                  '"후보들의 값이 같으면 하나로 본다"는 동점 해소(docs/06 R6)와 함께 넣어야 합니다. 다른 방법은 계속영업+중단영업 합산입니다.'),
        acc='당기순이익'))

    c = by_code['B3'][0]; d = doc(c); n = ln(c, '당기순이익')
    hdr = d.find(lambda s: '귀속' in s and '포괄' in s, n)[:1]
    par = d.find(lambda s: '지배' in s and '비지배' not in s, hdr[0] if hdr else n)[:1]
    nci = d.find(lambda s: '비지배' in s, par[0] if par else n)[:1]
    S.append(type_section('B3', by_code['B3'], """
<p>"당기순이익의 귀속" 없이 <b>"총포괄이익의 귀속"만</b> 적은 서식입니다. 비지배지분이 실제로 있으므로(아래 그림의 비지배주주지분 줄) 지배주주 순이익은 당기순이익과 다릅니다. 이 손익계산서만으로는 지배주주 순이익을 알 수 없고, 주석이나 자본변동표를 봐야 합니다.</p>
<p>웹앱은 확인 필요로 둡니다. <b>엑셀은 지배주주 줄을 못 찾으면 당기순이익 값을 그대로 쓰기 때문에 틀린 값을 조용히 냅니다.</b> 이번 비교에서 엑셀이 지배주주 순이익을 "찾음"으로 낸 68건 중 이 2건은 사실 틀린 값입니다.</p>""",
        figs=[dart_figure(d, [(n, 'wrong', '엑셀이 대신 쓴 값'), *[(i, 'ref', '총포괄이익의 귀속') for i in hdr], *[(i, 'ref', '총포괄 기준 지배') for i in par], *[(i, 'ref', '비지배지분 있음') for i in nci]], c, before=0, after=1)],
        code_html=None, why='',
        fix=None,
        fix_note='웹앱의 현재 동작(확인 필요)이 맞습니다. W6의 대체 규칙을 넣을 때 "손익계산서에 비지배 줄이 없을 때만" 조건을 꼭 지켜야 이 경우가 틀린 값으로 바뀌지 않습니다.',
        acc=ACC_P))

    c = by_code['B4'][0]; d = doc(c)
    nii = d.find(lambda s: '순이자손익' in s)[:1]; nn = ln(c, '당기순이익')
    nap = d.find(lambda s: re.sub(r'\s+', '', s).endswith('당기순이익'))[:1]
    mr = K.line_of("'매출액': ['매출액'")
    S.append(type_section('B4', by_code['B4'], """
<p>은행 손익계산서는 <code>순이자손익</code>·<code>순수수료손익</code>으로 시작하고 <code>매출액</code>이나 <code>영업수익</code> 줄이 없습니다. 웹앱과 엑셀 모두 매출액을 찾지 못했습니다.</p>
<p>당기순이익은 웹앱이 맞았고(<code>XI. 당기순이익</code>), 엑셀은 <code>Ⅰ. 순이자손익</code>을 당기순이익으로 잘못 잡았습니다("순이익" 글자를 모두 포함하기 때문).</p>""",
        figs=[dart_figure(d, [*[(i, 'wrong', '엑셀이 당기순이익으로 잡은 줄') for i in nii], *[(i, 'appok', '웹앱이 찾은 당기순이익') for i in nap]], c, before=1, after=1)],
        code_html=K.render([(mr, mr)], ["'매출액'"], 'AUDIT_ITEM_ALIASES — 매출액'),
        why='<p>매출액 별칭은 <code>매출액</code>·<code>수익매출액</code>·<code>영업수익</code>·<code>매출</code>이고, 은행 서식에는 이 중 어느 것도 없습니다.</p>',
        fix=None,
        fix_note='은행·보험 같은 금융업의 공시 매출액을 무엇으로 볼지(예: 이자수익 + 수수료수익 + …, 또는 영업수익 합계)는 업무 기준이 먼저 정해져야 합니다. 그 전까지는 지금처럼 확인 필요가 안전합니다.',
        acc='매출액'))

    # 참고: 원문 XML 형식 오류
    sample = next(iter(sorted(bad_xml)))
    raw_lines = (Path(args.raw) / sample).read_text(encoding='utf-8').splitlines()
    bi = next(i for i, t in enumerate(raw_lines) if re.search(r'<(?![A-Za-z/!?])', t))
    snippet = '\n'.join(raw_lines[max(0, bi - 2):bi + 3])
    pd = K.line_of('async function parseDRT(file)')
    S.append(f"""<section class="card type" id="X1"><h2><span class="code-chip">참고</span>DART 원문 XML의 형식 오류 (웹앱 파서 위험)</h2>
<div class="meta"><span>{len(bad_xml)}건 / 180건</span><span>엑셀과 무관</span><span>DRT 파일로 확인 필요</span></div>
<p>이 항목은 엑셀과의 비교 결과가 아니라 이번 작업 중에 발견한 위험입니다. DART가 공개하는 감사보고서 원문 XML 180건 중 <b>{len(bad_xml)}건</b>이 엄격한 XML 파서에서 <b>문서 전체가 거부</b>됩니다.
대부분 주석 본문에 <code>&lt;당기&gt;</code>처럼 이스케이프되지 않은 <code>&lt;</code>가 있거나 태그 짝이 맞지 않는 경우입니다.</p>
<figure class="code"><figcaption>{esc(sample)} (DART 원문 XML) 일부</figcaption><pre><span class="ln"> </span><span class="hl">{esc(snippet)}</span></pre></figure>
<p>웹앱의 <code>parseDRT</code>는 <code>DOMParser(text/xml)</code> 결과에 <code>parsererror</code>가 있으면 "DRT XML 파싱에 실패했습니다"로 멈춥니다.</p>
{K.render([(pd, pd)], ['parsererror'], 'parseDRT')}
<p class="note warn">웹앱이 실제로 받는 것은 DART XML이 아니라 회사가 편집기로 저장한 <code>.drt</code>입니다. 편집기가 쓴 <code>contents.xml</code>은 정상 XML일 가능성이 크지만 이번에는 DRT 파일이 없어 확인하지 못했습니다.
<b>실제 DRT 몇 건으로 같은 문제가 없는지 확인해 주세요.</b> 같은 문제가 있다면 재무제표 SECTION만 잘라 읽는 방식으로 피할 수 있습니다(이번 비교는 이렇게 했습니다: <code>prep_fs_xml.py</code>).</p>
</section>""")

    toc_b = ''.join(f'<li><a href="#{k}"><b>{k}</b> {esc(TYPES[k][0])}</a> — {len(by_code[k])}건</li>' for k in ['B1', 'B2', 'B3', 'B4'])
    intro = f"""<h1>3. 웹앱과 엑셀 모두 놓친 유형</h1>
<p class="lead">엑셀 2026 로직도 맞는 값을 내지 못했지만 이번 실데이터 비교로 드러난 경우입니다. 대부분 서식 자체가 드문 경우라 "자동 처리할지, 확인 필요로 둘지"를 먼저 정해야 합니다.
마지막의 <a href="#X1">참고</a> 항목은 엑셀과 관계없이 웹앱 입력 단계에서 확인이 필요한 위험입니다.</p>
<div class="card"><ul class="toc">{toc_b}<li><a href="#X1"><b>참고</b> DART 원문 XML의 형식 오류</a> — {len(bad_xml)}건</li></ul></div>"""
    (out / PAGE['B']).write_text(page('3. 웹앱·엑셀 모두 놓친 유형', PAGE['B'], intro + ''.join(S)), encoding='utf-8')

    # ── 처음 쪽 ─────────────────────────────────────────
    (out / 'index.html').write_text(page_index(cases, by_code, probs, bad_xml), encoding='utf-8')
    print(f'생성: {out}  (전체 {len(allrows)}건, 문제 {len(probs)}건, 유형 ' +
          ', '.join(f'{k} {len(v)}' for k, v in sorted(by_code.items())) + ')')


def type_section(code, cs, intro, figs, code_html=None, why='', fix=None, fix_note='', acc=None) -> str:
    title, accs = TYPES[code]
    n = len(cs); comp = len({c['company'] for c in cs})
    fixed = ''
    if acc and code.startswith('W'):
        ok = sum(1 for c in cs if c['rows'][acc].get('pat') == '찾음' and
                 (c['rows'][acc].get('pat_agree_cur') == 'True'))
        fixed = f'<span>제안 반영 시 {ok}/{n}건 해결</span>'
    parts = [f'<section class="card type" id="{code}"><h2><span class="code-chip">{code}</span>{esc(title)}</h2>',
             f'<div class="meta"><span>{n}건 · {comp}개 회사</span><span>계정: {esc(accs)}</span>{fixed}</div>',
             '<h3>무슨 일이 있었나요</h3>', intro,
             '<h3>원문은 이렇게 생겼습니다</h3>', ''.join(figs)]
    if code_html:
        parts += ['<h3>웹앱 코드에서 빠진 이유</h3>', code_html, why]
    parts += ['<h3>이렇게 고치면 됩니다</h3>' if fix else '<h3>어떻게 하면 좋을까요</h3>']
    if fix:
        parts.append(fix)
    if fix_note:
        parts.append(f'<p>{fix_note}</p>')
    parts.append(f'<details><summary>이 유형의 사례 {n}건 모두 보기</summary>{case_table(cs, acc, show_label=acc is not None)}</details></section>')
    return ''.join(parts)


def page_list(cols, allrows, probs) -> str:
    data = json.dumps({'all': allrows, 'prob': probs}, ensure_ascii=False)
    body = f"""<h1>1. 돌려본 사례 목록</h1>
<p class="lead">실제 감사보고서 {len(allrows)}건(감사보고서·연결감사보고서)의 목록입니다. "문제 사례"는 현재 웹앱이 하나 이상의 계정을 확정하지 못한 경우이고, 유형코드를 누르면 해당 설명으로 이동합니다.
같은 내용의 CSV는 <a href="data/전체_사례.csv">data/전체_사례.csv</a>, <a href="data/문제_사례.csv">data/문제_사례.csv</a>에 있습니다.</p>
<div class="card">
<div class="tabs" role="tablist"><button data-t="all" class="on">전체 사례 <b id="n-all"></b></button><button data-t="prob">문제 사례 <b id="n-prob"></b></button></div>
<div class="tools"><input id="q" type="search" placeholder="종목명, 종목코드, 접수번호, 유형코드로 검색"><select id="code"><option value="">유형 전체</option></select><span id="cnt"></span></div>
<div class="wrap"><table class="plain" id="tbl"><thead><tr>{''.join(f'<th data-i="{i}">{esc(c)}</th>' for i, c in enumerate(cols))}</tr></thead><tbody></tbody></table></div>
<p class="muted">원문XML_파싱오류 = DART가 공개한 원문 XML이 엄격한 XML 파서에서 거부되는 문서입니다(3쪽 <a href="{PAGE['B']}#X1">참고</a>). 계정 비교와는 별개입니다.</p>
</div>"""
    style = """<style>.tabs{display:flex;gap:6px;margin-bottom:12px}.tabs button{font:inherit;border:1px solid var(--line);background:var(--panel);color:var(--text);
padding:6px 14px;border-radius:8px;cursor:pointer}.tabs button.on{background:var(--accent);border-color:var(--accent);color:#fff}
.tools{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:8px}.tools input{flex:1;min-width:220px;font:inherit;padding:7px 10px;border:1px solid var(--line);
border-radius:8px;background:var(--panel);color:var(--text)}.tools select{font:inherit;padding:7px;border:1px solid var(--line);border-radius:8px;background:var(--panel);color:var(--text)}
#cnt{color:var(--muted);font-size:13px}#tbl th{cursor:pointer;white-space:nowrap}#tbl th.s-asc:after{content:" ▲"}#tbl th.s-desc:after{content:" ▼"}
#tbl td{white-space:nowrap}.cc{display:inline-block;font:600 12px ui-monospace,Consolas,monospace;background:var(--accent-soft);color:var(--accent);border-radius:4px;padding:0 5px;margin-right:3px;text-decoration:none}
.muted{color:var(--muted);font-size:13px}</style>"""
    script = f"""<script>
const D={data};const PAGE={{W:{json.dumps(PAGE['W'], ensure_ascii=False)},B:{json.dumps(PAGE['B'], ensure_ascii=False)}}};
let tab='all',sortI=null,sortDir=1;
const esc=s=>String(s).replace(/[&<>"]/g,m=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}})[m]);
document.getElementById('n-all').textContent=D.all.length;document.getElementById('n-prob').textContent=D.prob.length;
const codes=[...new Set(D.all.flatMap(r=>r[6]?r[6].split(';'):[]))].sort();
const sel=document.getElementById('code');codes.forEach(c=>{{const o=document.createElement('option');o.value=c;o.textContent=c;sel.appendChild(o);}});
function render(){{
  const q=document.getElementById('q').value.trim().toLowerCase(),c=sel.value;
  let rows=D[tab].filter(r=>(!q||r.join(' ').toLowerCase().includes(q))&&(!c||r[6].split(';').includes(c)));
  if(sortI!==null)rows=[...rows].sort((a,b)=>String(a[sortI]).localeCompare(String(b[sortI]),'ko')*sortDir);
  document.querySelector('#tbl tbody').innerHTML=rows.map(r=>'<tr>'+r.map((v,i)=>{{
    if(i===5)return '<td><a href="'+esc(v)+'" target="_blank" rel="noopener">DART ↗</a></td>';
    if(i===6)return '<td>'+(v?v.split(';').map(x=>'<a class="cc" href="'+PAGE[x[0]]+'#'+x+'">'+x+'</a>').join(''):'')+'</td>';
    return '<td>'+esc(v)+'</td>';}}).join('')+'</tr>').join('');
  document.getElementById('cnt').textContent=rows.length+'건 표시';
}}
document.querySelectorAll('.tabs button').forEach(b=>b.onclick=()=>{{tab=b.dataset.t;document.querySelectorAll('.tabs button').forEach(x=>x.classList.toggle('on',x===b));render();}});
document.getElementById('q').oninput=render;sel.onchange=render;
document.querySelectorAll('#tbl th').forEach(th=>th.onclick=()=>{{const i=+th.dataset.i;sortDir=sortI===i?-sortDir:1;sortI=i;
  document.querySelectorAll('#tbl th').forEach(x=>x.classList.remove('s-asc','s-desc'));th.classList.add(sortDir>0?'s-asc':'s-desc');render();}});
const h=location.hash.slice(1);if(h==='prob'){{document.querySelector('[data-t=prob]').click();}}else render();
</script>"""
    return page('1. 사례 목록', '1_사례목록.html', style + body, script)


def page_index(cases, by_code, probs, bad_xml) -> str:
    accs = ['자산총계', '부채총계', '자본총계', '자본금', '매출액', '영업이익', ACC_PBT, '당기순이익', ACC_P]
    rows = []
    for a in accs:
        rs = [c['rows'][a] for c in cases.values() if a in c['rows']]
        n = len(rs)
        cur = sum(r['app'] == '찾음' for r in rs); pat = sum(r['pat'] == '찾음' for r in rs); xl = sum(r['xl'] == '찾음' for r in rs)
        name = {'법인세비용차감전계속사업이익': '법인세차감전계속사업이익', ACC_P: '지배주주 순이익'}.get(a, a)
        rows.append(f'<tr><td>{esc(name)}</td><td class="num">{n}</td><td class="num">{cur}</td><td class="num"><b>{pat}</b></td><td class="num">{xl}</td></tr>')
    tl = ''.join(f'<tr><td><a href="{PAGE[k[0]]}#{k}"><span class="code-chip">{k}</span></a></td><td>{esc(TYPES[k][0])}</td><td>{esc(TYPES[k][1])}</td><td class="num">{len(by_code[k])}</td></tr>'
                 for k in TYPES)
    nsep = sum(c['kind'] == 'sep' for c in cases.values()); ncon = len(cases) - nsep
    body = f"""<h1>감사보고서 공시 검증 웹앱 — 실제 감사보고서로 본 개선 사례</h1>
<p class="lead">현재 웹앱({esc(APP_VERSION)})과 기존 엑셀 검증 파일(2026 버전)의 계정 찾기 로직을 실제 감사보고서 {len(cases)}건에 똑같이 돌려 비교했습니다.
이 자료는 웹앱이 놓친 경우를 유형별로 모아, 원문과 코드를 나란히 보면서 고칠 수 있게 정리한 것입니다.</p>

<div class="card"><h2 style="margin-top:0">읽는 순서</h2>
<ol>
<li><a href="1_사례목록.html">사례 목록</a> — 돌려본 {len(cases)}건과 문제가 있었던 {len(probs)}건. 검색·정렬이 되고, 각 건의 DART 원문으로 바로 갈 수 있습니다.</li>
<li><a href="{PAGE['W']}">웹앱만 놓친 유형</a> (W1~W6) — 엑셀은 맞게 찾았는데 웹앱이 놓친 경우. <b>먼저 고칠 것</b>은 여기에 있습니다.</li>
<li><a href="{PAGE['B']}">웹앱과 엑셀 모두 놓친 유형</a> (B1~B4) — 드문 서식이라 처리 방침을 먼저 정해야 하는 경우와, DART 원문 XML 형식 오류에 대한 참고.</li>
</ol></div>

<div class="card"><h2 style="margin-top:0">한눈에 보기 — 값까지 확정한 건수</h2>
<p>"제안 반영"은 2쪽의 참고 코드를 넣고 같은 {len(cases)}건을 다시 돌린 결과입니다. 엑셀과 다른 값이 나온 건은 모두 엑셀 쪽 한계였습니다(2·3쪽 본문 참고).</p>
<div class="wrap"><table class="plain"><tr><th>계정</th><th class="num">대상</th><th class="num">현재 웹앱</th><th class="num">제안 반영 웹앱</th><th class="num">엑셀 2026</th></tr>{''.join(rows)}</table></div>
<p class="note">현재 웹앱이 3건을 통째로 못 읽은 것은 W1, 지배주주 순이익이 크게 낮은 것은 W2·W3·W6, 법인세차감전이익은 W4 때문입니다.</p></div>

<div class="card"><h2 style="margin-top:0">유형 목록</h2>
<div class="wrap"><table class="plain"><tr><th>코드</th><th>내용</th><th>계정</th><th class="num">건수</th></tr>{tl}</table></div></div>

<div class="card"><h2 style="margin-top:0">어떻게 비교했나요</h2>
<ul>
<li><b>자료</b>: 2025~2026년에 접수된 사업보고서에 첨부된 감사보고서 {nsep}건과 연결감사보고서 {ncon}건입니다(DART 원문 XML).</li>
<li><b>웹앱</b>: <code>kosdaq.html</code>을 그대로 띄워(jsdom) 실제 함수 <code>extractStmts</code>·<code>findDrtField</code>·<code>tableColumnMeta</code>·<code>detectStatementUnit</code>을 호출했습니다. 코드는 한 줄도 바꾸지 않았습니다.</li>
<li><b>엑셀</b>: 같은 문서를 "입력시트에 붙여넣은 모양"으로 펼쳐, 엑셀 2026의 계정 찾기 규칙과 금액 추출 로직(파이썬으로 옮겨 엑셀과 3만 건 넘게 대조한 구현)을 돌렸습니다.</li>
<li><b>정답 확인</b>: 자산총계·부채총계·매출액은 DART 문서 머리의 요약값과, 지배주주 순이익은 "지배 + 비지배 = 당기순이익" 검산으로 확인했습니다.</li>
<li><b>재현</b>: <code>account_detection/tools/webapp_compare/</code>의 <code>compare_xml_batch.py</code>로 웹앱을 고친 뒤 같은 비교를 다시 돌릴 수 있습니다.</li>
</ul></div>"""
    return page('웹앱 개선 사례집', 'index.html', body)


def main():
    ap = argparse.ArgumentParser()
    for a in ('kosdaq', 'fs', 'raw', 'detail', 'meta', 'links', 'out'):
        ap.add_argument('--' + a, required=True)
    build(ap.parse_args())


if __name__ == '__main__':
    main()
