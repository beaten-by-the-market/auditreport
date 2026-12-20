"""설명 자료용 원문 렌더링: 공시 본문과 첨부 감사보고서(재무제표 본문만)를 원문 서식 그대로 그리고,
매핑된 행에 번호·색을 칠한다. build_guide.py 에서 사용한다."""
import html as htmlmod
import json
import re
import sys
from copy import deepcopy
from pathlib import Path

from lxml import html

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "audit_disclosure/scripts"), str(ROOT / "audit_disclosure/review")]
from _common import connect, ungz  # noqa: E402
from documents import clean, mark_table, original_document, render_body, render_statements, ROWS  # noqa: E402

PALETTE = ["#fde68a", "#bfdbfe", "#bbf7d0", "#fbcfe8", "#ddd6fe", "#fed7aa"]
BORDER = ["#d97706", "#2563eb", "#16a34a", "#db2777", "#7c3aed", "#ea580c"]


def norm_label(text):
    t = re.sub(r"[\s\-·ㆍ•:：\[\]()（）<>]", "", text or "")
    t = re.sub(r"^(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫIVXivxl]+|\d+|[가-하])[.．、)）]", "", t)
    t = re.sub(r"주석?[\d,.~]+$", "", t)
    return t


def digits(value):
    return re.sub(r"\D", "", str(value or ""))


class Sources:
    """DB(읽기 전용)에서 공시 본문·첨부 원문과 본문 필드 위치를 읽는다."""

    def __init__(self):
        self.conn = connect()
        self.cur = self.conn.cursor()
        self.cache = {}

    def body(self, body_rno):
        key = ("body", body_rno)
        if key not in self.cache:
            self.cur.execute("SELECT html_gz FROM au_body WHERE rcept_no=%s AND status='ok'", (body_rno,))
            row = self.cur.fetchone()
            self.cache[key] = render_body(row[0]) if row else None
        return self.cache[key]

    def field_rows(self, body_rno, field_key, prefix=False):
        condition = "LEFT(field_key, CHAR_LENGTH(%s)) = %s" if prefix else "field_key = %s"
        args = (body_rno, field_key, field_key) if prefix else (body_rno, field_key)
        self.cur.execute(f"""SELECT period, value_text, tbl_seq, row_seq, item_raw FROM au_body_field
                             WHERE rcept_no=%s AND {condition} ORDER BY tbl_seq,row_seq,val_seq""", args)
        return [dict(zip(("period", "value", "table", "row", "label"), r)) for r in self.cur.fetchall()]

    def statements(self, doc_key):
        key = ("doc", doc_key)
        if key not in self.cache:
            if doc_key.startswith("prior_"):
                stem = doc_key[len("prior_"):]
                path = ROOT / "audit_disclosure/logs/review/prior" / (stem + ".html.gz")
                blob = path.read_bytes() if path.exists() else None
                known = {}
            else:
                rcp, dcm = doc_key.split("_")
                self.cur.execute("SELECT html_gz FROM au_attach_doc WHERE att_rcp_no=%s AND att_dcm_no=%s", (rcp, dcm))
                row = self.cur.fetchone()
                blob = row[0] if row else None
                self.cur.execute("SELECT tbl_seq, stmt_kind, unit_raw, unit_scale, ccy FROM lb_stmt_table WHERE att_rcp_no=%s AND att_dcm_no=%s",
                                 (rcp, dcm))
                known = {seq: (kind, raw, scale, ccy) for seq, kind, raw, scale, ccy in self.cur.fetchall()}
            self.cache[key] = render_statements(blob, known, ()) if blob else None
        return self.cache[key]

    def note_table(self, doc_key, terms):
        rcp, dcm = doc_key.split("_")
        self.cur.execute("SELECT html_gz FROM au_attach_doc WHERE att_rcp_no=%s AND att_dcm_no=%s", (rcp, dcm))
        row = self.cur.fetchone()
        if not row:
            return None
        root, css = original_document(row[0])
        terms = [norm_label(term) for term in terms]
        for table in root.xpath(".//table[not(.//table)]"):
            content = norm_label(table.text_content())
            if all(term in content for term in terms):
                fragment = html.Element("section")
                fragment.append(deepcopy(table))
                mark_table(fragment[0], 0)
                clean(fragment)
                return html.tostring(fragment, encoding="unicode"), css
        return None


