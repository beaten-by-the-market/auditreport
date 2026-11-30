"""웹앱 개발자 전달 자료(webapp_handoff/) 생성: 사례 CSV 2개 + HTML 4쪽.

    python build_handoff.py --kosdaq <kosdaq.html> --fs <재무제표 XML 폴더> --raw <원문 XML 폴더>
                            --detail <compare_xml_batch 결과.csv> --meta <filing_meta.json>
                            --links <dart_links.json> --aliases <웹앱 별칭.json> --out <출력 폴더>

- 웹앱 별칭.json: {계정: [정규화된 별칭…]} — kosdaq.html 의 getFieldAliases 결과 (유형 분류에 사용)
- 유형(W1~W18, B1~B8)은 사례마다 자동 분류한다. 분류되지 않는 사례가 있으면 멈춘다.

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
.muted{color:var(--muted);font-size:13px}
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


# ───────────────────────── 자료 읽기 ─────────────────────────
def fnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def fmt(v) -> str:
    x = fnum(v)
    return '—' if x is None else f'{int(round(x)):,}'


ACCS = ['자산총계', '부채총계', '자본총계', '자본금', '매출액', '영업이익', ACC_PBT, '당기순이익', ACC_P]
BS_ACCS = {'자산총계', '부채총계', '자본총계', '자본금'}
ACC_SHORT = {ACC_PBT: '법인세차감전이익', ACC_P: '지배주주 순이익'}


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
        cases[fn] = {'file': fn, 'rcept': rc, 'kind': kind, 'report': rep, 'stock': m.get('stock_code') or '',
                     'company': m.get('corp_name') or next(iter(by[fn].values()))['company'],
                     'period': pe[:7].replace('-', '.'), 'url': url, 'rows': by[fn], 'codes': []}
    return cases


def raw_parse_fail(raw_dir: Path, files) -> set[str]:
    bad = set()
    for fn in files:
        try:
            ET.parse(raw_dir / fn)
        except ET.ParseError:
            bad.add(fn)
    return bad


# ───────────────────────── 유형 ─────────────────────────
TYPES = collections.OrderedDict([
    ('W1', ('재무제표 제목이 표가 아니라 문단에 있음', '전 계정')),
    ('W2', ('지배주주 순이익: 같은 계정명이 두 번 나와 후보가 2개', ACC_P)),
    ('W3', ('지배주주 순이익: 별칭에 없는 표기', ACC_P)),
    ('W4', ('법인세차감전이익: 별칭에 없는 표기', ACC_PBT)),
    ('W5', ('자본금: 보통주자본금·납입자본 같은 대체 표기', '자본금')),
    ('W6', ('지배주주 순이익: 귀속 구분 자체가 없는 연결 손익계산서', ACC_P)),
    ('W7', ('재무제표가 <LIBRARY> 태그 안에 있음', '전 계정')),
    ('W8', ('한 페이지(PGBRK 사이)에 재무제표가 여러 개', '계정별')),
    ('W9', ('재무제표가 제목 없는 다음 페이지로 이어짐', '계정별')),
    ('W10', ('주석 표기 (주21)·<주석 5,18> 가 지워지지 않음', '계정별')),
    ('W11', ('번호 접두어 변형 (1)·XⅡ.·Ⅸ당기 가 지워지지 않음', '계정별')),
    ('W12', ('같은 계정이 두 번 나와 동점 (실제 값은 같음)', '계정별')),
    ('W13', ("금액이 '-'(0) 로 적혀 값 없음 처리", '계정별')),
    ('W14', ('머리글보다 본문 금액 열이 많아 금액을 못 읽음', '계정별')),
    ('W15', ("숫자 뒤 밑줄 문자 '=====' 때문에 금액을 못 읽음", '계정별')),
    ('W16', ("머리글 괄호 오타 '제 23당)기' 로 당기·전기를 거꾸로 읽음", '계정별')),
    ('W17', ('그 밖의 표기 변형 (당기연결순이익·매출액 및 지분법손익 등)', '매출액·영업이익·당기순이익')),
    ('W18', ("'과 목' 머리글이 두 칸에 걸쳐 계정명 열을 잘못 잡음", '계정별')),
    ('B1', ('지배주주 순이익이 계속영업·중단영업 두 줄로 나뉨', ACC_P)),
    ('B2', ('당기순이익 합계 줄을 찾을 수 없는 손익계산서', '당기순이익 · 지배주주 순이익')),
    ('B3', ('총포괄이익의 귀속만 있고 당기순이익의 귀속은 없음', ACC_P)),
    ('B4', ('금융업 서식 (은행·증권·보험·카드·캐피탈·금융지주·창투사)', '매출액·당기순이익 등')),
    ('B5', ("'자산총계' 줄 없이 '자산'·'부채'·'자본' 머리줄에 합계", '자산·부채·자본총계')),
    ('B6', ('재무제표 표가 셀 하나에 통째로 들어간 문서', '계정별')),
    ('B7', ("매출을 '수익' 한 단어로 표기", '매출액')),
    ('B8', ('그 밖의 비정형 서식', '계정별')),
])
FILE_LEVEL = {'W1', 'W7'}
FIN_RE = re.compile(r'금융|증권|은행|뱅크|보험|화재|해상|손해|생명|카드|캐피탈|창업투자|기술투자|인베스트|저축|리츠|자산운용|신탁')
# 엑셀이 다른 계정 줄을 잘못 잡은 것으로 보는 표기 (계정별). 이 경우 '엑셀도 놓침'(B) 으로 분류한다.
WRONG_XL = {
    '매출액': re.compile(r'순이자|이자수익|기타영업수익|보험영업수익|순수수료|대출채권'),
    '당기순이익': re.compile(r'순이자|순금융|순수수료|귀속|이자'),
    '영업이익': re.compile(r'영업총이익|총영업이익|^(?:[IVXⅠ-Ⅻ\d.\s]*)계속영업이익|신용손실'),
    '자본금': re.compile(r'적립금'),
}
NOTE_RE = re.compile(r'\s*[(<\[（［]\s*주\s*(?:석\s*)?\d[\d\s,.~\-·]*[)>\]）］]')
PFX_RE = re.compile(r'^\s*(?:[(（]\s*\d+\s*[)）]|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫIVX]+\s*[.．、:)）-]*)\s*(?=[가-힣])')
STMT_T = {'BS': ('재무상태표', '대차대조표'), 'IS': ('손익계산서',)}
ALL_T = ('재무상태표', '대차대조표', '손익계산서', '자본변동표', '현금흐름표')
TYPO_HEAD = re.compile(r'제\s*\d+\s*[당전]\s*[)）]')


def nz(s):
    return re.sub(r'\s+', '', s or '')


class Classifier:
    def __init__(self, fs: Path, aliases: dict):
        self.fs, self.al, self.docs, self.raw = fs, aliases, {}, {}

    def doc(self, fn):
        if fn not in self.docs:
            self.docs[fn] = Doc(self.fs / fn)
        return self.docs[fn]

    def score(self, raw_label, acc):
        n = app_norm(raw_label); a = self.al.get(acc, [])
        return bool(n) and (n in a or any(n == '연결' + k or n == k + '합계' for k in a))

    def file_read(self, fn):
        raw = self.raw.setdefault(fn, (self.fs / fn).read_text(encoding='utf-8'))
        if '<LIBRARY' in raw:
            return 'W7'
        d = self.doc(fn)
        if any(k == 'P' and any(t in nz(cell_text(el)) for t in ALL_T) for k, el in d.nodes):
            return 'W1'
        return 'B8'

    def group_subtype(self, fn, ln, acc):
        d = self.doc(fn); t = d.lines[ln - 1]['node']
        pg = [i for i, (k, _) in enumerate(d.nodes) if k == 'PGBRK']
        a = max([i for i in pg if i < t], default=-1); b = min([i for i in pg if i > t], default=len(d.nodes))
        page = d.nodes[a + 1:b]
        tab = nz(''.join(cell_text(el) for k, el in page if k == 'TABLE'))
        par = nz(''.join(cell_text(el) for k, el in page if k in ('P', 'TITLE')))
        found = [w for w in ALL_T if w in tab]
        if not found:
            return 'W1' if any(w in par for w in ALL_T) else 'W9'
        if self.label_span(d, t):
            return 'W18'
        return 'W8'

    @staticmethod
    def label_span(d, node):
        """표 머리글의 '과목/구분' 칸이 두 칸 이상에 걸쳐 있는가 (W18)."""
        tbl = d.nodes[node][1]
        for tr, _ in table_trs(tbl)[:4]:
            first = next((c for c in tr if c.tag in CELL_TAGS), None)
            if first is not None and re.search(r'과\s*목|구\s*분', cell_text(first)) and (first.get('COLSPAN') or '1') != '1':
                return True
        return False

    def doc_flags(self, fn):
        d = self.doc(fn)
        labels = [nz(l['label']) for l in d.lines if l['tr'] is not None]
        return {'onecell': any(len(l['label']) > 200 for l in d.lines),
                'hdr_total': ('자산' in labels and '자산총계' not in labels and '자산합계' not in labels),
                'suik': any(app_norm(l['label']) == '수익' for l in d.lines if l['tr'] is not None)}

    def both(self, r, case):
        acc = r['account']
        if FIN_RE.search(case['company']):
            return 'B4'
        f = self.doc_flags(r['file'])
        if f['onecell']:
            return 'B6'
        if acc in BS_ACCS and f['hdr_total']:
            return 'B5'
        if acc == '매출액' and f['suik']:
            return 'B7'
        if acc in ('당기순이익', ACC_P):
            return 'B2'
        return 'B8'

    def record(self, r, case) -> str | None:
        acc, a = r['account'], r['app']
        wrong_fixed = a == '찾음' and r.get('agree_cur') == 'False' and r.get('pat_agree_cur') == 'True'
        if a in ('찾음', '(웹앱 항목 없음)') and not wrong_fixed:
            return None
        if a == '재무제표 못읽음':
            return self.file_read(r['file'])
        wx = WRONG_XL.get(acc)
        xl_ok = r['xl'] == '찾음' and not (wx and r['xl_label'] and wx.search(nz(r['xl_label'])))
        if acc == ACC_P:
            ck = r.get('parent_check', '')
            if ck.startswith('줄없음'):
                return 'W6' if r['pat'] == '찾음' else 'B3'
            if ck == '엑셀 값오류':
                return 'B1'
            if ck.startswith('검산불가(당기순이익'):
                return 'B2'
            if a in ('확인필요(동점)',) or wrong_fixed:
                return 'W2'
            if ck == '불일치' and not (r['pat'] == '찾음' and r.get('pat_agree_cur') == 'True'):
                xl_ok = False      # 검산이 안 맞고 제안 반영 결과와도 다르면 엑셀 값을 믿지 않는다
        if wrong_fixed:
            ln = int(r['xl_line']); d = self.doc(r['file']); tbl = d.nodes[d.lines[ln - 1]['node']][1]
            head = ' '.join(cell_text(tr) for tr, _ in table_trs(tbl)[:3])
            return 'W16' if TYPO_HEAD.search(head) else 'W14'
        if a == '확인필요(동점)':
            return 'W12'
        if a == '값없음':
            if not r['xl_line']:
                return self.both(r, case)
            tr = self.doc(r['file']).lines[int(r['xl_line']) - 1]['tr']
            vals = [cell_text(c) for c in tr][1:] if tr is not None else []
            if any(re.search(r'[=＝_]{2,}', v) for v in vals):
                return 'W15'
            amt = [v for v in vals if v and not re.fullmatch(r'[\d,\s]{1,12}', v) or v in ('-', '–', '—')]
            if amt and all(v in ('-', '–', '—') for v in amt):
                return 'W13'
            return 'W14'
        if not xl_ok or not r['xl_label']:
            return self.both(r, case)
        lab = r['xl_label']
        if self.score(lab, acc):
            return self.group_subtype(r['file'], int(r['xl_line']), acc)
        l2 = NOTE_RE.sub('', lab)
        if self.score(l2, acc):
            return 'W10'
        if self.score(PFX_RE.sub('', l2), acc):
            return 'W11'
        return {ACC_PBT: 'W4', '자본금': 'W5', ACC_P: 'W3'}.get(acc, 'W17')


def classify(cases, fs: Path, aliases: dict):
    C = Classifier(fs, aliases); recs = []
    for c in cases.values():
        for acc in ACCS:
            r = c['rows'].get(acc)
            if not r:
                continue
            code = C.record(r, c)
            if code:
                r['code'] = code; recs.append((code, c, r))
        c['codes'] = sorted({code for code, cc, _ in recs if cc is c}, key=list(TYPES).index)
    return recs, C


# ───────────────────────── 사례 표 ─────────────────────────
def case_rows(items, file_level=False):
    head = ('<tr><th>종목코드</th><th>종목명</th><th>보고서</th><th>결산</th><th>계정</th><th>원문 표기</th>'
            '<th>현재 웹앱</th><th>엑셀 2026</th><th>제안 반영 웹앱</th><th>원문</th></tr>')
    rows, seen = [], set()
    for _, c, r in items:
        if file_level:
            if c['file'] in seen:
                continue
            seen.add(c['file'])
            cells = [c['stock'], c['company'], c['report'], c['period'], '전 계정', '—', '재무제표를 못 읽음',
                     '정상', '정상' if r['pat'] != '재무제표 못읽음' else '못 읽음']
            cells = [esc(x) for x in cells]
        else:
            cells = [esc(c['stock']), esc(c['company']), esc(c['report']), esc(c['period']),
                     esc(ACC_SHORT.get(r['account'], r['account'])), esc(r['xl_label'] or '—'),
                     app_text(r), xl_text(r), pat_text(r)]
        cells.append(f'<a href="{esc(c["url"])}" target="_blank" rel="noopener">DART ↗</a>')
        rows.append('<tr>' + ''.join(f'<td>{x}</td>' for x in cells) + '</tr>')
    return f'<div class="wrap"><table class="plain">{head}{"".join(rows)}</table></div>'


def variant_table(items, top=30):
    cnt = collections.Counter(re.sub(r'\s+', ' ', r['xl_label']).strip() for _, _, r in items if r['xl_label'])
    rows = ''.join(f'<tr><td>{esc(v)}</td><td><code>{esc(app_norm(v))}</code></td><td class="num">{n}</td></tr>'
                   for v, n in cnt.most_common(top))
    more = f'<p class="muted">외 {len(cnt) - top}종은 아래 사례 목록에 있습니다.</p>' if len(cnt) > top else ''
    return (f'<div class="wrap"><table class="plain"><tr><th>원문 표기</th><th>웹앱 정규화 결과 (별칭과 비교되는 글자)</th>'
            f'<th class="num">건수</th></tr>{rows}</table></div>{more}'), len(cnt)


def type_section(code, items, intro, figs, code_html=None, why='', fix=None, fix_note='') -> str:
    title, accs = TYPES[code]
    n = len(items); files = len({c['file'] for _, c, _ in items}); comp = len({c['company'] for _, c, _ in items})
    fl = code in FILE_LEVEL
    chips = [f'{files}개 문서 · {comp}개 회사' if fl else f'{n}건 (문서 {files}개 · 회사 {comp}개)', f'계정: {accs}']
    if code.startswith('W'):
        if fl:
            ok = len({c['file'] for _, c, r in items if r['pat'] != '재무제표 못읽음'})
            chips.append(f'제안 반영 시 {ok}/{files}개 문서 해결')
        else:
            ok = sum(1 for _, _, r in items if r['pat'] == '찾음' and r.get('pat_agree_cur') == 'True')
            chips.append(f'제안 반영 시 {ok}/{n}건 해결')
    else:
        ok = sum(1 for _, _, r in items if r['pat'] == '찾음')
        chips.append(f'제안 반영 코드로 확정 {ok}/{n}건 (나머지는 확인 필요)')
    parts = [f'<section class="card type" id="{code}"><h2><span class="code-chip">{code}</span>{esc(title)}</h2>',
             '<div class="meta">' + ''.join(f'<span>{esc(x)}</span>' for x in chips) + '</div>',
             '<h3>무슨 일이 있었나요</h3>', intro]
    if figs:
        parts += ['<h3>원문은 이렇게 생겼습니다</h3>', ''.join(figs)]
    if code_html:
        parts += ['<h3>웹앱 코드에서 빠진 이유</h3>', code_html, why]
    parts.append('<h3>이렇게 고치면 됩니다</h3>' if fix else '<h3>어떻게 하면 좋을까요</h3>')
    if fix:
        parts.append(fix)
    if fix_note:
        parts.append(f'<p>{fix_note}</p>')
    parts.append(f'<details><summary>이 유형의 사례 {files if fl else n}건 모두 보기</summary>{case_rows(items, fl)}</details></section>')
    return ''.join(parts)


# ───────────────────────── 쪽 만들기 ─────────────────────────
def build(args):
    out = Path(args.out); (out / 'data').mkdir(parents=True, exist_ok=True)
    fs = Path(args.fs)
    aliases = json.loads(Path(args.aliases).read_text(encoding='utf-8'))
    cases = load(args)
    recs, C = classify(cases, fs, aliases)
    K = Src(Path(args.kosdaq), f'웹앱 {APP_VERSION}')
    F = Src(HERE / 'app_run_xml.js', '제안 반영 참고 구현 app_run_xml.js')
    bad_xml = raw_parse_fail(Path(args.raw), cases.keys())
    by = collections.defaultdict(list)
    for code, c, r in recs:
        by[code].append((code, c, r))
    for v in by.values():
        v.sort(key=lambda x: (x[1]['company'], x[1]['rcept'], x[1]['kind'], ACCS.index(x[2]['account'])))
    doc = C.doc

    def ln(r):
        return int(r['xl_line']) if r.get('xl_line') else None

    def pick(code, pred=lambda c, r: True, k=1, distinct=None):
        out_, seen = [], set()
        for _, c, r in by.get(code, []):
            key = distinct(c, r) if distinct else c['file']
            if key in seen or not pred(c, r):
                continue
            seen.add(key); out_.append((c, r))
            if len(out_) >= k:
                break
        return out_

    def fig_rows(c, r, extra=(), before=1, after=1, note='', role='target', tag='정답 (웹앱은 못 찾음)'):
        foc = [(ln(r), role, tag)] + list(extra)
        return dart_figure(doc(c['file']), [f for f in foc if f[0]], c, before=before, after=after, caption_note=note)

    # ── CSV + 1쪽 ──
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

    S = []
    eS, eE = K.block('function extractStmts(xmlDoc){')
    xS, xE = F.block('function extractStmtsPatched(xmlDoc) {')
    th = F.line_of('const TITLE_HEAD'); sk1, sk2 = F.block('function stmtKey(t) {')
    fd1, fd2 = F.block('function findDrtFieldPatched(sec, f) {')
    pp1, pp2 = F.block('function findParentProfitPatched(sec) {')

    # W1
    if by['W1']:
        c, _ = pick('W1', lambda c, r: r['app'] == '재무제표 못읽음')[0] if pick('W1', lambda c, r: r['app'] == '재무제표 못읽음') else pick('W1')[0]
        d = doc(c['file'])
        p_idx = next((i for i, (k, el) in enumerate(d.nodes) if k == 'P' and any(t in nz(cell_text(el)) for t in ALL_T)), 0)
        s0 = max([i for i in range(p_idx) if d.nodes[i][0] == 'PGBRK'] or [max(0, p_idx - 1)])
        e0 = next((i for i in range(p_idx + 1, len(d.nodes)) if d.nodes[i][0] == 'TABLE' and len(table_trs(d.nodes[i][1])) > 8), min(len(d.nodes) - 1, p_idx + 3))
        mark = next(t for t in ALL_T if t in nz(cell_text(d.nodes[p_idx][1])))
        n_read = len({c['file'] for _, c, r in by['W1'] if r['app'] == '재무제표 못읽음'})
        n_part = len({c['file'] for _, c, r in by['W1']}) - n_read
        S.append(type_section('W1', by['W1'], f"""
