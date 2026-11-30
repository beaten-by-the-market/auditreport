"""표준 라이브러리만으로 xlsx 의 셀 값/수식을 읽는 최소 리더.

openpyxl 은 이 통합문서(시트 하나가 20MB 이상)를 여는 데 수 분이 걸리므로,
필요한 시트만 스트리밍으로 읽는다. 공유수식(shared formula)은 R1C1 형태로
정규화해서 마스터 셀의 수식을 자식 셀에도 채워 준다.
"""
from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def col2n(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


def n2col(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def split_ref(ref: str) -> tuple[int, int]:
    m = re.match(r"([A-Z]+)(\d+)$", ref)
    return int(m.group(2)), col2n(m.group(1))


_REF = re.compile(r"(?<![A-Za-z_\d!])(\$?)([A-Z]{1,3})(\$?)(\d+)(?![\d(A-Za-z_])")


def to_r1c1(formula: str, row: int, col: int) -> str:
    """A1 수식을 셀 위치 기준 상대 R1C1 문자열로 변환(문자열 리터럴 내부는 건드리지 않음)."""
    out = []
    for part in re.split(r'("[^"]*")', formula):
        if part.startswith('"'):
            out.append(part)
            continue

        def rep(m):
            cabs, c, rabs, r = m.groups()
            cc, rr = col2n(c), int(r)
            cs = f"C{cc}" if cabs else f"C[{cc - col}]"
            rs = f"R{rr}" if rabs else f"R[{rr - row}]"
            return rs + cs

        out.append(_REF.sub(rep, part))
    return "".join(out)


@dataclass
class Cell:
    value: object          # 캐시된 값 (str | float | None)
    formula: str | None    # A1 수식(공유수식 자식은 None)
    r1c1: str | None       # 정규화된 R1C1 수식(공유수식 자식도 채움)


class Workbook:
    def __init__(self, path: str):
        self.zf = zipfile.ZipFile(path)
        self.shared = self._read_shared_strings()
        self.sheet_paths = self._read_sheet_paths()

    def _read_shared_strings(self) -> list[str]:
        try:
            data = self.zf.open("xl/sharedStrings.xml")
        except KeyError:
            return []
        out = []
        for _, el in ET.iterparse(data):
            if el.tag == NS + "si":
                out.append("".join(t.text or "" for t in el.iter(NS + "t")))
                el.clear()
        return out

    def _read_sheet_paths(self) -> dict[str, str]:
        wb = ET.fromstring(self.zf.read("xl/workbook.xml"))
        rels = ET.fromstring(self.zf.read("xl/_rels/workbook.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels}
        out = {}
        for s in wb.iter(NS + "sheet"):
            t = target[s.get(RNS + "id")]
            out[s.get("name")] = "xl/" + t.lstrip("/").removeprefix("xl/")
        return out

    def read_sheet(self, name: str, max_row: int | None = None,
                   max_col: int | None = None) -> dict[tuple[int, int], Cell]:
        """시트를 {(row, col): Cell} 로 읽는다. max_row 를 주면 그 행 이후는 읽지 않는다."""
        cells: dict[tuple[int, int], Cell] = {}
        masters: dict[str, tuple[int, int, str]] = {}
        pending: list[tuple[int, int, str]] = []
        f = self.zf.open(self.sheet_paths[name])
        for _, el in ET.iterparse(f):
            if el.tag == NS + "row" and max_row and int(el.get("r")) > max_row:
                break
            if el.tag != NS + "c":
                continue
            r, c = split_ref(el.get("r"))
            if max_col and c > max_col:
                el.clear()
                continue
            t = el.get("t")
            fe, ve = el.find(NS + "f"), el.find(NS + "v")
            v = ve.text if ve is not None else None
            if t == "s" and v is not None:
                v = self.shared[int(v)]
            elif t == "inlineStr":
                v = "".join(x.text or "" for x in el.iter(NS + "t"))
            elif t in (None, "n") and v is not None:
                v = float(v)
            formula = r1c1 = None
            if fe is not None:
                formula = fe.text
                if fe.get("t") == "shared":
                    si = fe.get("si")
                    if formula:
                        masters[si] = (r, c, formula)
                    else:
                        pending.append((r, c, si))
                if formula:
                    r1c1 = to_r1c1(formula, r, c)
            cells[(r, c)] = Cell(v, formula, r1c1)
            el.clear()
        for r, c, si in pending:
            if si in masters:
                mr, mc, mf = masters[si]
                cells[(r, c)].r1c1 = to_r1c1(mf, mr, mc)
        return cells
