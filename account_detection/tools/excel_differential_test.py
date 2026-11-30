"""엑셀 자체를 계산기로 써서 레퍼런스 구현과 결과를 비교한다 (Windows + Excel + pywin32 필요).

사용법:
    python account_detection/tools/excel_differential_test.py <통합문서.xlsx> [규칙.json]
    (규칙 파일을 생략하면 rules/account_rules.json — 최신 2026 버전 규칙)

동작
  1) 통합문서를 임시 폴더에 복사한다(원본은 열지 않는다).
  2) tests/scenarios.py 의 가상 DART 재무제표를 입력시트1 에 써 넣고 전체 재계산한다.
     "@sheet:시트명" 시나리오는 통합문서 안의 그 시트 내용을 복사해 넣는다(없으면 건너뜀).
  3) 계산용시트의 구간열·카운트열·플래그열·마커열·11·12행, 오류검증 B·C·N·O열을 파이썬 결과와 비교한다.
  4) 저장하지 않고 닫는다.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "reference"))
sys.path.insert(0, str(HERE.parent / "tests"))
from xlsx_reader import col2n  # noqa: E402
from account_finder import find_accounts, find_patterns, load_rules  # noqa: E402
from value_extractor import extract_group_values  # noqa: E402
from scenarios import SCENARIOS  # noqa: E402

XL_ERRORS = range(-2146826300, -2146826200)   # Value2 로 읽은 #N/A, #VALUE! 등


def norm(x):
    if isinstance(x, int) and x in XL_ERRORS:
        return None
    if x == "" or x == "발견안됨":
        return None
    return x


def run(xlsx: str, rules_path: str | None = None) -> int:
    import win32com.client as win32

    rules = load_rules(rules_path) if rules_path else load_rules()
    print(f"규칙: {rules['source']['workbook']}  ↔  통합문서: {Path(xlsx).name}")
    tmp = Path(tempfile.mkdtemp()) / "copy.xlsx"
    shutil.copy(xlsx, tmp)
    xl = win32.DispatchEx("Excel.Application")
    xl.Visible = False
    xl.DisplayAlerts = False
    xl.ScreenUpdating = False
    fails, checks = [], 0
    try:
        wb = xl.Workbooks.Open(str(tmp), UpdateLinks=0)
        xl.Calculation = -4135  # 수동 계산
        sheet_names = [ws.Name for ws in wb.Worksheets]
        for name, sc in SCENARIOS.items():
            src = [v for v in sc["rows"].values() if isinstance(v, str)]
            if src and src[0].split(":", 1)[1] not in sheet_names:
                print(f"== {name}: 건너뜀 (통합문서에 {src[0]} 없음)")
                continue
            print(f"== {name}")
            for sid, rows in sc["rows"].items():
                stmt = rules["statements"][sid]
                ws = wb.Worksheets(stmt["input_sheet"])
                ws.Cells.UnMerge()                         # 2026 입력시트에는 병합 셀이 있음(복사본만 변경)
                ws.Range("A1:AX902").ClearContents()
                ws.Range("B1:H902").ClearFormats()        # 일반 서식 (로케일 무관)
                if sc["text_amounts"]:
                    ws.Range("B1:H902").NumberFormat = "@"
                if isinstance(rows, str):                  # "@sheet:복붙용"
                    srcws = wb.Worksheets(rows.split(":", 1)[1])
                    srcws.Range("A1:H902").Copy(ws.Range("A1"))
                else:
                    data = [list(r) + [None] * (8 - len(r)) for r in rows]
                    ws.Range(ws.Cells(1, 1), ws.Cells(len(data), 8)).Value2 = data
            xl.CalculateFull()
            check = wb.Worksheets("오류검증").Range("A1:P60").Value2
            for sid in sc["rows"]:
                stmt = rules["statements"][sid]
                ws = wb.Worksheets(stmt["input_sheet"])
                grid = [list(r) for r in ws.Range("A1:H902").Value2]   # 엑셀에 실제 저장된 값 사용
                res = find_accounts([r[0] for r in grid], rules, sid)
                eng = find_patterns.last_engine
                calc = wb.Worksheets(stmt["calc_sheet"])
                top = calc.Range("A11:JL12").Value2
                body = calc.Range("A17:JL341").Value2

                def expect(ok, msg):
                    nonlocal checks
                    checks += 1
                    if not ok:
                        fails.append(f"[{name}/{sid}] {msg}")

                def col(letter, as_int=True):
                    c = col2n(letter) - 1
                    return [int(norm(r[c]) or 0) if as_int else (norm(r[c]) or "") for r in body]

                for s in stmt["sections"]:
                    expect(col(s["excel"]["state_col"]) == res.section_states[s["id"]],
                           f"구간 {s['id']} 상태열 불일치")
                for mk in stmt.get("markers", []):
                    expect(col(mk["excel"]["col"]) == eng.marker(mk["id"]), f"마커 {mk['id']} 불일치")
                for p in stmt["patterns"]:
                    pr = res.patterns[p["id"]]
                    expect(col(p["excel"]["count_col"]) == pr.counts, f"{p['id']} 카운트열 불일치")
                    label = p["account"] if pr.enabled else ""
                    want = [label if pr.line == i + 1 else "" for i in range(len(body))]
                    expect(col(p["excel"]["flag_col"], as_int=False) == want, f"{p['id']} 플래그열 불일치")
                    if not p.get("candidate", True):
                        continue
                    f = col2n(p["excel"]["flag_col"]) - 1
                    out11, pos12 = norm(top[0][f]), norm(top[1][f])
                    if pr.enabled and pr.line:
                        expect(out11 == p["account"] and pos12 == pr.line,
                               f"{p['id']}: py line {pr.line} / xl {out11!r} {pos12!r}")
                    else:
                        expect(out11 is None, f"{p['id']}: py 미발견, xl {out11!r}")
                for group in rules["accounts"][sid]:
                    order = [a["name"] for a in group["accounts"]]
                    fb = {a["name"]: a["fallback_values_from"] for a in group["accounts"]
                          if a["fallback_values_from"]}
                    gv = extract_group_values(grid, {n: res.accounts[n].line for n in order},
                                              order, sid, group["group"], fb)
                    for a in group["accounts"]:
                        r = a["excel_row"] - 1
                        ar = res.accounts[a["name"]]
                        expect(ar.line == norm(check[r][2]),
                               f"{a['name']} 위치 py {ar.line} / xl {check[r][2]!r}")
                        for got, ci, lab in ((gv.current[a["name"]], 13, "당기"),
                                             (gv.prior[a["name"]], 14, "전기")):
                            expect(got == norm(check[r][ci]),
                                   f"{a['name']} {lab} py {got!r} / xl {check[r][ci]!r}")
                        text = grid[ar.line - 1][0] if ar.line else "-"
                        print(f"   {sid} {a['name']:<16} line {str(ar.line):>4} {str(text)[:22]!r:<26}"
                              f"당기 {gv.current[a['name']]!r:>16} 전기 {gv.prior[a['name']]!r:>16}"
                              f"{'  (via ' + ar.via_fallback + ')' if ar.via_fallback else ''}")
                    if group["group"] == "손익계산서":
                        n26 = norm(check[(25 if sid == "연결" else 47)][13])
                        expect(bool(n26) == gv.first_period, f"1기 판정 py {gv.first_period} / xl {n26}")
        wb.Close(SaveChanges=False)
    finally:
        xl.Quit()
        shutil.rmtree(tmp.parent, ignore_errors=True)
    print(f"\n엑셀 차등 대조 {checks}건, 불일치 {len(fails)}건")
    for f in fails[:60]:
        print("  ✗", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(run(*sys.argv[1:3]))