<p>웹앱은 재무제표 SECTION 안의 표들을 <code>PGBRK</code>(페이지 나눔)로 묶은 뒤, 각 묶음의 <b>표 글자</b>에 "재무상태표"·"손익계산서" 같은 제목이 있는지 보고 어느 재무제표인지 정합니다.
그런데 이 문서들은 제목(예: <code>재 무 상 태 표</code>)이 표가 아니라 <b>문단(<code>&lt;P&gt;</code>)</b>에 있습니다. 문단 글자는 보지 않기 때문에 그 묶음이 어느 재무제표인지 모릅니다.</p>
<p>모든 재무제표 제목이 문단에 있으면 <b>"재무제표를 찾지 못했습니다"</b>로 멈추고(문서 {n_read}개), 일부만 문단에 있으면 그 재무제표의 계정만 빠집니다(문서 {n_part}개).
엑셀은 붙여넣은 모든 줄(문단 포함)에서 제목 글자를 찾기 때문에 같은 문서를 정상적으로 읽었습니다.</p>""",
            [structure_figure(d, s0, e0, c, mark, '제목이 문단에 있음')],
            K.render([(eS, eE)], ["if(c.tagName==='TABLE')cur.push(c)", 'const gt=normLabel(grp.map'], 'extractStmts — 묶음 제목을 TABLE 글자로만 판정'),
            '<p>노란 줄을 보면 묶음(<code>cur</code>)에는 <code>TABLE</code>만 들어가고, 제목 판정(<code>gt</code>)도 그 표들의 글자로만 합니다. 문단은 무시됩니다.</p>',
            F.render([(th, th), (sk1, sk2), (xS, xE)], ["if (c.tagName === 'TABLE' || c.tagName === 'P') nodes.push(c);", 'const k = stmtKey'],
                     'extractStmtsPatched — W1·W7·W8·W9 를 함께 해결'),
            '표든 문단이든 <b>"재무제표 제목으로 시작하는 노드"</b>를 만나면 새 재무제표를 시작하고, 이후의 표를 그 재무제표에 붙입니다. 이 함수 하나로 W1·W7·W8·W9가 함께 해결됩니다.'))

    # W2
    if by['W2']:
        figs = []
        for c, r in pick('W2', lambda c, r: r['app'] == '확인필요(동점)' and r['xl_line'], k=2):
            d = doc(c['file']); t = ln(r); ni = ln(c['rows']['당기순이익'])
            same = d.find(lambda s, L=nz(d.lines[t - 1]['label']): nz(s) == L, start=t)[:1]
            figs.append(fig_rows(c, r, [(ni, 'ref', '당기순이익 (범위 시작)')] + [(x, 'app', '총포괄이익의 귀속 (웹앱 후보 2)') for x in same],
                                 after=2, tag='정답: 당기순이익의 귀속'))
        a1, a2 = K.block('function auditAttributionContext(previous, label)')
        fd = K.line_of('function findDrtField(sec, f)'); c1 = K.line_of('attributionContext = auditAttributionContext', fd); c2 = K.line_of('cand.sort(', fd)
        n_tie = sum(1 for *_, r in by['W2'] if r['app'] == '확인필요(동점)'); n_wrong = len(by['W2']) - n_tie
        S.append(type_section('W2', by['W2'], f"""
