"""Extract the original DART form and the statement section for offline viewing."""

import re
from copy import deepcopy
from datetime import date

from lxml import html

from _common import ungz
from s08_label import build_table, content_kind, nsp, set_periods, table_head_text, unit_of, walk_blocks

TITLES = {"BS": "재무상태표", "IS": "손익계산서", "CI": "포괄손익계산서", "CE": "자본변동표", "CF": "현금흐름표"}
HEADINGS = {
    "재무상태표": "BS", "대차대조표": "BS", "포괄손익계산서": "CI",
    "손익계산서": "IS", "자본변동표": "CE", "현금흐름표": "CF",
}
TITLE_RE = re.compile(r"^(?:연결|별도)?(" + "|".join(HEADINGS) + r")(?=$|제\d|당기|전기|\(?단위)")
NOTES_RE = re.compile(r"(?:(?:연결|별도)?재무제표(?:에대한)?)?주석")
ATTACHED_RE = re.compile(r"\(?첨부\)?(?:연결|별도)?재무제표")
ALLOWED_TAGS = set(("body div span p h1 h2 h3 h4 h5 h6 center br hr strong b em i u s small sup sub font pre blockquote "
                    "section article table caption colgroup col thead tbody tfoot tr td th a dl dt dd ul ol li").split())
ALLOWED_ATTRS = set(("class style align valign bgcolor color face size width height border cellpadding cellspacing "
                     "colspan rowspan span nowrap char charoff").split())
DROP_CONTENT = {"script", "style", "iframe", "object", "embed", "svg", "math", "template", "noscript", "form", "head"}
ROWS = "./tr|./thead/tr|./tbody/tr|./tfoot/tr"
DATE_RE = re.compile(r"(20\d{2})(?:년|[-./])(\d{1,2})(?:월|[-./])(\d{1,2})(?:일|(?!\d))")
DART_NODE_SEPARATOR = re.compile(r"(?m)^<!-- node \d+: https://dart\.fss\.or\.kr/[^\r\n]* -->\s*")
BLOCKS = (".//table[not(ancestor::table)] | .//p[not(ancestor::table)] | "
          ".//*[self::h1 or self::h2 or self::h3 or self::h4][not(ancestor::table)]")


def clean(root):
    for node in list(root.iterdescendants()):
        if node.getparent() is None:
            continue
        if not isinstance(node.tag, str):
            node.getparent().remove(node)
        elif node.tag not in ALLOWED_TAGS:
            if node.tag in DROP_CONTENT:
                node.drop_tree()
            else:
                node.drop_tag()
        else:
            for key in list(node.attrib):
                if key not in ALLOWED_ATTRS and not key.startswith("data-review-"):
                    del node.attrib[key]


def original_document(blob):
    parts = [html.document_fromstring(part) for part in DART_NODE_SEPARATOR.split(ungz(blob)) if part.strip()]
    body = html.Element("body")
    styles = {}
    for i, part in enumerate(parts):
        source = part.find("body")
        if source is None:
            body.append(part)
            continue
        if i == 0:
            body.attrib.update(source.attrib)
        if source.text:
            if len(body):
                body[-1].tail = (body[-1].tail or "") + source.text
            else:
                body.text = (body.text or "") + source.text
        body.extend(list(source))
        for style in part.xpath("./head/style"):
            # The frame's CSP blocks style-sheet imports and other external resources.
            styles[(style.text or "").replace("<", r"\3c ")] = None
    for key in list(body.attrib):
        if key not in ALLOWED_ATTRS:
            del body.attrib[key]
    return body, "\n".join(styles)


def mark_table(table, number, nested=0):
    table.set("data-review-table", f"{number}:{nested}")
    for row_number, row in enumerate(table.xpath(ROWS)):
        row.set("data-review-row", str(row_number))


def render_body(blob):
    body, css = original_document(blob)
    for number, table in enumerate(body.xpath(".//table[not(ancestor::table)]")):
        mark_table(table, number)
    clean(body)
    return {"markup": html.tostring(body, encoding="unicode"), "css": css}


def fiscal_ends(blob):
    """Read current and comparison closing dates from the balance-sheet heading."""
    body, _ = original_document(blob)
    blocks = body.xpath(BLOCKS)
    start = next((i + 1 for i, node in enumerate(blocks) if ATTACHED_RE.fullmatch(nsp(node.text_content()))), 0)
    def dates_in(text):
        result = set()
        for values in DATE_RE.findall(text):
            try:
                result.add(date(*map(int, values)))
            except ValueError:
                pass
        return result

    for i in range(start, min(len(blocks), start + 45)):
        heading = nsp(blocks[i].text_content())
        match = TITLE_RE.match(heading)
        if match is None or HEADINGS[match[1]] != "BS":
            continue
        found = set()
        for node in blocks[i:i + 4]:
            text = nsp(node.text_content())[:360]
            other = TITLE_RE.match(text)
            if other and HEADINGS[other[1]] != "BS":
                break
            found.update(dates_in(text))
            if len(found) >= 2:
                break
        if found:
            return sorted(found, reverse=True)[:2]
    for node in blocks[:start or 60]:
        text = nsp(node.text_content())
        closing_phrase = re.search(r"현재(?:의)?(?:연결|별도)?재무상태표", text)
        if closing_phrase:
            dates = dates_in(text[max(0, closing_phrase.start() - 85):closing_phrase.start()])
            if dates:
                return sorted(dates, reverse=True)[:2]
    return []