def mark(root, tr, number, cells=()):
    cls = (tr.get("class") or "") + f" map-row map-{number}"
    tr.set("class", cls.strip())
    tr.set("data-map", " ".join(filter(None, (tr.get("data-map"), str(number)))))
    for td in cells:
        td.set("class", ((td.get("class") or "") + " map-cell").strip())


def mark_title(markup, text, number):
    """표 밖 문단·제목 요소 중 글자(띄어쓰기 제외)가 text와 같은 첫 요소를 number번으로 칠한다(예: '재 무 상 태 표' 제목 문단)."""
    root = html.fragment_fromstring(markup, create_parent="div")
    want = "".join(text.split())
    for el in root.iter():
        if not isinstance(el.tag, str) or el.tag in ("table", "tr", "td", "th") or el.xpath("ancestor::table"):
            continue
        if "".join(el.text_content().split()) == want and not any("".join(c.text_content().split()) == want for c in el if isinstance(c.tag, str)):
            mark(root, el, number)
            return html.tostring(root, encoding="unicode"), True
    return markup, False


def highlight_body(markup, places):
    """places: [(번호, 표, 행, 값)] — 공시 본문의 표·행을 칠한다."""
    root = html.fragment_fromstring(markup, create_parent="div")
    found = []
    for number, table, row, value in places:
        nodes = root.xpath(f'.//*[@data-review-table="{table}:0"]')
        if not nodes:
            continue
        rows = nodes[0].xpath(ROWS)
        target = next((r for r in rows if r.get("data-review-row") == str(row)), None)
        if target is None:
            continue
        cells = [td for td in target if isinstance(td.tag, str) and digits(value) and digits(td.text_content()) == digits(value)]
        mark(root, target, number, cells)
        found.append(number)
    return html.tostring(root, encoding="unicode"), found


def statement_kinds(root, tables_meta=None):
    """표마다 재무제표 종류(BS/IS/CI/CE/CF)를 정한다. 분류된 표는 그 값, 아니면 앞선 재무제표 제목을 따른다."""
    known = {t["key"]: t["kind"] for t in (tables_meta or [])}
    kinds, current = {}, None
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        section = node.get("data-review-section")
        if section:
            current = section.split()[-1].rsplit("-", 1)[-1]
        key = node.get("data-review-table")
        if key:
            kinds[key] = known.get(key) or current
    return kinds


def highlight_report(markup, places, tables_meta=None):
    """places: [(번호, 레이블, 값, 기간[, 허용 재무제표 종류])] — 해당 재무제표에서 대응 행과 열을 칠한다.
    재무상태표 계정은 재무상태표에서, 손익 계정은 손익계산서·포괄손익계산서에서만 찾고,
    처음 맞는 행에서 멈춘다(자본변동표·현금흐름표의 같은 이름 행으로 덮어쓰지 않는다)."""
    root = html.fragment_fromstring(markup, create_parent="div")
    tables = root.xpath(".//*[@data-review-table]")
    kind_of = statement_kinds(root, tables_meta)
    found = []
    for place in places:
        number, label, value, period = place[:4]
        allowed = place[4] if len(place) > 4 else None
        want, num = norm_label(label), digits(value)
        if not want:
            continue
        pool = [t for t in tables if not t.xpath(".//table") and (not allowed or kind_of.get(t.get("data-review-table")) in allowed)]
        exact, label_only, prefix = None, None, None
        for table in pool:
            for tr in table.xpath(ROWS):
                cells = [td for td in tr if isinstance(td.tag, str)]
                if not cells:
                    continue
                first = norm_label(cells[0].text_content())
                if first == want:
                    matching = [td for td in cells[1:] if num and digits(td.text_content()) == num]
                    typed = [td for td in cells[1:] if td.get("data-review-period")]
                    hit_cells = [td for td in matching if td.get("data-review-period") == period] if typed and period else matching
                    if not num or hit_cells:
                        exact = (tr, hit_cells)
                        break
                    if label_only is None:
                        label_only = (tr, [])
                elif prefix is None and not num and len(want) >= 4 and first.startswith(want):
                    prefix = (tr, [])
            if exact:
                break
        best = exact or label_only or prefix
        if best:
            mark(root, best[0], number, best[1])
            found.append(number)
    return html.tostring(root, encoding="unicode"), found