<p>연결 손익계산서 아래에는 보통 "당기순이익의 귀속"과 "총포괄이익의 귀속"이 차례로 나오고, 둘 다 <code>지배기업 소유주지분</code> 같은 <b>똑같은 계정명</b>을 씁니다. 공시에 필요한 것은 앞쪽(당기순이익의 귀속)입니다.</p>
<p>웹앱은 <code>당기순이익의 귀속:</code> 같은 <b>"귀속" 머리줄</b>이 있을 때만 앞뒤를 구분합니다. 머리줄이 없으면 두 줄이 같은 점수가 되어 <b>"후보 2개 → 확인 필요"</b>가 되고({n_tie}건),
머리줄 표기가 기대와 달라 문맥이 거꾸로 잡히면 <b>총포괄 쪽 값을 그대로 확정</b>하기도 합니다({n_wrong}건, 공시와 비교하면 불일치로 나옵니다).</p>
<p>엑셀은 계정명이 아니라 <b>위치</b>로 구분합니다. "당기순이익 줄 다음부터 <code>포괄…귀속</code> 줄 전까지"에서 <code>지배</code>가 들어간 첫 줄을 씁니다. 이 유형의 엑셀 값은 모두 "지배 + 비지배 = 당기순이익" 검산을 통과했습니다.</p>""",
            figs, K.render([(a1, a2), (c1 - 1, c1 + 2), (c2, c2 + 9)], ['(귀속|배분)', 'amb = top.length > 1'], 'auditAttributionContext · findDrtField'),
            '<p>문맥(<code>attributionContext</code>)은 계정명에 <code>귀속</code>·<code>배분</code>이 있는 줄에서만 바뀝니다. 머리줄이 없으면 가산점이 0이라 두 후보가 같은 100점이 되고, 최고점 후보가 둘 이상이면 <code>ambiguous</code>입니다.</p>',
            F.render([(pp1, pp2)], ["if (n.includes('포괄') && /(귀속|배분)/.test(n)) return null;", "if (n.includes('지배') && !/(비지배|계속|중단)/.test(n))"], 'findParentProfitPatched'),
            '당기순이익 필드 위치를 기준으로 범위를 정합니다. 범위 끝은 "첫 <code>포괄</code> 줄"이 아니라 "<code>포괄</code>과 <code>귀속/배분</code>이 함께 든 줄"입니다(당기순이익 다음에 기타포괄손익이 먼저 나오는 서식이 있음). 당기순이익 줄 자체를 못 찾는 문서에서는 기존 방식(별칭 + 귀속 머리줄)으로 돌아갑니다.'))

    # W3
    if by['W3']:
        vt, nv = variant_table(by['W3'])
        figs = [fig_rows(c, r, [(ln(c['rows']['당기순이익']), 'ref', '당기순이익')])
                for c, r in pick('W3', k=3, distinct=lambda c, r: app_norm(r['xl_label']))]
        al1, al2 = K.block('const AUDIT_ITEM_ALIASES = {'); m1, m2 = K.block('function auditMatchScore(label, aliases, custom = [])')
        S.append(type_section('W3', by['W3'], f"""
<p>웹앱은 계정명을 정규화(공백·번호·괄호 제거)한 뒤 <b>별칭 목록과 글자가 완전히 같을 때만</b> 인정합니다. 지배주주 순이익의 별칭은
<code>지배기업소유주지분</code>, <code>지배기업의소유주에게귀속되는당기순이익</code>, <code>지배기업소유주지분순이익</code> 3개뿐입니다.
<code>지배기업<b>의</b> 소유주지분</code>처럼 조사 하나만 들어가도 못 찾습니다. 실제 문서에서 쓰인 표기는 <b>{nv}종</b>이었습니다.</p>
<p>엑셀은 "<code>지배</code>가 들어 있고 <code>비·계·법·차·포</code>가 없는 줄"이라는 글자 규칙과 위치 범위를 함께 써서 모두 찾았고, 검산도 통과했습니다.</p>
<h3>실제로 쓰인 표기</h3>{vt}
<p class="note">표기가 이렇게 다양해서 <b>별칭을 늘리는 방식으로는 따라갈 수 없습니다.</b> W2와 같은 위치 범위 판정을 쓰면 이 유형도 함께 해결됩니다.</p>""",
            figs, K.render([(al1, al2), (m1, m2)], ["'지배기업 소유주지분 순이익'", 'exact(aliases)', "normalized === '연결' + key"], 'AUDIT_ITEM_ALIASES · auditMatchScore'),
            '<p>점수는 완전일치(100점)와 "<code>연결</code>+별칭", "별칭+<code>합계</code>"(70점)뿐입니다. 위 표의 정규화 결과는 별칭 3개와 하나도 같지 않아 모두 0점입니다.</p>',
            F.render([(pp1, pp2)], ["if (n.includes('지배') && !/(비지배|계속|중단)/.test(n))"], 'findParentProfitPatched (W2와 같은 코드)'),
            '범위 안에서 "<code>지배</code> 포함, <code>비지배·계속·중단</code> 제외"로 판정합니다.'))

    # W4
    if by['W4']:
        vt, nv = variant_table(by['W4'])
        figs = [fig_rows(c, r) for c, r in pick('W4', k=3, distinct=lambda c, r: app_norm(r['xl_label']))]
        ali = K.line_of("'법인세비용차감전계속사업이익': [")
        pl = K.line_of("'법인세비용차감전계속사업이익':[", K.line_of('const PROFIT_LOSS_LABEL_RULES')); pl2 = K.line_of('세전손익', pl)
        x1, x2 = F.block('const EXTRA_ALIASES = {'); cr1, cr2 = F.block('const CHARSET_RULES = {')
        S.append(type_section('W4', by['W4'], f"""
<p>W3과 같은 완전일치 문제입니다. 법인세차감전이익은 별칭이 19개로 많은 편이지만, 실제로 흔한 <code>법인세차감전순이익<b>(손실)</b></code>(정규화 <code>법인세차감전순이익손실</code>),
<code>법인세비용차감전<b>당기</b>순이익</code>, <code>법인세비용차감전<b>계속영업</b>이익</code>, <code>법인세비용차감전<b>손익</b></code> 등이 없습니다. 실제 표기는 <b>{nv}종</b>이었습니다.</p>
<p>엑셀은 "<code>법인세차감전</code> 글자가 모두 들어 있으면" 인정하므로 모두 찾았습니다.</p>
<h3>실제로 쓰인 표기</h3>{vt}""",
            figs, K.render([(ali, ali + 2), (pl, pl2)], ["'법인세비용차감전순이익손실'", "법인세차감전순이익',polarity"], 'AUDIT_ITEM_ALIASES · PROFIT_LOSS_LABEL_RULES'),
            '<p>별칭은 <code>AUDIT_ITEM_ALIASES</code>와 <code>PROFIT_LOSS_LABEL_RULES</code> 라벨을 합친 것인데, 위 표의 정규화 결과 대부분이 여기에 없습니다.</p>',
            F.render([(x1, x2), (cr1, cr2)], ["'법인세차감전순이익손실'", "n.includes('법인세') && n.includes('차감') && n.includes('전')"], 'EXTRA_ALIASES · CHARSET_RULES'),
            '자주 쓰이는 표기를 별칭에 더하고, 그래도 못 찾으면 <b>글자 포함 규칙</b>(법인세·차감·전 이 모두 있는 줄, 점수 50)을 씁니다. 별칭(100점)이 있으면 글자 규칙은 쓰이지 않으므로 기존 결과를 바꾸지 않습니다. 회사 오기(<code>법인세비용차감순전이익</code>)도 이 규칙으로 잡힙니다.'))

    # W5
    if by['W5']:
        vt, nv = variant_table(by['W5'])
        figs = [fig_rows(c, r, before=2, after=1) for c, r in pick('W5', k=2, distinct=lambda c, r: app_norm(r['xl_label']))]
        vl1 = K.line_of('const found=findDrtField(f.sec,f);', K.line_of('function verifyAll(){'))
        ca = F.line_of('const CAPITAL_FALLBACK'); r1 = F.line_of("for (let i = 0; !found && f.label === '자본금'")
        S.append(type_section('W5', by['W5'], f"""
