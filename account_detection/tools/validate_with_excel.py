"""레퍼런스 구현 결과를 엑셀에 저장된 계산 결과(캐시값)와 셀 단위로 대조한다.

사용법:
    python account_detection/tools/validate_with_excel.py <통합문서.xlsx> [규칙.json]
    (규칙 파일을 생략하면 rules/account_rules.json — 최신 2026 버전 규칙)

대조 항목
  1) 구간 상태값      : 계산용시트 I/CG/HD... 열, 17~341행
  2) 패턴 누적카운트  : 계산용시트 각 블록의 카운트 열, 17~341행
  2-1) 플래그 열       : 계산용시트 각 블록의 플래그 열(첫 발견 줄에만 라벨), 17~341행
  2-2) 보조열(마커)    : 2026 버전 연결 GW 열 등, 17~341행
  3) 패턴 결과        : 계산용시트 11행(라벨) / 12행(위치) — 후보 블록만
  4) 계정 위치        : 오류검증 C열
  5) 당기/전기 금액   : 오류검증 N/O열
엑셀에 저장된 값은 마지막으로 엑셀에서 계산된 시점의 입력 데이터 기준이다.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "reference"))
from xlsx_reader import Workbook, col2n  # noqa: E402
from account_finder import find_accounts, load_rules  # noqa: E402
from value_extractor import extract_group_values  # noqa: E402


def grid_of(cells: dict, max_col: int = 50) -> list[list]:
    nrow = max(r for r, _ in cells)
    g = [[None] * max_col for _ in range(nrow)]
    for (r, c), cell in cells.items():
        if c <= max_col:
            g[r - 1][c - 1] = cell.value
    return g


def main(xlsx: str, rules_path: str | None = None) -> int:
    rules = load_rules(rules_path) if rules_path else load_rules()
    print(f"규칙: {rules['source']['workbook']}  ↔  통합문서: {Path(xlsx).name}")
    wb = Workbook(xlsx)
    check = wb.read_sheet("오류검증", max_row=60, max_col=16)
    cval = lambda r, c: check[(r, c)].value if (r, c) in check else None  # noqa: E731
    fails, checks = [], 0

    def expect(ok: bool, msg: str):
        nonlocal checks
        checks += 1
        if not ok:
            fails.append(msg)

    for sid, stmt in rules["statements"].items():
        grid = grid_of(wb.read_sheet(stmt["input_sheet"]))
        calc = wb.read_sheet(stmt["calc_sheet"], max_row=341)
        v = lambda r, col: calc[(r, col2n(col))].value if (r, col2n(col)) in calc else None  # noqa
        lines = [row[0] for row in grid]
        res = find_accounts(lines, rules, sid)
        first, last = 17, 16 + stmt["scan"]["last_line"]

        for s in stmt["sections"]:
            col = s["excel"]["state_col"]
            for r in range(first, last + 1):
                got = res.section_states[s["id"]][r - first] if r - first < res.lines_scanned else 0
                expect(got == (v(r, col) or 0), f"[{sid}] 구간 {s['id']} {col}{r}: {got} != {v(r, col)}")

        for p in stmt["patterns"]:
            pr = res.patterns[p["id"]]
            ccol, fcol = p["excel"]["count_col"], p["excel"]["flag_col"]
            for r in range(first, last + 1):
                got = pr.counts[r - first] if r - first < res.lines_scanned else 0
                expect(got == (v(r, ccol) or 0), f"[{sid}] {p['id']} 카운트 {ccol}{r}: {got} != {v(r, ccol)}")
            label = p["account"] if pr.enabled else ""
            for r in range(first, last + 1):
                i = r - first
                want = label if (pr.line == i + 1) else ""
                expect((v(r, fcol) or "") == want, f"[{sid}] {p['id']} 플래그 {fcol}{r}: {want!r} != {v(r, fcol)!r}")
            if not p.get("candidate", True):
                expect(v(11, fcol) is None, f"[{sid}] {p['id']} 경계 블록인데 11행에 값이 있음")
                continue
            out11, pos12 = v(11, fcol) or "", v(12, fcol)
            if pr.enabled and pr.line:
                expect(out11 == p["account"] and pos12 == pr.line,
                       f"[{sid}] {p['id']} 결과: line={pr.line} / 엑셀 {fcol}11={out11!r} {fcol}12={pos12!r}")
            else:
                expect(out11 == "", f"[{sid}] {p['id']} 미발견/비활성인데 엑셀 {fcol}11={out11!r}")

        from account_finder import find_patterns
        eng = find_patterns.last_engine
        for mk in stmt.get("markers", []):
            col, mv = mk["excel"]["col"], eng.marker(mk["id"])
            for r in range(first, last + 1):
                expect(mv[r - first] == v(r, col), f"[{sid}] 마커 {col}{r}: {mv[r - first]} != {v(r, col)}")

        for group in rules["accounts"][sid]:
            order = [a["name"] for a in group["accounts"]]
            for a in group["accounts"]:
                ar = res.accounts[a["name"]]
                excel_pos = cval(a["excel_row"], 3)
                excel_pos = excel_pos if isinstance(excel_pos, float) else None
                expect(ar.line == excel_pos,
                       f"[{sid}] 계정 {a['name']} 위치 {ar.line} != 오류검증 C{a['excel_row']}={excel_pos}")
                expect(len(ar.candidates) == (cval(a["excel_row"], 2) or 0),
                       f"[{sid}] 계정 {a['name']} 후보수 {len(ar.candidates)} != B{a['excel_row']}")
            fb = {a["name"]: a["fallback_values_from"] for a in group["accounts"] if a["fallback_values_from"]}
            gv = extract_group_values(grid, {n: res.accounts[n].line for n in order}, order,
                                      sid, group["group"], fb)
            for a in group["accounts"]:
                r = a["excel_row"]
                for got, col, label in ((gv.current[a["name"]], 14, "N"), (gv.prior[a["name"]], 15, "O")):
                    exp = cval(r, col)
                    expect(got == exp, f"[{sid}] 금액 {a['name']} {label}{r}: {got} != {exp}")

        print(f"[{sid}] 스캔 {res.lines_scanned}줄 — 계정 위치:")
        for name, ar in res.accounts.items():
            text = lines[ar.line - 1] if ar.line else "-"
            fb = f" (대체: {ar.via_fallback})" if ar.via_fallback else ""
            print(f"   {name:<16} line {str(ar.line):>4}  {text!r}{fb}")

    print(f"\n대조 {checks}건, 불일치 {len(fails)}건")
    for f in fails[:50]:
        print("  ✗", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