def render_statements(blob, known, cited):
    body, css = original_document(blob)
    numbered = [node for kind, node in walk_blocks(body) if kind == "table"]
    blocks = body.xpath(BLOCKS)
    headings, notes, attached = {}, [], []
    positions = {node: i for i, node in enumerate(blocks)}
    for i, node in enumerate(blocks):
        title = nsp(node.text_content())
        if match := TITLE_RE.match(title):
            headings[i] = HEADINGS[match[1]]
        elif NOTES_RE.fullmatch(title):
            notes.append(i)
        elif ATTACHED_RE.fullmatch(title):
            attached.append(i)

    minimum = attached[0] + 1 if attached else 0
    first_heading = next((i for i in headings if i >= minimum), None)
    end_hint = next((i for i in notes if first_heading is not None and i > first_heading), len(blocks))
    tables = []
    anchors = {}
    for number, node in enumerate(numbered):
        mark_table(node, number)
        position = positions.get(node)
        if position is None or not (minimum <= position < end_hint):
            continue
        if number > 45 and end_hint == len(blocks) and number not in known:
            continue
        children = list(node.iterdescendants("table"))
        prior = next((i for i in reversed(headings) if minimum <= i <= position), None)
        def_kind, def_unit, def_scale, ccy = known.get(number, (None, None, None, None))
        for sub, table in enumerate([node, *children]):
            if sub:
                mark_table(table, number, sub)
            if table.find(".//table") is not None:
                continue
            parsed = build_table(table, number)
            if parsed.nnum < 5:
                continue
            guess = content_kind(parsed)
            heading_kind = headings[prior] if prior is not None and position - prior <= 3 else None
            kind = def_kind or guess or heading_kind
            if kind not in TITLES:
                continue
            header_rows = set_periods(parsed)
            source_cells = [cell for row in table.xpath(ROWS) for cell in row if cell.tag in ("th", "td")]
            for cell, parsed_cell in zip(source_cells, parsed.cells):
                period = parsed.periods.get(parsed_cell["c"])
                if period and parsed_cell["r"] >= header_rows:
                    cell.set("data-review-period", period)
            if prior is not None and headings[prior] in ("IS", "CI") and kind in ("IS", "CI"):
                kind = headings[prior]
            anchor = (prior if prior is not None and headings[prior] == kind
                      and position - prior <= 5 else position)
            section = f"statement-{anchor}-{kind}"
            anchors.setdefault(section, (anchor, kind))
            unit = unit_of(" ".join(table_head_text(parsed, 6)))
            if not unit:
                unit = next((parsed_unit for j in range(position, max(-1, position - 4), -1)
                             if (parsed_unit := unit_of(blocks[j].text_content()[:400]))), None)
            scale = def_scale if def_unit and ccy == "KRW" else unit[0] if unit and unit[1] == "KRW" else None
            tables.append({"key": f"{number}:{sub}", "kind": kind, "section": section,
                           "position": position, "scale": scale})

    if tables:
        start = min(anchor for anchor, _ in anchors.values())
        last = tables[-1]["position"]
        end = next((i for i in notes if i > last), min(len(blocks), last + 3))
    else:
        start = first_heading if first_heading is not None else 0
        end = min(end_hint, start + 30)
    for section, (anchor, _) in anchors.items():
        existing = blocks[anchor].get("data-review-section")
        blocks[anchor].set("data-review-section", f"{existing} {section}" if existing else section)

    selection = set(blocks[start:end])
    output = html.Element("body", **body.attrib)
    output.extend(deepcopy(node) for node in blocks[start:end] if not any(a in selection for a in node.iterancestors()))
    for number in sorted(set(cited)):
        if number >= len(numbered) or numbered[number] in selection:
            continue
        supplemental = html.Element("section", {"data-review-supplement": str(number)})
        title = html.Element("h3")
        title.text = f"검토 근거 표 {number}"
        supplemental.extend((title, deepcopy(numbered[number])))
        output.append(supplemental)
    clean(output)
    sections = [{"id": key, "kind": kind, "name": TITLES[kind]}
                for key, (anchor, kind) in sorted(anchors.items(), key=lambda entry: entry[1][0])]
    return {"markup": html.tostring(output, encoding="unicode"), "css": css, "sections": sections, "tables": tables}