<p>자본금 줄 대신 <code>보통주자본금</code>·<code>납입자본</code>·<code>납입자본금</code>만 적은 회사가 있습니다. 웹앱의 자본금 별칭은 <code>자본금</code> 하나이고 대체계정이 없어서 못 찾습니다.</p>
<p>엑셀은 "자본금 글자 포함(잉 제외)" 규칙으로 <code>보통주자본금</code>을 잡고, 그래도 없으면 오류검증 시트의 <code>IFERROR(자본금, 납입자본)</code>으로 대체합니다.</p>
<h3>실제로 쓰인 표기</h3>{vt}""",
            figs, K.render([(K.line_of("'자본금': ['자본금']"),) * 2, (vl1 - 1, vl1 + 1)], ["'자본금'", 'const found=findDrtField(f.sec,f);'], 'AUDIT_ITEM_ALIASES · verifyAll'),
            '<p>자본금 별칭이 하나뿐이고, 못 찾으면 바로 "확인 필요"입니다. 대체계정을 시도하는 단계가 없습니다.</p>',
            F.render([(ca, ca), (r1, r1 + 3)], ['CAPITAL_FALLBACK'], 'CAPITAL_FALLBACK · runFieldPatched'),
            '자본금을 못 찾았을 때만 <code>보통주자본금</code> → <code>납입자본금·납입자본</code> 순서로 찾고 "대체계정"으로 표시합니다. 보통주와 우선주 자본금이 따로 있는 회사는 합계가 정답이므로, 이 경우는 확인 필요로 남기는 편이 안전합니다.'))

    # W6
    if by['W6']:
        c, r = pick('W6', lambda c, r: c['rows']['당기순이익'].get('xl_line'))[0]
        nf1, nf2 = F.block('function parentFromNetIncomeIfNoNci(sec) {')
        v2 = K.line_of("reason='DRT에서 대응 항목 또는 값을 자동으로 찾지 못했습니다.'")
        S.append(type_section('W6', by['W6'], f"""
<p>비지배지분이 없는 연결재무제표는 손익계산서에 "당기순이익의 귀속" 구분 자체를 적지 않는 경우가 많습니다. 이때는 <b>당기순이익 전액이 지배주주 몫</b>입니다.</p>
<p>웹앱은 지배주주 줄을 못 찾아 "확인 필요"로 둡니다. 엑셀은 지배주주 줄이 없으면 당기순이익 값을 쓰게 되어 있어(오류검증 <code>E24</code>) 이 유형에서는 결과적으로 맞았습니다.</p>
<p class="note warn">다만 엑셀의 대체는 <b>조건 없이</b> 일어납니다. 비지배지분이 실제로 있는데 귀속 표시 방식이 달라 줄을 못 찾은 경우에도 당기순이익을 써서 틀린 값을 냅니다(3쪽 <a href="{PAGE['B']}#B3">B3</a>). 웹앱에 옮길 때는 <b>손익계산서에 <code>비지배</code> 줄이 하나도 없을 때만</b> 대체해야 합니다.</p>""",
            [dart_figure(doc(c['file']), [(ln(c['rows']['당기순이익']), 'target', '당기순이익 = 지배주주 몫')], c, before=1, after=6,
                         caption_note='당기순이익 아래에 지배/비지배 귀속 줄이 없습니다')],
            K.render([(v2 - 2, v2 + 1)], ['DRT에서 대응 항목 또는 값을 자동으로 찾지 못했습니다'], 'verifyAll'),
            '<p>지배주주 줄을 못 찾으면 다른 정보 없이 "확인 필요"가 됩니다. 손익계산서에 비지배지분이 아예 없다는 사실을 활용하지 않습니다.</p>',
            F.render([(nf1, nf2)], ["includes('비지배')) return null", "via: '귀속 구분 없음 → 당기순이익'"], 'parentFromNetIncomeIfNoNci'),
            '결과에는 "귀속 구분 없음 → 당기순이익"으로 표시해 사람이 한 번 더 볼 수 있게 합니다.'))

    # W7
    if by['W7']:
        c, _ = pick('W7')[0]
        outline = []

        def walk(e, dep):
            for ch in e:
                if ch.tag in ('TR', 'TD', 'TH', 'TE', 'TU', 'THEAD', 'TBODY', 'COLGROUP', 'COL', 'SPAN', 'P') or len(outline) > 36:
                    continue
                txt = nz(''.join(ch.itertext()))[:28]
                outline.append('  ' * dep + f'<{ch.tag}>' + (f'  {txt}…' if txt and ch.tag in ('TABLE', 'TITLE') else ''))
                if ch.tag not in ('TABLE', 'TITLE'):
                    walk(ch, dep + 1)
        walk(ET.parse(fs / c['file']).getroot().find('BODY/SECTION-1'), 0)
        snippet = '\n'.join(outline)
        S.append(type_section('W7', by['W7'], """
<p>일부 문서는 재무상태표·손익계산서 등을 <code>&lt;LIBRARY&gt;</code> 태그(그 안에 <code>&lt;TABLE-GROUP&gt;</code>·<code>&lt;TITLE&gt;</code>)로 감싸서 넣습니다.
웹앱은 재무제표 SECTION의 <b>바로 아래 자식</b> 중 <code>TABLE</code>만 보기 때문에, 이 문서에서는 표를 하나도 찾지 못하고 "재무제표를 찾지 못했습니다"로 멈춥니다.</p>
<p>엑셀은 화면에 보이는 대로 붙여넣은 내용을 보므로 태그 구조와 상관없이 읽었습니다.</p>""",
            [f'<figure class="code"><figcaption>{esc(c["company"])} · {esc(c["report"])} — 원문 XML 구조 일부 (표 내용 생략) · '
             f'<a href="{esc(c["url"])}" target="_blank" rel="noopener">DART 원문 열기 ↗</a></figcaption><pre><span class="ln"> </span><span>{esc(snippet)}</span></pre></figure>'],
            K.render([(eS, eS + 12)], ['const kids=[...sec.children]', "if(c.tagName==='TABLE')cur.push(c)"], 'extractStmts'),
            '<p><code>sec.children</code>만 훑고, 그중 <code>TABLE</code>만 묶음에 넣습니다. <code>LIBRARY</code> 안의 표는 아예 보이지 않습니다.</p>',
            F.render([(xS, xE)], ["else if (['TABLE-GROUP', 'LIBRARY', 'INSERTION'].includes(c.tagName)) walk(c);", "else if (c.tagName === 'TITLE' && n !== sec)"], 'extractStmtsPatched'),
            '<code>LIBRARY</code>·<code>TABLE-GROUP</code>·<code>INSERTION</code> 안까지 내려가 표와 제목(<code>&lt;TITLE&gt;</code>)을 모읍니다.'))

    # W8 / W9
    for code, mark, intro, cap in (
        ('W8', '손익계산서', """
<p>재무상태표와 손익계산서 사이에 <code>PGBRK</code>(페이지 나눔)가 없어서 두 재무제표가 한 묶음이 된 문서입니다. 웹앱은 묶음 글자에 "재무상태표"가 있으면 그 묶음을 재무상태표로 정하고(첫 번째 조건),
같은 묶음 안의 손익계산서는 손익계산서로 쓰지 않습니다. 그래서 손익계산서 계정(매출액·영업이익·당기순이익 등)을 못 찾습니다. 반대로 같은 종류의 두 번째 묶음은 버려집니다(<code>if(k&amp;&amp;!res[k])</code>).</p>
<p>엑셀은 제목 줄이 나올 때마다 구간을 새로 시작하므로 정상적으로 찾았습니다.</p>""", '한 묶음에 재무제표가 둘'),
        ('W9', '', """
<p>재무상태표가 길어서 둘째 페이지로 넘어가고, 둘째 페이지에는 제목 없이 <code>과목 | 주석 | 제n기 …</code> 머리글부터 시작하는 문서입니다.
웹앱은 제목이 없는 묶음을 어느 재무제표에도 넣지 않기 때문에 둘째 페이지의 부채총계·자본총계(손익계산서라면 하단 계정)를 못 찾습니다. 이전 비교 문서(06 §5-1)에서 우려했던 경우가 실제로 확인됐습니다.</p>
<p>엑셀은 다음 재무제표 제목이 나올 때까지 같은 구간으로 보므로 정상적으로 찾았습니다.</p>""", '제목 없는 다음 페이지')):
        if not by[code]:
            continue
        def multi_title(c, r):          # W8 예시는 실제로 한 페이지에 제목이 둘 이상인 문서에서 고른다
            d = doc(c['file']); t = d.lines[ln(r) - 1]['node']
            pg = [i for i, (k, _) in enumerate(d.nodes) if k == 'PGBRK']
            a = max([i for i in pg if i < t], default=-1); b = min([i for i in pg if i > t], default=len(d.nodes))
            tab = nz(''.join(cell_text(el) for k, el in d.nodes[a + 1:b] if k == 'TABLE'))
            return sum(w in tab for w in ('재무상태표', '손익계산서', '자본변동표', '현금흐름표')) >= 2
        c, r = pick(code, lambda c, r: r.get('xl_line') and (code != 'W8' or multi_title(c, r)))[0]
        d = doc(c['file']); t = d.lines[ln(r) - 1]['node']
        pg = [i for i, (k, _) in enumerate(d.nodes) if k == 'PGBRK']
        a = max([i for i in pg if i < t], default=0)
        start = max(0, a - 2) if code == 'W9' else a
        S.append(type_section(code, by[code], intro,
            [structure_figure(d, start, t, c, mark, cap), fig_rows(c, r, before=1, after=1)],
            K.render([(eS + 8, eE)], ["if(k&&!res[k])res[k]=grp;", "if(gt.includes('재무상태표'))k='BS';"], 'extractStmts — 묶음 하나에 재무제표 하나'),
            '<p>묶음 하나에 재무제표 하나만 정하고, 제목이 없는 묶음은 버리며, 같은 종류가 두 번 나오면 두 번째를 버립니다.</p>',
            F.render([(xS, xE)], ["if (k) { cur = k === 'X' ? null : k;", "if (c.tagName === 'TABLE' && cur) res[cur].push(c);"], 'extractStmtsPatched'),
            '페이지 단위가 아니라 <b>제목 노드 단위</b>로 나눕니다. 제목이 없는 다음 페이지의 표는 앞 재무제표에 이어 붙이고, 손익계산서와 포괄손익계산서가 따로 있으면 둘 다 손익계산서(IS)로 합칩니다(이때 같은 계정이 두 번 나오는 문제는 W12의 동점 해소로 처리).'))

    # W10 / W11
    nr1, nr2 = K.block('function stripNoteRef(s){'); sp1, sp2 = K.block('function stripItemPrefix(s){')
    fn1, fn2 = F.block('function stripNoteRefPatched(s) {'); fp1, fp2 = F.block('function stripItemPrefixPatched(s) {')
    if by['W10']:
        vt, nv = variant_table(by['W10'])
        S.append(type_section('W10', by['W10'], f"""