def excerpt(markup, fallback_table=None):
    """Keep the original target tables intact, including their period headers and merged cells."""
    root = html.fragment_fromstring(markup, create_parent="div")
    tables = root.xpath(".//table[not(ancestor::table)]")
    selected = [table for table in tables if table.xpath(".//*[@data-map]")]
    if not selected and fallback_table:
        found = root.xpath(".//table[@data-review-table=$key]", key=fallback_table)
        if found:
            selected = [found[0]]
    if not selected and tables:
        selected = [tables[0]]
    if not selected:
        return markup
    result = html.Element("div", {"class": "doc-excerpt"})
    seen = set()
    for table in selected:
        nearby = list(table.itersiblings(preceding=True))[:4]
        for heading in reversed(nearby):
            label = "".join(heading.text_content().split())
            if (heading.tag != "table" and heading not in seen and 0 < len(label) < 160 and
                    (heading.get("data-review-section") or heading.xpath("descendant-or-self::*[@data-map]") or re.search(r"단위[:：]|제\d+기|\d{4}년", label))):
                result.append(deepcopy(heading))
                seen.add(heading)
        copy = deepcopy(table)
        for sized in copy.xpath(".//table|.//td|.//th") + [copy]:
            sized.attrib.pop("width", None)
            current = sized.get("style", "")
            decls = (d for d in current.split(";") if not re.match(r"\s*(?:min-|max-)?width\s*:", d, re.I))
            sized.set("style", ";".join(decls))
        for group in copy.xpath("./colgroup"):
            cols = list(group.iterchildren("col"))
            widths = []
            for col in cols:
                val = col.get("width", "")
                parsed = re.match(r"\s*(\d+(?:\.\d+)?)", val)
                widths.append(float(parsed[1]) if parsed else 0)
            if widths and all(widths):
                total = sum(widths)
                for col, width in zip(cols, widths):
                    col.set("style", f"width:{100 * width / total:.4f}%")
                    col.attrib.pop("width", None)
        result.append(copy)
    return html.tostring(result, encoding="unicode")


def frame_doc(markup, css):
    style = "".join(
        f".map-{i + 1}{{background:{PALETTE[i % 6]} !important;outline:3px solid {BORDER[i % 6]};outline-offset:-2px}}"
        f".map-{i + 1}[data-active-map='{i + 1}']{{background:{PALETTE[i % 6]} !important;outline-color:{BORDER[i % 6]}}}"
        f".map-{i + 1} > td:first-child::before,.map-{i + 1}[data-active-map='{i + 1}'] > td:first-child::before"
        f"{{content:'{i + 1}';display:inline-block;min-width:18px;margin-right:6px;padding:0 4px;"
        f"border-radius:9px;background:{BORDER[i % 6]};color:#fff;font:700 11px/18px sans-serif;text-align:center}}"
        for i in range(12))
    return ("<!doctype html><html lang='ko'><head><meta charset='utf-8'>"
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><style>' +
            (css or "") +
            "body{margin:10px;font:13px/1.5 'Malgun Gothic',sans-serif;background:#fff}"
            "table{border-collapse:collapse;max-width:100%}td,th{border:1px solid #d8dee6;padding:2px 5px}"
            ".doc-excerpt table{width:100%!important;max-width:none!important;table-layout:auto!important}.doc-excerpt col{width:auto!important}"
            ".doc-excerpt td,.doc-excerpt th{font-size:12px!important;word-break:keep-all;white-space:normal!important}"
            ".doc-excerpt td:first-child,.doc-excerpt th:first-child{min-width:12em}"
            ".map-row > :first-child{font-weight:700}" + style +
            "</style></head><body>" + markup + "</body></html>")


def srcdoc(markup, css):
    return htmlmod.escape(frame_doc(markup, css), quote=True)


if __name__ == "__main__":
    print(json.dumps({"ok": True}))
