"""엑셀 계산용시트(연결재무제표/개별재무제표)에서 계정 발견 규칙을 뽑아 JSON 으로 저장한다.

사용법:
    python account_detection/tools/extract_rules.py legacy_excel/200311_감사보고서검증v12.xlsx \
        account_detection/rules/account_rules.json

엑셀 수식 구조(1~17행 헤더와 17행 수식)를 읽어 규칙을 만든다. 이 스크립트가 모르는
수식 형태가 나오면 조용히 넘어가지 않고 예외를 던진다. 새 버전 통합문서에서 로직이
바뀌었는지 확인하는 용도로도 쓴다.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xlsx_reader import Workbook, n2col  # noqa: E402

CALC_SHEETS = {
    # statement id: (계산용시트, 입력시트1)
    "연결": ("연결재무제표", "(값복)drt연결"),
    "개별": ("개별재무제표", "(값복)drt개별별도"),
}
CHECK_SHEET = "오류검증"

FLAG_RE = re.compile(r'^\+?IF\(AND\(R\[-1\]C\[-1\]=0,R\[0\]C\[-1\]>0\),R16C\[0\],""\)$')
SECTION_RE = re.compile(r"COUNTIF\(R17C\[-1\]:R\[0\]C\[-1\],R16C\[-1\]\)\)?$")
WINDOW_RE = re.compile(
    r"^IF\(AND\(((?:R\[0\]C\[-?\d+\]\+?)+)>0,R\[0\]C\[(-?\d+)\]=0\),(COUNTIFS\([^()]*\)),0\)$")
COND_LABEL_RE = re.compile(r'^\+?IF\(R15C(\d+)=0,R16C\1,""\)$')
MARKER_RE = re.compile(
    r"^\+?IF\(ROW\(R\[0\]C\[0\]\)-16>=\(MIN\(((?:IFERROR\(R12C\d+,\d+\),?)+)\)\),(\d+),(\d+)\)$")
_RANGE_RE = re.compile(r"^R17C(\[-?\d+\]|\d+):R\[0\]C(\[-?\d+\]|\d+)$")


def _abs_col(token: str, col: int) -> int:
    return col + int(token[1:-1]) if token.startswith("[") else int(token)


def parse_countifs(expr: str, col: int) -> list[tuple[int, str]] | None:
    """'COUNTIFS(범위1,조건1,범위2,조건2,…)' → [(절대열번호, 조건문자열), …]. 범위는 17행~현재행."""
    m = re.fullmatch(r"COUNTIFS\((.*)\)", expr)
    if not m:
        return None
    parts = m.group(1).split(",")
    if len(parts) % 2:
        return None
    out = []
    for rng, crit in zip(parts[0::2], parts[1::2]):
        r = _RANGE_RE.match(rng)
        if not r:
            return None
        c1, c2 = _abs_col(r.group(1), col), _abs_col(r.group(2), col)
        if c1 != c2:
            raise ValueError(f"COUNTIFS 범위 열이 다름: {rng}")
        out.append((c1, crit))
    return out
SRC_RE = re.compile(r"^IFERROR\(MID\('([^']+)'!\$R\[-16\]C\[(-?\d+)\],FIND\(R16C\[0\],")


def concat_cols(r1c1: str, col: int) -> list[int]:
    """'R[0]C[-3]&R[0]C[-2]&...' 형태에서 참조 열 번호 목록을 뽑는다."""
    if not r1c1 or not re.fullmatch(r"(R\[0\]C\[-?\d+\]&?)+", r1c1):
        raise ValueError(f"예상 밖의 연결(&) 수식: {r1c1!r} (열 {n2col(col)})")
    return [col + int(x) for x in re.findall(r"C\[(-?\d+)\]", r1c1)]


def extract_statement(wb: Workbook, sid: str, sheet: str, input_sheet: str) -> dict:
    cells = wb.read_sheet(sheet, max_row=17)
    val = lambda r, c: cells[(r, c)].value if (r, c) in cells else None  # noqa: E731
    rc = lambda r, c: cells[(r, c)].r1c1 if (r, c) in cells else None   # noqa: E731
    maxc = max(c for _, c in cells)

    # 1) 문자 열 검증: 17행의 MID/FIND 수식이 모두 입력시트1의 A열 같은 행을 보는지
    char_cols = {}
    for c in range(1, maxc + 1):
        f = rc(17, c) or ""
        m = SRC_RE.match(f)
        if m:
            if m.group(1) != input_sheet or c + int(m.group(2)) != 1:
                raise ValueError(f"{sheet}!{n2col(c)}17 이 {input_sheet}!A 열이 아닌 곳을 본다: {f}")
            ch = val(16, c)
            if not isinstance(ch, str) or len(ch) != 1:
                raise ValueError(f"{sheet}!{n2col(c)}16 은 한 글자여야 한다: {ch!r}")
            char_cols[c] = ch

    def chars_of(concat_col: int) -> tuple[str, str, list[str]]:
        all_cols = concat_cols(rc(17, concat_col), concat_col)
        req_cols = concat_cols(rc(16, concat_col), concat_col)
        it = iter(all_cols)
        if not all(x in it for x in req_cols):
            raise ValueError(f"{sheet}!{n2col(concat_col)}: 필수 문자 열이 전체 문자 열의 부분수열이 아님")
        chars = "".join(char_cols[x] for x in all_cols)
        required = "".join(char_cols[x] for x in req_cols)
        if len(set(chars)) != len(chars):
            raise ValueError(f"{sheet}!{n2col(concat_col)}: 중복 문자 {chars!r}")
        if required != val(16, concat_col):
            raise ValueError(f"{sheet}!{n2col(concat_col)}16 캐시값과 필수문자 불일치")
        # 블록 안에 있지만 어떤 연결식에도 쓰이지 않는 문자(장식용) — 문서화 목적
        lo = min(all_cols)
        while lo - 1 in char_cols:      # 블록 왼쪽 끝까지 (연결식에 안 쓰인 앞쪽 글자 포함)
            lo -= 1
        ignored = "".join(char_cols[x] for x in range(lo, concat_col)
                          if x in char_cols and x not in all_cols)
        return chars, required, [n2col(x) for x in all_cols], ignored

    # 2) 구간(섹션) 감지 열
    sections, state_col_to_id = [], {}
    for c in range(1, maxc + 1):
        f = rc(17, c) or ""
        if SECTION_RE.search(f) and not f.startswith(("COUNTIFS", "+COUNTIFS")):
            chars, required, cols, ignored = chars_of(c - 1)
            resets = [int(x) for x in re.findall(r"R\[0\]C(\d+)>0", f)]
            sections.append(dict(id=required, required=required,
                                 excluded="".join(ch for ch in chars if ch not in required),
                                 ignored=ignored, reset_by_cols=resets,
                                 excel=dict(state_col=n2col(c), concat_col=n2col(c - 1),
                                            char_cols=cols, formula_r1c1=f)))
            state_col_to_id[c] = required
    for s in sections:
        s["reset_by"] = [state_col_to_id[x] for x in s.pop("reset_by_cols")]

    # 3) 계정 패턴 블록
    patterns, flag_to_id, count_to_id = [], {}, {}
    for c in range(1, maxc + 1):
        if not FLAG_RE.match(rc(17, c) or ""):
            continue
        cnt, cat = c - 1, c - 2
        chars, required, cols, ignored = chars_of(cat)
        pid = f"{sid}.{n2col(c)}"
        p = dict(id=pid, account=None, required=required,
                 excluded="".join(ch for ch in chars if ch not in required),
                 ignored=ignored, section=None, window=None, enabled_if_not_found=None,
                 excel=dict(flag_col=n2col(c), count_col=n2col(cnt), concat_col=n2col(cat),
                            char_cols=cols, count_formula_r1c1=rc(17, cnt),
                            label_cell=f"{n2col(c)}16",
                            label_formula=cells[(16, c)].formula if (16, c) in cells else None))
        # 라벨(=계정명): 상수 또는 조건부
        lab_f = rc(16, c)
        if lab_f:
            m = COND_LABEL_RE.match(lab_f)
            if not m:
                raise ValueError(f"{sheet}!{n2col(c)}16 예상 밖의 라벨 수식: {lab_f}")
            p["_cond_flag_col"] = int(m.group(1))
        else:
            p["account"] = val(16, c)
        # 11행 결과 라벨이 있어야 오류검증 HLOOKUP 의 후보가 된다 (없으면 다른 패턴의 경계용 블록)
        p["candidate"] = (rc(11, c) or "") == 'IF(R[4]C[0]>0,R[5]C[0],"")'
        # 카운트(게이트) 수식
        cf = rc(17, cnt) or ""
        m2 = WINDOW_RE.match(cf)
        inner = m2.group(3) if m2 else re.sub(r"^\+", "", cf)
        crit = parse_countifs(inner, cnt) if inner.startswith("COUNTIFS(") else None
        if crit is None:
            raise ValueError(f"{sheet}!{n2col(cnt)}17 예상 밖의 카운트 수식: {cf}")
        if (cat, "R16C[-1]") not in crit:
            raise ValueError(f"{sheet}!{n2col(cnt)}17 자기 연결열 조건이 없음: {cf}")
        p["_crit"] = [x for x in crit if x != (cat, "R16C[-1]")]
        if m2:
            after = [cnt + int(x) for x in re.findall(r"C\[(-?\d+)\]", m2.group(1))]
            before = cnt + int(m2.group(2))
            p["_window"] = (after, before)
        patterns.append(p)
        flag_to_id[c] = pid
        count_to_id[cnt] = pid

    # 3-1) 보조열(마커): '+IF(ROW()-16>=MIN(IFERROR(<패턴 12행>,기본값),...),1,9999)'
    markers, marker_cols = [], {}
    for c in range(1, maxc + 1):
        m = MARKER_RE.match(rc(17, c) or "")
        if not m:
            continue
        terms = [dict(_flag_col=int(a), default=int(b))
                 for a, b in re.findall(r"IFERROR\(R12C(\d+),(\d+)\)", m.group(1))]
        mk = dict(id=f"{sid}:marker:{n2col(c)}", type="line_ge_min_position",
                  terms=terms, true_value=int(m.group(2)), false_value=int(m.group(3)),
                  label=val(7, c), excel=dict(col=n2col(c), formula_r1c1=rc(17, c)))
        markers.append(mk)
        marker_cols[c] = mk["id"]

    for p in patterns:
        conds, section = [], None
        for col, v in p.pop("_crit"):
            if col in state_col_to_id and v == "1":
                section = state_col_to_id[col]
            elif col in marker_cols:
                conds.append(dict(type="marker_equals", marker=marker_cols[col], value=int(v)))
            elif col in count_to_id and v == "0":
                conds.append(dict(type="pattern_not_yet_found", pattern=count_to_id[col]))
            else:
                raise ValueError(f"{sheet}!{p['excel']['count_col']}17 해석 못한 조건: {n2col(col)}={v}")
        if section is None:
            raise ValueError(f"{sheet}!{p['excel']['count_col']}17 구간 조건이 없음")
        p["section"], p["conditions"] = section, conds
        if "_cond_flag_col" in p:
            target = flag_to_id[p.pop("_cond_flag_col")]
            p["enabled_if_not_found"] = target
            p["account"] = next(q["account"] for q in patterns if q["id"] == target)
        if "_window" in p:
            after, before = p.pop("_window")
            p["window"] = dict(after_any_of=[count_to_id[x] for x in after],
                               before=count_to_id[before])
    for mk in markers:
        for t in mk["terms"]:
            t["pattern"] = flag_to_id[t.pop("_flag_col")]

    # 임시 id(엑셀 열 문자) → 읽기 쉬운 id "연결:당기순이익:순손실"
    rename = {}
    for p in patterns:
        base = f"{sid}:{p['account']}:{p['required']}" + ("" if p["candidate"] else ":boundary")
        rename[p["id"]] = base
    if len(set(rename.values())) != len(rename):
        raise ValueError(f"{sheet}: 패턴 id 중복")
    for i, p in enumerate(patterns, 1):
        p["id"] = rename[p["id"]]
        p["order"] = i
        if p["enabled_if_not_found"]:
            p["enabled_if_not_found"] = rename[p["enabled_if_not_found"]]
        if p["window"]:
            p["window"] = dict(after_any_of=sorted(rename[x] for x in p["window"]["after_any_of"]),
                               before=rename[p["window"]["before"]])
        for cnd in p["conditions"]:
            if "pattern" in cnd:
                cnd["pattern"] = rename[cnd["pattern"]]
    for mk in markers:
        for t in mk["terms"]:
            t["pattern"] = rename[t["pattern"]]

    # 4) 스캔 범위: 17행~마지막 수식행 → 입력시트1 의 1행~N행
    last = max(r for (r, c) in wb.read_sheet(sheet, max_row=400, max_col=1) if r >= 17)
    return dict(calc_sheet=sheet, input_sheet=input_sheet,
                scan=dict(column="A", first_line=1, last_line=last - 16,
                          excel_rows=f"17:{last}"),
                sections=sections, markers=markers, patterns=patterns)


def extract_accounts(wb: Workbook) -> dict:
    """오류검증 시트에서 '계정명 → 어떤 계산용시트 라벨을 찾는지 / 대체계정' 을 읽는다."""
    cells = wb.read_sheet(CHECK_SHEET, max_row=60, max_col=16)
    val = lambda r, c: cells[(r, c)].value if (r, c) in cells else None  # noqa: E731
    fml = lambda r, c: (cells[(r, c)].formula or "") if (r, c) in cells else ""  # noqa: E731
    groups: dict[str, list] = {}
    cur = None
    for r in range(1, 61):
        b = fml(r, 2)
        m = re.search(r"COUNTIF\((\S+?)!\$A\$11", b)
        if not m:
            cur = None
            continue
        sheet = m.group(1)
        sid = next(k for k, (s, _) in CALC_SHEETS.items() if s == sheet)
        if cur is None:
            cur = dict(statement=sid, excel_rows=[], accounts=[])
            groups.setdefault(sid, []).append(cur)
        cf = fml(r, 3)
        acc = dict(name=val(r, 1), excel_row=r, fallback_account=None,
                   fallback_values_from=None, c_formula=cf)
        fb = re.search(r"IFERROR\(HLOOKUP\(A\d+,[^)]*\),HLOOKUP\(A(\d+),", cf)
        if fb:
            acc["fallback_account"] = val(int(fb.group(1)), 1)
        ef = fml(r, 5)
        fv = re.search(r"\),E(\d+)\),0\)$", ef)
        if fv:
            acc["fallback_values_from"] = val(int(fv.group(1)), 1)
        cur["excel_rows"].append(r)
        cur["accounts"].append(acc)
    out = {}
    for sid, gs in groups.items():
        out[sid] = [dict(group=("재무상태표" if i == 0 else "손익계산서"),
                         excel_rows=f"{g['excel_rows'][0]}:{g['excel_rows'][-1]}",
                         accounts=g["accounts"]) for i, g in enumerate(gs)]
    return out


def main(xlsx: str, out: str) -> None:
    wb = Workbook(xlsx)
    rules = dict(
        source=dict(workbook=Path(xlsx).name, extracted_by="account_detection/tools/extract_rules.py"),
        matching=dict(
            rule="한 줄(입력시트1 A열 셀)이 required 의 모든 글자를 포함하고 excluded 의 글자를 "
                 "하나도 포함하지 않으면 일치. 글자 순서·위치·공백·기호는 무관.",
            excel_equivalent="CONCAT(각 문자열 c: IF(FIND(c,line),c,'')) == required"),
        statements={sid: extract_statement(wb, sid, s, i) for sid, (s, i) in CALC_SHEETS.items()},
        accounts=extract_accounts(wb),
    )
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(rules, ensure_ascii=False, indent=2), encoding="utf-8")
    n = sum(len(s["patterns"]) for s in rules["statements"].values())
    print(f"saved {out}: {n} patterns")


if __name__ == "__main__":
    main(*sys.argv[1:3])