<p>계정명 뒤에 주석 번호를 <code>(주21)</code>, <code>(주1,22)</code>, <code>&lt;주석 5,18&gt;</code>처럼 적은 문서입니다. 웹앱의 <code>stripNoteRef</code>는 <code>(주석 …)</code> 형태만 지우기 때문에
<code>자본금(주21)</code>은 <code>자본금주21</code>이 되어 별칭과 맞지 않습니다. 자본금·매출액·영업이익 등 모든 계정에서 생깁니다. 실제 표기는 {nv}종이었습니다.</p>
<p>엑셀은 "필요한 글자가 다 들어 있는가"로 판정하므로 뒤에 붙은 글자에 영향을 받지 않습니다.</p>
<h3>실제로 쓰인 표기</h3>{vt}""",
            [fig_rows(c, r) for c, r in pick('W10', k=2, distinct=lambda c, r: r['account'])],
            K.render([(nr1, nr2)], ['주석'], 'stripNoteRef'),
            '<p>괄호 안이 <code>주석</code>으로 시작할 때만 지웁니다. <code>주</code> 한 글자나 꺾쇠(<code>&lt;&gt;</code>)는 그대로 남습니다.</p>',
            F.render([(fn1, fn2)], ['(주21)', '(I-II)', '대손준비금'], 'stripNoteRefPatched'),
            '<code>(주21)</code>·<code>&lt;주석 5,18&gt;</code>와 함께, 실제 문서에서 본 <code>(I-II)</code> 같은 계산식, 은행의 <code>(대손준비금 반영후 조정이익 …)</code> 꼬리도 지웁니다.'))
    if by['W11']:
        vt, nv = variant_table(by['W11'])
        S.append(type_section('W11', by['W11'], f"""
<p>계정명 앞 번호가 웹앱이 예상한 형태가 아닌 문서입니다. <code>(1) 자본금</code>처럼 괄호 번호, <code>XⅡ.</code>처럼 <b>알파벳 X와 유니코드 Ⅱ를 섞은</b> 로마숫자,
<code>Ⅸ당기순이익</code>·<code>XIV 당기순이익</code>처럼 마침표가 없는 번호는 지워지지 않아 별칭과 맞지 않습니다. 실제 표기는 {nv}종이었습니다.</p>
<h3>실제로 쓰인 표기</h3>{vt}""",
            [fig_rows(c, r) for c, r in pick('W11', k=2, distinct=lambda c, r: app_norm(r['xl_label'])[:2])],
            K.render([(sp1, sp2)], ['const p='], 'stripItemPrefix'),
            '<p>번호는 "로마숫자(유니코드만 또는 알파벳만) 또는 숫자 + 마침표류" 형태만 지웁니다. 두 문자 체계를 섞거나 마침표가 없거나 괄호로 감싼 번호는 남습니다.</p>',
            F.render([(fp1, fp2)], ['(1) 자본금', 'XⅡ.'], 'stripItemPrefixPatched'),
            '괄호 번호와, 한글 앞에 붙은 로마숫자(두 문자 체계 혼용·마침표 없음 포함)를 지웁니다. 한글 계정명이 알파벳으로 시작하는 경우는 없어서 안전합니다.'))

    # W12
    if by['W12']:
        cs0 = K.line_of('cand.sort(', K.line_of('function findDrtField(sec, f)'))
        figs = []
        for c, r in pick('W12', lambda c, r: r.get('xl_line'), k=2, distinct=lambda c, r: r['account']):
            d = doc(c['file']); t = ln(r); L = app_norm(r['app_label'] or r['xl_label'])
            others = [x for x in d.find(lambda s: app_norm(s) == L) if x != t and abs(x - t) < 80][:2]
            figs.append(fig_rows(c, r, [(x, 'app', '같은 이름의 다른 줄 (후보 2)') for x in others], tag='후보 1'))
        S.append(type_section('W12', by['W12'], """
<p>같은 계정명이 한 재무제표 안에 두 번 나와 웹앱이 "후보 2개 → 확인 필요"로 둔 경우입니다. 대표적으로 다음 세 가지가 있었습니다.</p>
<ul><li><code>Ⅰ. 자본금</code>(대분류) 아래에 <code>자본금</code>(소분류)이 같은 금액으로 다시 나옴</li>
<li>손익계산서와 포괄손익계산서가 한 묶음에 있어 <code>당기순이익</code>이 두 번 나옴</li>
<li><code>Ⅰ. 영업수익</code> 아래 <code>매출액</code>이 같은 금액으로 나옴</li></ul>
<p>대부분 <b>두 줄의 금액이 같습니다.</b> 엑셀은 위에서 첫 줄을 쓰므로 같은 값을 냈습니다.</p>""",
            figs, K.render([(cs0, cs0 + 9)], ['amb = top.length > 1'], 'findDrtField'),
            '<p>최고점 후보가 둘 이상이면 금액과 상관없이 확인 필요입니다.</p>',
            F.render([(fd2 - 10, fd2)], ['const valued', 'const same'], 'findDrtFieldPatched — 동점 해소(R6)'),
            '금액을 읽은 후보만 남기고(같은 이름의 머리줄 제외), 그 후보들의 당기·전기 값이 모두 같으면 하나로 봅니다. 값이 다르면 지금처럼 확인 필요입니다.'))

    # W13 / W14 / W15 / W16
    pv1, pv2 = K.block('function pickPeriodValue(row,cols){'); fv1, fv2 = F.block('function pickValuePatched(row, cols) {')
    an1, an2 = K.block('function auditNumberText(value, decimal = false, percent = false) {')
    ts1, ts2 = F.block('function tableColumnMetaSpan(tbl) {'); ff1, ff2 = F.block('function fixFiscalOrder(cm) {'); fl = F.line_of('const FISCAL_LOOSE')
    tc = K.line_of('let currentCols=[],previousCols=[];'); fi = K.line_of('const fiscal=[...raw.matchAll')
    bc = K.line_of('const bodyCount=bodyRows.slice(0,6)')
    specs = [
        ('W13', """<p>스팩 등 매출이 없는 회사가 <code>Ⅰ. 영업수익 &nbsp; - &nbsp; -</code>처럼 0을 <code>-</code>로 적은 경우입니다. 웹앱은 <code>-</code>를 값으로 보지 않아 "값 없음 → 확인 필요"로 둡니다.
공시 초안에는 0으로 적히므로 0으로 비교하는 것이 맞습니다. 엑셀은 <code>-</code>를 0으로 처리합니다.</p>""",
         K.render([(pv1, pv2)], ["x.value!=='-'"], 'pickPeriodValue'), "<p>숫자가 없을 때의 대체 경로에서 <code>'-'</code>를 명시적으로 뺍니다.</p>",
         F.render([(fv1, fv2)], ['const dash'], 'pickValuePatched'), "숫자를 못 찾고 <code>-</code>만 있으면 0으로 읽습니다."),
        ('W14', """<p>머리글은 <code>과목 | 주석 | 제n기 | 제n-1기</code> 4칸인데 본문은 당기·전기를 각각 소계·합계 두 칸씩 6칸으로 쓴 표입니다. 웹앱은 머리글 칸으로 당기·전기 열을 정하므로
합계 열(본문 4·6번째 칸)을 당기·전기로 보지 못해 값을 놓치거나 소계 열 값을 읽습니다. 엑셀은 "금액이 실제로 들어 있는 열"로 판정합니다.</p>""",
         K.render([(bc, bc + 2), (fi - 2, fi)], ['const colCount', 'const fiscal'], 'tableColumnMeta'), '<p>본문 칸 수가 머리글보다 많으면, 남는 칸에는 머리글 글자가 없어 당기·전기 어느 쪽에도 들어가지 않습니다.</p>',
         F.render([(ts1, ts2)], ['const per'], 'tableColumnMetaSpan'), '머리글이 당기·전기 두 칸뿐인데 본문이 그보다 짝수 칸 많으면, 남는 칸을 당기·전기에 반씩 나눠 줍니다.'),
        ('W15', """<p>숫자 뒤에 합계 밑줄 표시로 <code>472,917,946,258==============</code>처럼 <code>=</code> 문자를 이어 붙인 문서입니다. 웹앱의 숫자 해석(<code>auditNumberText</code>)은 이 꼬리 때문에 숫자로 인정하지 않습니다.
