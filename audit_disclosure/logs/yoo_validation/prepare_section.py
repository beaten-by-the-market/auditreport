"""저장된 감사보고서 HTML을 DRT 의 '재무제표' 섹션과 같은 모양의 XML로 다시 만든다.

prepare.py 는 재무제표 표 색인(lb_stmt_table)에 있는 표만 옮겨, 색인이 빠뜨린 본문 표(손익계산서 본문 등)와
중첩 표가 사라지는 문제가 있었다. 여기서는 첫 재무제표 표부터 주석 제목 직전까지의 문단·표를 원문 순서대로
모두 옮기고, 표 안의 표는 그대로 둔다. 재무제표 제목이 나오는 곳에는 쪽 나눔(PGBRK)을 넣는다.

    python audit_disclosure/logs/yoo_validation/prepare_section.py
출력: audit_disclosure/logs/yoo_validation/reports_section/{key}.json.gz  ({"xml", "dates"})
"""
import concurrent.futures
import gzip
import json
import re
import sys
from pathlib import Path

from lxml import etree, html

sys.path[:0] = ["audit_disclosure/scripts", "audit_disclosure/review"]
from _common import connect, ungz  # noqa: E402
from documents import ATTACHED_RE, HEADINGS, NOTES_RE, fiscal_ends  # noqa: E402
from s08_label import document_blocks  # noqa: E402

WORK = Path("audit_disclosure/logs/yoo_validation")
OUT = WORK / "reports_section"
TITLE = {"BS": "재무상태표", "IS": "손익계산서", "CI": "포괄손익계산서", "CE": "자본변동표", "CF": "현금흐름표"}
UNIT = {1: "원", 1000: "천원", 1000000: "백만원"}
NOTE = re.compile(r"^(?:\(?첨부\)?)?(?:연결|별도|개별)?재무제표에대한주석|^주석$|^1\.(?:일반사항|일반적사항|회사의개요|회사개요|보고기업)"
                  r"|^외부감사실시내용|^내부회계관리제도")
STATEMENT = re.compile(r"^(?:\(?첨부\)?)?(?:요약)?(?:연결|별도|개별)?(?:재무상태표|대차대조표|포괄손익계산서|손익계산서|자본변동표|현금흐름표|이익잉여금처분계산서|결손금처리계산서)")


def compact(text):
    return re.sub(r"\s+", "", text or "")


def nearest_table(node):
    return node if node.tag == "table" else next(node.iterancestors("table"), None)


def copy_table(src, parent):
    table = etree.SubElement(parent, "TABLE")
    group, current = None, None
    for tr in src.xpath("./thead/tr|./tbody/tr|./tr|./tfoot/tr"):
        tag = "THEAD" if tr.getparent().tag == "thead" else "TBODY"
        if tag != current:
            current, group = tag, etree.SubElement(table, tag)
        row = etree.SubElement(group, "TR")
        # Some insurers group net income and reserve-adjusted figures in one row with explicit line breaks.
        labels = tr.xpath("./td[1]|./th[1]")
        preserve_lines = bool(labels and labels[0].xpath(".//br") and "당기순" in labels[0].text_content()
                              and "준비금" in labels[0].text_content() and "조정" in labels[0].text_content())
        for td in tr.xpath("./td|./th"):
            cell = etree.SubElement(row, td.tag.upper())
            for name in ("colspan", "rowspan"):
                val = td.get(name)
                if val and val.isdigit() and int(val) > 1:
                    cell.set(name.upper(), val)
            inner = [t for t in td.iter("table") if nearest_table(t.getparent()) is src]
            if not inner:
                if preserve_lines and td.xpath(".//br"):
                    parts = ["\n" if isinstance(value, etree._Element) else str(value) for value in td.xpath(".//text()|.//br")]
                    cell.text = "\n".join(" ".join(line.split()) for line in "".join(parts).splitlines())
                else:
                    cell.text = " ".join(td.text_content().split())
                continue
            # 표 안의 표: 바깥 칸의 글은 그대로 두고 안쪽 표는 구조를 유지한다
            own = " ".join(" ".join(x for x in td.xpath(".//text()") if nearest_table(x.getparent()) is src).split())
            cell.text = own or None
            for t in inner:
                copy_table(t, cell)
    return table