엑셀은 붙여넣을 때 이런 셀이 문자로 남지만 금액 열 판정과 VALUE 변환 단계에서 다르게 처리되어 값을 얻었습니다.</p>""",
         K.render([(an1, an1 + 14)], ['return null'], 'auditNumberText'), '<p>숫자·쉼표·부호 외의 글자가 남으면 숫자로 보지 않습니다.</p>',
         F.render([(fv1, fv1 + 3)], ['[=＝_]'], 'pickValuePatched'), '금액을 고르기 전에 끝에 붙은 <code>==</code>·<code>__</code>를 지웁니다.'),
        ('W16', """<p>머리글에 <code>제 23당)기</code>·<code>제40당)기</code>처럼 <b>여는 괄호가 빠진 오타</b>가 있는 표입니다. 웹앱은 <code>제 n (…) 기</code> 형식으로 기수를 읽는데, 오타 때문에 당기 열의 기수를 못 읽고
전기 열(<code>제 22(전)기</code>)만 기수가 잡힙니다. 그러면 "기수가 있는 가장 큰 열"을 당기로 보는 대체 규칙 때문에 <b>전기 값을 당기로 읽습니다.</b> 공시 초안과 비교하면 "불일치"로 나와 원인을 찾기 어렵습니다.</p>
<p>엑셀은 금액 열의 위치(첫 번째 = 당기)로 판정하므로 맞게 읽었습니다.</p>""",
         K.render([(fi - 1, fi), (tc, tc + 10)], ['const fiscal', 'currentCols=infos.filter(x=>x.fiscal===fiscalVals[0]'], 'tableColumnMeta'),
         '<p>기수 정규식이 괄호 짝을 요구합니다. 당기 열 기수를 못 읽으면 마지막 대체 규칙이 남은 기수(전기)를 당기로 씁니다.</p>',
         F.render([(fl, fl), (ff1, ff2)], ['FISCAL_LOOSE', 'pickedOlder'], 'fixFiscalOrder'), '괄호가 빠져도 기수를 읽고, 원래 판정이 <b>더 오래된 기수 열을 당기로 골랐을 때만</b> 바로잡습니다. 정상 문서의 판정은 바꾸지 않습니다.'),
    ]
    for code, intro, kc, why, fx, note in specs:
        if by[code]:
            S.append(type_section(code, by[code], intro, [fig_rows(c, r, before=1, after=1, tag='이 줄')
                                                         for c, r in pick(code, lambda c, r: r.get('xl_line'), k=2, distinct=lambda c, r: c['company'])],
                                  kc, why, fx, note))

    # W17
    if by['W17']:
        vt, nv = variant_table(by['W17'])
        S.append(type_section('W17', by['W17'], f"""
<p>매출액·영업이익·당기순이익에서 별칭에 없는 표기를 쓴 경우입니다. <code>당기연결순이익</code>(연결이 가운데), <code>매출액 및 지분법손익</code>, <code>영업수익(매출)</code>, <code>총당기순이익</code> 등이 있었습니다. 실제 표기는 {nv}종입니다.</p>
<h3>실제로 쓰인 표기</h3>{vt}""",
            [fig_rows(c, r) for c, r in pick('W17', k=2, distinct=lambda c, r: r['account'])],
            None, '', F.render([(F.block('const EXTRA_ALIASES = {')[0], F.block('const EXTRA_ALIASES = {')[1]), (F.block('const CHARSET_RULES = {')[0], F.block('const CHARSET_RULES = {')[1])],
                               ["'당기연결순이익'", "'영업수익매출'", "'당기순이익': n =>"], 'EXTRA_ALIASES · CHARSET_RULES'),
            '자주 나온 표기를 별칭에 더하고, 당기순이익은 글자 규칙(<code>당기·연결·총</code>으로 시작하고 <code>순이익·순손실·순손익</code>이 있으며 법인세·주당·계속·중단·포괄·귀속 등이 없는 줄)을 낮은 점수로 둡니다.'))

    # W18
    if by['W18']:
        lc = K.line_of("if(tx.includes('과목')||tx.includes('구분'))labelCol=i;")
        fx1, fx2 = F.block('function fixLabelCol(cm) {')
        S.append(type_section('W18', by['W18'], """
<p>표 머리글의 <code>과 목</code> 칸이 <b>두 칸(계정명 열 + 주석 열)에 걸쳐</b>(COLSPAN=2) 있고, 주석 열에는 따로 머리글이 없는 표입니다.
웹앱은 머리글에 "과목"이 있는 <b>마지막</b> 열을 계정명 열로 정하기 때문에 주석 번호 열(<code>22,31</code> 같은 값)을 계정명으로 읽고, 그 표의 계정을 하나도 찾지 못합니다.</p>
<p>엑셀은 붙여넣은 표의 첫 열(A열)을 계정명으로 보므로 영향이 없습니다.</p>""",
            [fig_rows(c, r, before=1, after=1, tag='이 줄 (웹앱은 주석 열을 계정명으로 읽음)')
             for c, r in pick('W18', lambda c, r: r.get('xl_line'), k=2, distinct=lambda c, r: c['company'])],
            K.render([(lc - 3, lc + 1)], ["labelCol=i"], 'tableColumnMeta'),
            '<p><code>forEach</code>로 돌며 조건이 맞을 때마다 <code>labelCol</code>을 덮어쓰므로, 같은 "과목" 글자가 걸친 열 중 마지막 열이 남습니다.</p>',
            F.render([(fx1, fx2)], ['const first'], 'fixLabelCol'),
            '같은 머리글 글자가 걸친 열 중 <b>첫 열</b>을 계정명 열로 봅니다.'))

    toc_w = ''.join(f'<li><a href="#{k}"><b>{k}</b> {esc(TYPES[k][0])}</a> — {len({c["file"] for _, c, _ in by[k]}) if k in FILE_LEVEL else len(by[k])}{"개 문서" if k in FILE_LEVEL else "건"}</li>'
                    for k in TYPES if k.startswith('W') and by.get(k))
    nfile = len(cases)
    intro = f"""<h1>2. 웹앱이 놓쳤지만 엑셀은 잡아낸 유형</h1>
<p class="lead">실제 감사보고서 {nfile:,}건에서 현재 웹앱({esc(APP_VERSION)})은 값을 확정하지 못했거나 잘못 읽었지만, 엑셀 2026 로직은 맞는 값을 찾은 경우를 유형별로 나눴습니다.
유형마다 원문 모양, 웹앱 코드의 어느 부분 때문에 빠졌는지, 어떻게 고치면 되는지를 순서대로 적었습니다. 건수는 "문서 × 계정" 기준입니다.</p>
<div class="card"><ul class="toc">{toc_w}</ul>
<p>"제안 반영 웹앱"은 각 유형 끝의 참고 코드를 모두 넣고 같은 {nfile:,}건을 다시 돌린 결과입니다. 코드는 <code>account_detection/tools/webapp_compare/app_run_xml.js</code>에 있고,
원래 웹앱 함수를 그대로 쓰면서 필요한 부분만 바꿨습니다. 현재 웹앱이 맞게 찾던 계정이 제안 반영 후 틀려지는 경우(퇴행)는 0건이었습니다.</p>
<p>원문 그림의 색: <span class="badge b-target">정답 줄</span> <span class="badge b-app">웹앱이 함께 후보로 본 줄</span> <span class="badge b-ref">기준 줄</span> <span class="badge b-wrong">엑셀이 잘못 쓴 줄</span></p></div>"""
    (out / PAGE['W']).write_text(page('2. 웹앱만 놓친 유형', PAGE['W'], intro + ''.join(S)), encoding='utf-8')

    # ── 3쪽 ──
    S = []
    if by['B1']:
        c, r = by['B1'][0][1:]; d = doc(c['file']); n = ln(c['rows']['당기순이익'])
        cont = d.find(lambda s: '지배' in s and '계속영업' in s and '포괄' not in s and '비지배' not in s, n or 0)[:1]
        foc = ([(n, 'ref', '당기순이익')] if n else []) + [(i, 'target', '정답의 일부 ①') for i in cont] + ([(ln(r), 'wrong', '엑셀이 잡은 줄 (정답의 일부 ②)')] if ln(r) else [])
        S.append(type_section('B1', by['B1'], """
<p>당기순이익의 귀속을 <b>계속영업손익과 중단영업손익으로 나눠</b> 적은 서식입니다. 지배주주 몫이 두 줄로 나뉘어 있어 <b>정답은 두 줄의 합</b>입니다.
웹앱은 두 표기 모두 별칭에 없어 못 찾았고, 엑셀은 계속영업 줄은 건너뛰었지만 중단영업 줄을 잡아 값 오류가 났습니다.</p>""",
            [dart_figure(d, foc, c, before=1, after=2)] if foc else [], None, '', None,
            '제안 반영 코드도 <code>계속·중단</code> 줄은 건너뛰므로 확인 필요로 남깁니다(틀린 값을 내지 않음). 자동으로 처리하려면 범위 안의 "지배+계속영업", "지배+중단영업" 줄을 더하면 됩니다.'))
    if by['B2']:
        figs = []
        for c, r in pick('B2', k=2):
            d = doc(c['file'])
            hits = d.find(lambda s: re.search(r'계속영업.*순|중단영업.*순|당기순손익의귀속', nz(s)) is not None)[:4]
            if hits:
                figs.append(dart_figure(d, [(i, 'target', '이 줄들') for i in hits], c, before=1, after=1))
        S.append(type_section('B2', by['B2'], """
<p>손익계산서에서 <code>당기순이익</code> 합계 줄을 찾을 수 없는 서식입니다. 예를 들어 손익계산서가 <code>계속영업당기순이익</code>·<code>중단영업당기순손실</code>에서 끝나고 합계는 별도 포괄손익계산서에만 있거나,
당기순이익 금액을 <code>당기순손익의 귀속:</code> 머리줄에 적은 경우입니다. 웹앱과 엑셀 모두 당기순이익을 못 찾고, 이를 기준으로 하는 지배주주 순이익 검증도 함께 어려워집니다.</p>""",
            figs, None, '', None,
            '제안 반영 코드는 손익계산서와 포괄손익계산서를 IS로 합치므로 앞의 경우는 상당수 해결됩니다. 나머지는 계속영업+중단영업 합산 규칙을 넣을지 업무 판단이 필요합니다.'))
    if by['B3']:
        c, r = by['B3'][0][1:]; d = doc(c['file']); n = ln(c['rows']['당기순이익'])
        hdr = d.find(lambda s: '귀속' in s and '포괄' in s, n or 0)[:1]
        par = d.find(lambda s: '지배' in s and '비지배' not in s, hdr[0] if hdr else (n or 0))[:1]
        nci = d.find(lambda s: '비지배' in s, par[0] if par else (n or 0))[:1]
        foc = ([(n, 'wrong', '엑셀이 대신 쓴 값')] if n else []) + [(i, 'ref', '총포괄이익의 귀속') for i in hdr] + [(i, 'ref', '총포괄 기준 지배') for i in par] + [(i, 'ref', '비지배지분 있음') for i in nci]
        S.append(type_section('B3', by['B3'], """
<p>"당기순이익의 귀속" 없이 <b>"총포괄이익의 귀속"만</b> 적은 서식입니다. 비지배지분이 실제로 있으므로 지배주주 순이익은 당기순이익과 다르고, 손익계산서만으로는 알 수 없습니다(주석이나 자본변동표 필요).</p>
<p>웹앱은 확인 필요로 둡니다. <b>엑셀은 지배주주 줄을 못 찾으면 당기순이익 값을 그대로 쓰기 때문에 틀린 값을 조용히 냅니다.</b></p>""",
            [dart_figure(d, foc, c, before=0, after=1)] if foc else [], None, '', None,
            '웹앱의 현재 동작(확인 필요)이 맞습니다. W6의 대체 규칙은 "손익계산서에 비지배 줄이 없을 때만" 조건을 지켜야 이 경우가 틀린 값으로 바뀌지 않습니다.'))
    if by['B4']:
        comps = sorted({c['company'] for _, c, _ in by['B4']})
        figs = []
        for c, r in pick('B4', lambda c, r: r['account'] == '당기순이익' and r.get('xl_line'), k=1):
            d = doc(c['file']); nap = d.find(lambda s: nz(s).endswith('당기순이익'))[:1]
            figs.append(dart_figure(d, [(ln(r), 'wrong', '엑셀이 당기순이익으로 잡은 줄')] + [(i, 'appok', '실제 당기순이익') for i in nap], c, before=1, after=1))
        S.append(type_section('B4', by['B4'], f"""
<p>은행·증권·보험·카드·캐피탈·금융지주·창투사의 재무제표는 일반 회사와 서식이 다릅니다. 손익계산서가 <code>순이자손익</code>·<code>순수수료손익</code>·<code>보험영업수익</code>으로 시작하고 <code>매출액</code> 줄이 없으며,
엑셀은 <code>순이자손익</code>을 당기순이익으로, <code>기타영업수익</code>·<code>보험영업수익</code>을 매출액으로 잘못 잡기도 합니다. 해당 회사 {len(comps)}곳: {esc(', '.join(comps[:30]))}{' 등' if len(comps) > 30 else ''}.</p>""",
            figs, None, '', None,
            '금융업의 공시 매출액을 무엇으로 볼지(영업수익 합계, 이자수익+수수료수익 등) 업무 기준이 먼저 정해져야 합니다. 그 전까지는 확인 필요가 안전합니다. 당기순이익은 제안 반영 코드가 대부분 맞게 찾습니다.'))
    if by['B5']:
        c, r = pick('B5')[0]; d = doc(c['file'])
        heads = d.find(lambda s: nz(s) in ('자산', '부채', '자본', '부채와자본총계', '부채및자본총계'))[:4]
        S.append(type_section('B5', by['B5'], """
<p>재무상태표에 <code>자산총계</code>·<code>부채총계</code>·<code>자본총계</code> 줄이 없고, 합계 금액을 <code>자산</code>·<code>부채</code>·<code>자본</code> 머리줄에 적은 서식입니다(지주회사 등). 웹앱과 엑셀 모두 총계 계정을 못 찾습니다.</p>""",
            [dart_figure(d, [(i, 'target', '합계가 적힌 머리줄') for i in heads], c, before=0, after=1)] if heads else [], None, '', None,
            '총계 줄을 못 찾았고 <code>자산</code>·<code>부채</code>·<code>자본</code> 머리줄에 합계 열 금액이 있으면 그 값을 쓰는 대체 규칙을 둘 수 있습니다. 검증용으로 "자산 = 부채 + 자본"이 맞는지 함께 확인하면 안전합니다.'))
    if by['B6']:
        c, _ = pick('B6')[0]; d = doc(c['file'])
        big = next(l for l in d.lines if len(l['label']) > 200)
        S.append(type_section('B6', by['B6'], f"""
<p>재무제표 표 전체가 셀 하나(또는 줄 하나)에 통째로 들어간 문서입니다. 줄 구분이 없어서 웹앱과 엑셀 모두 계정을 찾을 수 없습니다. 예: <code>{esc(big['label'][:160])}…</code></p>""",
            [], None, '', None, '자동 처리 대상에서 빼고 "표 구조를 읽을 수 없음"으로 안내하는 것이 좋습니다. 회사 수가 적어 수작업 확인으로 충분합니다.'))
    if by['B7']:
        c, r = pick('B7')[0]; d = doc(c['file']); s = d.find(lambda x: app_norm(x) == '수익')[:1]
        S.append(type_section('B7', by['B7'], """
<p>K-IFRS 1115호 식으로 매출을 <code>수익</code> 한 단어로 적은 손익계산서입니다. 웹앱과 엑셀 모두 <code>수익</code>을 매출 별칭으로 갖고 있지 않습니다.</p>""",
            [dart_figure(d, [(i, 'target', '매출액') for i in s], c, before=0, after=2)] if s else [], None, '',
            F.render([(F.line_of("'매출액': ['영업수익매출'"), F.line_of("'매출액': ['영업수익매출'") + 1)], ["'수익'"], 'EXTRA_ALIASES'),
            '정규화 결과가 정확히 <code>수익</code>일 때만 매출로 봅니다(완전일치라 <code>금융수익</code>·<code>기타수익</code>과 섞이지 않음). 제안 반영 코드에 넣었습니다.'))
    if by['B8']:
        S.append(type_section('B8', by['B8'], """
<p>위 어디에도 속하지 않는 개별 서식입니다. 계정 줄 자체가 없거나(예: 법인세차감전 줄 없이 법인세비용만 있음), 재무제표가 아닌 곳에만 계정이 있는 경우 등입니다. 사례 목록에서 원문을 하나씩 확인해 주세요.</p>""",
            [], None, '', None, '건수가 적고 형태가 제각각이라 자동 처리보다 "확인 필요" 안내가 적절합니다.'))

    sample = next(iter(sorted(bad_xml)), None)
    if sample:
        raw_lines = (Path(args.raw) / sample).read_text(encoding='utf-8').splitlines()
        bi = next((i for i, t in enumerate(raw_lines) if re.search(r'<(?![A-Za-z/!?])', t)), 0)
        snippet = '\n'.join(raw_lines[max(0, bi - 2):bi + 3]); pd = K.line_of('async function parseDRT(file)')
        S.append(f"""<section class="card type" id="X1"><h2><span class="code-chip">참고</span>DART 원문 XML의 형식 오류 (웹앱 파서 위험)</h2>
<div class="meta"><span>{len(bad_xml):,}건 / {len(cases):,}건</span><span>엑셀과 무관</span><span>DRT 파일로 확인 필요</span></div>
<p>이 항목은 엑셀과의 비교가 아니라 작업 중에 발견한 위험입니다. DART가 공개하는 감사보고서 원문 XML {len(cases):,}건 중 <b>{len(bad_xml):,}건</b>이 엄격한 XML 파서에서 <b>문서 전체가 거부</b>됩니다.
대부분 주석 본문에 <code>&lt;당기&gt;</code>처럼 이스케이프되지 않은 <code>&lt;</code>가 있거나 태그 짝이 맞지 않는 경우입니다.</p>
<figure class="code"><figcaption>{esc(sample)} (DART 원문 XML) 일부</figcaption><pre><span class="ln"> </span><span class="hl">{esc(snippet)}</span></pre></figure>
<p>웹앱의 <code>parseDRT</code>는 <code>DOMParser(text/xml)</code> 결과에 <code>parsererror</code>가 있으면 "DRT XML 파싱에 실패했습니다"로 멈춥니다.</p>
{K.render([(pd, pd)], ['parsererror'], 'parseDRT')}
<p class="note warn">웹앱이 실제로 받는 것은 회사가 편집기로 저장한 <code>.drt</code>입니다. 편집기가 쓴 <code>contents.xml</code>은 정상 XML일 가능성이 크지만 이번에는 DRT 파일이 없어 확인하지 못했습니다.
<b>실제 DRT 몇 건으로 같은 문제가 없는지 확인해 주세요.</b> 같은 문제가 있다면 재무제표 SECTION만 잘라 읽는 방식으로 피할 수 있습니다(이번 비교는 이렇게 했습니다: <code>prep_fs_xml.py</code>).</p></section>""")
    toc_b = ''.join(f'<li><a href="#{k}"><b>{k}</b> {esc(TYPES[k][0])}</a> — {len(by[k])}건</li>' for k in TYPES if k.startswith('B') and by.get(k))
    intro = f"""<h1>3. 웹앱과 엑셀 모두 놓친 유형</h1>
<p class="lead">엑셀 2026 로직도 맞는 값을 내지 못했거나 틀린 값을 냈지만, 이번 실데이터 비교로 드러난 경우입니다. 대부분 드문 서식이라 "자동 처리할지, 확인 필요로 둘지"를 먼저 정해야 합니다.
마지막의 <a href="#X1">참고</a> 항목은 엑셀과 관계없이 웹앱 입력 단계에서 확인이 필요한 위험입니다.</p>
<div class="card"><ul class="toc">{toc_b}<li><a href="#X1"><b>참고</b> DART 원문 XML의 형식 오류</a> — {len(bad_xml):,}건</li></ul></div>"""
    (out / PAGE['B']).write_text(page('3. 웹앱·엑셀 모두 놓친 유형', PAGE['B'], intro + ''.join(S)), encoding='utf-8')

    (out / 'index.html').write_text(page_index(cases, by, probs, bad_xml), encoding='utf-8')
    print(f'생성: {out}  (전체 {len(allrows)}건, 문제 {len(probs)}건) ' + ', '.join(f'{k} {len(by[k])}' for k in TYPES if by.get(k)))


def page_list(cols, allrows, probs) -> str:
    data = json.dumps({'all': allrows, 'prob': probs}, ensure_ascii=False)
    body = f"""<h1>1. 돌려본 사례 목록</h1>