def first_text(node):
    rows = node.xpath("./thead/tr|./tbody/tr|./tr")[:3]
    return [compact(r.text_content()) for r in rows]


def has_statement_heading(node, row_limit):
    # DART sometimes wraps a whole statement in a one-cell table. The outer
    # row then contains the full statement; the short heading is inside it.
    for table in node.iter("table"):
        if any(len(head) <= 160 and STATEMENT.match(head) for head in first_text(table)[:row_limit]):
            return True
    return False


def nested_statement_bounds(blocks):
    """Find the primary nested statements inside the explicit attachment section."""
    seq, attached, first = -1, False, None
    found_notes = False
    kinds = set()
    for kind, node in blocks:
        if kind == "text":
            label = compact(node)
            if ATTACHED_RE.fullmatch(label):
                attached = True
            elif attached and NOTES_RE.fullmatch(label):
                found_notes = True
                break
            continue
        seq += 1
        if not attached:
            continue
        if any(NOTES_RE.fullmatch(head) for head in first_text(node)):
            seq -= 1
            found_notes = True
            break
        for table in node.iterdescendants("table"):
            for head in first_text(table):
                statement = HEADINGS.get(head.removeprefix("연결").removeprefix("별도").removeprefix("개별"))
                if first is None:
                    if statement != "BS":
                        continue
                    first = seq
                if statement:
                    kinds.add("IS" if statement == "CI" else statement)
    if found_notes and first is not None and {"BS", "IS", "CF"} <= kinds:
        return first, seq
    return None