<p class="lead">실제 감사보고서 {len(allrows):,}건(감사보고서·연결감사보고서)의 목록입니다. "문제 사례"는 현재 웹앱이 하나 이상의 계정을 확정하지 못했거나 잘못 읽은 경우이고, 유형코드를 누르면 해당 설명으로 이동합니다.
같은 내용의 CSV는 <a href="data/전체_사례.csv">data/전체_사례.csv</a>, <a href="data/문제_사례.csv">data/문제_사례.csv</a>에 있습니다.</p>
<div class="card">
<div class="tabs" role="tablist"><button data-t="all" class="on">전체 사례 <b id="n-all"></b></button><button data-t="prob">문제 사례 <b id="n-prob"></b></button></div>
<div class="tools"><input id="q" type="search" placeholder="종목명, 종목코드, 접수번호, 유형코드로 검색"><select id="code"><option value="">유형 전체</option></select><span id="cnt"></span></div>
<div class="wrap"><table class="plain" id="tbl"><thead><tr>{''.join(f'<th data-i="{i}">{esc(c)}</th>' for i, c in enumerate(cols))}</tr></thead><tbody></tbody></table></div>
<p class="muted">원문XML_파싱오류 = DART가 공개한 원문 XML이 엄격한 XML 파서에서 거부되는 문서입니다(3쪽 <a href="{PAGE['B']}#X1">참고</a>). 계정 비교와는 별개입니다. 표시는 처음 500건까지이고, 검색하면 전체에서 찾습니다.</p>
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
let tab='all',sortI=null,sortDir=1;const LIMIT=500;
const esc=s=>String(s).replace(/[&<>"]/g,m=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}})[m]);
document.getElementById('n-all').textContent=D.all.length.toLocaleString();document.getElementById('n-prob').textContent=D.prob.length.toLocaleString();
const codes=[...new Set(D.all.flatMap(r=>r[6]?r[6].split(';'):[]))].sort((a,b)=>a[0]===b[0]?(+a.slice(1))-(+b.slice(1)):(a[0]==='W'?-1:1));
const sel=document.getElementById('code');codes.forEach(c=>{{const o=document.createElement('option');o.value=c;o.textContent=c;sel.appendChild(o);}});
function render(){{
  const q=document.getElementById('q').value.trim().toLowerCase(),c=sel.value;
  let rows=D[tab].filter(r=>(!q||r.join(' ').toLowerCase().includes(q))&&(!c||r[6].split(';').includes(c)));
  if(sortI!==null)rows=[...rows].sort((a,b)=>String(a[sortI]).localeCompare(String(b[sortI]),'ko')*sortDir);
  const shown=rows.slice(0,LIMIT);
  document.querySelector('#tbl tbody').innerHTML=shown.map(r=>'<tr>'+r.map((v,i)=>{{
    if(i===5)return '<td><a href="'+esc(v)+'" target="_blank" rel="noopener">DART ↗</a></td>';
    if(i===6)return '<td>'+(v?v.split(';').map(x=>'<a class="cc" href="'+PAGE[x[0]]+'#'+x+'">'+x+'</a>').join(''):'')+'</td>';
    return '<td>'+esc(v)+'</td>';}}).join('')+'</tr>').join('');
  document.getElementById('cnt').textContent=rows.length.toLocaleString()+'건'+(rows.length>LIMIT?' 중 '+LIMIT+'건 표시':' 표시');
}}
document.querySelectorAll('.tabs button').forEach(b=>b.onclick=()=>{{tab=b.dataset.t;document.querySelectorAll('.tabs button').forEach(x=>x.classList.toggle('on',x===b));render();}});
document.getElementById('q').oninput=render;sel.onchange=render;
document.querySelectorAll('#tbl th').forEach(th=>th.onclick=()=>{{const i=+th.dataset.i;sortDir=sortI===i?-sortDir:1;sortI=i;
  document.querySelectorAll('#tbl th').forEach(x=>x.classList.remove('s-asc','s-desc'));th.classList.add(sortDir>0?'s-asc':'s-desc');render();}});
const h=location.hash.slice(1);if(h==='prob'){{document.querySelector('[data-t=prob]').click();}}else render();
</script>"""
    return page('1. 사례 목록', '1_사례목록.html', style + body, script)


def page_index(cases, by, probs, bad_xml) -> str:
    rows = []
    for a in ACCS:
        rs = [c['rows'][a] for c in cases.values() if a in c['rows']]
        n = len(rs)
        cur = sum(r['app'] == '찾음' and r.get('agree_cur') != 'False' for r in rs)
        pat = sum(r['pat'] == '찾음' for r in rs); xl = sum(r['xl'] == '찾음' for r in rs)
        rows.append(f'<tr><td>{esc(ACC_SHORT.get(a, a))}</td><td class="num">{n:,}</td><td class="num">{cur:,}</td><td class="num"><b>{pat:,}</b></td><td class="num">{xl:,}</td></tr>')
    tl = ''.join(f'<tr><td><a href="{PAGE[k[0]]}#{k}"><span class="code-chip">{k}</span></a></td><td>{esc(TYPES[k][0])}</td><td>{esc(TYPES[k][1])}</td>'
                 f'<td class="num">{len(by[k]):,}</td><td class="num">{len({c["file"] for _, c, _ in by[k]}):,}</td></tr>' for k in TYPES if by.get(k))
    nsep = sum(c['kind'] == 'sep' for c in cases.values()); ncon = len(cases) - nsep
    ncomp = len({c['company'] for c in cases.values()})
    body = f"""<h1>감사보고서 공시 검증 웹앱 — 실제 감사보고서로 본 개선 사례</h1>
<p class="lead">현재 웹앱({esc(APP_VERSION)})과 기존 엑셀 검증 파일(2026 버전)의 계정 찾기 로직을, 최근 1년 상장사 사업보고서에 첨부된 실제 감사보고서 {len(cases):,}건에 똑같이 돌려 비교했습니다.
이 자료는 웹앱이 놓친 경우를 유형별로 모아, 원문과 코드를 나란히 보면서 고칠 수 있게 정리한 것입니다.</p>

<div class="card"><h2 style="margin-top:0">읽는 순서</h2>
<ol>
<li><a href="1_사례목록.html">사례 목록</a> — 돌려본 {len(cases):,}건과 문제가 있었던 {len(probs):,}건. 검색·필터·정렬이 되고, 각 건의 DART 원문으로 바로 갈 수 있습니다.</li>
<li><a href="{PAGE['W']}">웹앱만 놓친 유형</a> (W1~W18) — 엑셀은 맞게 찾았는데 웹앱이 놓치거나 잘못 읽은 경우. <b>먼저 고칠 것</b>은 여기에 있고, 유형마다 검증된 수정 코드가 있습니다.</li>
<li><a href="{PAGE['B']}">웹앱과 엑셀 모두 놓친 유형</a> (B1~B8) — 처리 방침을 먼저 정해야 하는 서식과, DART 원문 XML 형식 오류에 대한 참고.</li>
</ol></div>

<div class="card"><h2 style="margin-top:0">한눈에 보기 — 값까지 확정한 건수</h2>
<p>"현재 웹앱"은 값을 확정했고 그 값이 엑셀과 다르지 않은 건수, "제안 반영"은 2쪽의 참고 코드를 모두 넣고 같은 {len(cases):,}건을 다시 돌린 결과입니다.
제안 반영 후 엑셀과 값이 다른 건은 대부분 엑셀 쪽 오류였고(DART 요약값으로 확인), 현재 웹앱이 맞던 계정이 틀려지는 경우는 0건이었습니다.</p>
<div class="wrap"><table class="plain"><tr><th>계정</th><th class="num">대상</th><th class="num">현재 웹앱</th><th class="num">제안 반영 웹앱</th><th class="num">엑셀 2026</th></tr>{''.join(rows)}</table></div></div>

<div class="card"><h2 style="margin-top:0">유형 목록</h2>
<div class="wrap"><table class="plain"><tr><th>코드</th><th>내용</th><th>계정</th><th class="num">건수(문서×계정)</th><th class="num">문서 수</th></tr>{tl}</table></div></div>

<div class="card"><h2 style="margin-top:0">어떻게 비교했나요</h2>
<ul>
<li><b>자료</b>: 접수일 2025-12-01~2026-11-30 유가증권·코스닥 상장사 사업보고서 최종본에 첨부된 감사보고서 {nsep:,}건, 연결감사보고서 {ncon:,}건({ncomp:,}개 회사)과 그 이전 수집분. 같은 회사·결산기는 가장 최근 접수 하나만 썼습니다.
[기재정정] 최종본은 본문만 다시 제출해 감사보고서 첨부가 없으므로 이번 비교에서 빠졌습니다.</li>
<li><b>웹앱</b>: <code>kosdaq.html</code>을 그대로 띄워(jsdom) 실제 함수 <code>extractStmts</code>·<code>findDrtField</code>·<code>tableColumnMeta</code>·<code>detectStatementUnit</code>을 호출했습니다. 코드는 한 줄도 바꾸지 않았습니다.</li>
<li><b>엑셀</b>: 같은 문서를 "입력시트에 붙여넣은 모양"으로 펼쳐, 엑셀 2026의 계정 찾기 규칙과 금액 추출 로직(파이썬으로 옮겨 엑셀과 3만 건 넘게 대조한 구현)을 돌렸습니다.</li>
<li><b>정답 확인</b>: 자산총계·부채총계·매출액은 DART 문서 머리의 요약값과, 지배주주 순이익은 "지배 + 비지배 = 당기순이익" 검산으로 확인했습니다.</li>
<li><b>재현</b>: <code>account_detection/tools/webapp_compare/</code>의 <code>compare_xml_batch.py</code>로 웹앱을 고친 뒤 같은 비교를 다시 돌릴 수 있습니다.</li>
</ul></div>"""
    return page('웹앱 개선 사례집', 'index.html', body)


def main():
    ap = argparse.ArgumentParser()
    for a in ('kosdaq', 'fs', 'raw', 'detail', 'meta', 'links', 'aliases', 'out'):
        ap.add_argument('--' + a, required=True)
    build(ap.parse_args())


if __name__ == '__main__':
    main()