def convert(task, output=OUT):
    key, blob, tables = task
    try:
        root = html.document_fromstring(ungz(blob))
        document = etree.Element("DOCUMENT")
        section = etree.SubElement(etree.SubElement(document, "BODY"), "SECTION-1")
        etree.SubElement(section, "TITLE").text = "재무제표"
        dates = [str(d) for d in fiscal_ends(blob)]
        blocks = list(document_blocks(root))
        starts = sorted(seq for seq, spec in tables.items() if spec[0] in TITLE)
        bounds = nested_statement_bounds(blocks)
        recover_section = bounds is not None and (not starts or bounds[0] < starts[0] or bounds[1] < starts[-1])
        if not starts and not recover_section:
            return key, dates, False, "no index"
        indexed_first = starts[0] if starts else len(blocks)
        first, last = bounds if recover_section else (indexed_first, starts[-1])
        if not recover_section and tables[first][0] != "BS":
            # 색인이 앞쪽 재무제표(재무상태표 등)를 빠뜨린 경우: 앞쪽 8개 표 안의 재무제표 제목부터 시작한다
            numbered = [node for kind, node in blocks if kind == "table"]
            for s in range(max(0, first - 8), first):
                if has_statement_heading(numbered[s], 2):
                    first = s
                    break
        if recover_section:
            tables = {seq: spec for seq, spec in tables.items() if first <= seq <= last}
        seq, started, pending, last_kind, tail = -1, False, [], None, 0
        for kind, node in blocks:
            if kind == "text":
                text = " ".join(node.split())
                if started and NOTE.match(compact(text)) and seq >= last:
                    break
                if not started:
                    pending.append(text)
                    pending = pending[-4:]
                    continue
                if len(compact(text)) <= 300:
                    if STATEMENT.match(compact(text)) and len(compact(text)) <= 80:
                        etree.SubElement(section, "PGBRK")
                    etree.SubElement(section, "P").text = text
                continue
            seq += 1
            if seq < first:
                pending = []
                continue
            if recover_section and seq > last:
                break
            heads = first_text(node)
            if seq > last and (any(NOTE.match(h) for h in heads)):
                break
            if seq > last:
                tail += 1
                if tail > 12:
                    break
            spec = tables.get(seq)
            if not started:
                started = True
                for text in pending:
                    if len(compact(text)) <= 300:
                        etree.SubElement(section, "P").text = text
            heading = any(STATEMENT.match(h) and len(h) <= 160 for h in heads[:1])
            if not heading and seq < indexed_first:
                heading = has_statement_heading(node, 1)
            new_statement = (spec and spec[0] in TITLE and spec[0] != last_kind) or heading
            if new_statement and len(section) > 1 and section[-1].tag != "PGBRK" and not (section[-1].tag == "P" and STATEMENT.match(compact(section[-1].text or ""))):
                etree.SubElement(section, "PGBRK")
            if spec and spec[0] in TITLE:
                stmt, unit, ccy, title_source, _ = spec
                if spec[0] != last_kind and title_source != "table":
                    etree.SubElement(section, "P").text = TITLE[stmt]
                last_kind = stmt
                if unit and ccy != "FX":
                    etree.SubElement(section, "P").text = "(단위: " + UNIT.get(unit, "원") + ")"
            copy_table(node, section)
        xml = etree.tostring(document, encoding="unicode")
        (output / (key + ".json.gz")).write_bytes(gzip.compress(json.dumps({"xml": xml, "dates": dates}, ensure_ascii=False).encode("utf8"), compresslevel=2))
        return key, dates, "<TABLE>" in xml, None
    except Exception as exc:  # noqa: BLE001
        return key, [], False, repr(exc)[:200]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    documents = json.loads((WORK / "documents.json").read_text(encoding="utf8"))
    redo = "--redo-not-bs" in sys.argv
    keys = [k for k in documents if not k.startswith("prior_") and (redo or not (OUT / (k + ".json.gz")).exists())]
    index = {}
    with connect() as c, c.cursor() as q:
        q.execute("SELECT att_rcp_no,att_dcm_no,tbl_seq,stmt_kind,unit_scale,ccy,title_src,part_no FROM lb_stmt_table "
                  "WHERE stmt_kind IN ('BS','IS','CI','CE','CF')")
        for r, d, seq, *spec in q:
            index.setdefault(f"{r}_{d}", {})[seq] = spec
    if redo:
        keys = [k for k in keys if index.get(k) and index[k][min(s for s, v in index[k].items())][0] != "BS"]
        print("redo", len(keys), flush=True)
    errors = 0
    with concurrent.futures.ProcessPoolExecutor(max_workers=8) as pool, connect() as c, c.cursor() as q:
        for start in range(0, len(keys), 120):
            batch = [tuple(k.split("_")) for k in keys[start:start + 120]]
            q.execute("SELECT att_rcp_no,att_dcm_no,html_gz FROM au_attach_doc WHERE status='ok' AND (att_rcp_no,att_dcm_no) IN ("
                      + ",".join(["(%s,%s)"] * len(batch)) + ")", sum(batch, ()))
            tasks = [(f"{r}_{d}", blob, index.get(f"{r}_{d}", {})) for r, d, blob in q]
            for key, _, ok, err in pool.map(convert, tasks, chunksize=6):
                errors += bool(err)
            if start % 1200 == 0:
                print("converted", start + len(batch), "errors", errors, flush=True)
    # 상장 전 캐시(prior_*)는 기존 변환을 그대로 쓴다
    for k in documents:
        if k.startswith("prior_") or not (OUT / (k + ".json.gz")).exists():
            src = WORK / "reports" / (k + ".json.gz")
            if src.exists() and not (OUT / (k + ".json.gz")).exists():
                (OUT / (k + ".json.gz")).write_bytes(src.read_bytes())
    print("done", len(keys), "errors", errors, flush=True)


if __name__ == "__main__":
    main()
