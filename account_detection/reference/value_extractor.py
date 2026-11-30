"""금액 추출 로직 레퍼런스 구현 (엑셀 '오류검증' 시트 E~O열).

계정 줄 번호를 찾은 뒤, 그 줄의 B~H열 중 어느 열이 당기/전기 금액인지 정하고 값을 뽑는다.
DART 재무제표는 회사마다 금액 열 수가 다르다(주석열 유무, 당기를 소계/합계 두 열로 나눠 쓰는지).
그래서 '그룹(재무상태표 또는 손익계산서)의 계정들 값의 절대값 합이 1000을 넘는 열'을
금액 열로 본다. 주석 번호(4, 17 같은 작은 수)는 1000을 넘지 않아 걸러진다.

    from value_extractor import extract_group_values
    vals = extract_group_values(grid, {"자산총계": 51, ...}, ["자산총계", ...])
    vals.current["자산총계"], vals.prior["자산총계"]
"""
from __future__ import annotations

import re
from dataclasses import dataclass

VALUE_COLS = range(1, 8)   # 입력시트 B~H 열 (0부터 센 열 번호 1~7). A열(0)은 계정명.
AMOUNT_THRESHOLD = 1000    # 오류검증 6행: 합계가 1000 초과면 금액 열
DASH_SENTINEL = 10000      # 오류검증 7행: 그룹 안에 '-' 가 하나라도 있으면 금액 열로 간주

# 엑셀 수식이 IFERROR/ISNUMBER 로 '-'·문자를 0 으로 바꿔 주는 계정 (오류검증 N14/N42/N46/O21/O43)
LENIENT = {
    ("연결", "비지배지분", "both"), ("개별", "매출액", "both"),
    ("개별", "기타영업외비용", "both"),
    ("연결", "영업이익", "prior"), ("개별", "영업이익", "prior"),
}

# 오류검증 E~K열 수식 전체가 IFERROR(…, 0) 으로 감싸져 있어, 계정 줄을 못 찾아도 값이 0 인 계정
# (오류검증 E14 / E24 / E46). 그 밖의 계정은 줄을 못 찾으면 #N/A.
ZERO_IF_MISSING = {("연결", "비지배지분"), ("연결", "지배기업 소유주지분 순이익"),
                   ("개별", "기타영업외비용")}

_NUM = re.compile(r"^[+-]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$")


def excel_value(cell):
    """오류검증 E~K열: IFERROR(VALUE(공백·NBSP 제거), 원래값). 빈 셀은 0.

    숫자로 바꿀 수 있으면 float, 아니면 원래 문자열을 돌려준다.
    '(1,234)' 는 -1234, '1,234' 는 1234. '21,32' 처럼 천단위 구분이 아닌 쉼표는 문자 그대로(주석번호).
    """
    if cell is None or cell == "":
        return 0.0
    if isinstance(cell, (int, float)):
        return float(cell)
    s = str(cell).replace(" ", "").replace("\xa0", "")
    neg = s.startswith("(") and s.endswith(")")
    core = s[1:-1] if neg else s
    if _NUM.match(core):
        v = float(core.replace(",", ""))
        return -v if neg else v
    return str(cell)


def is_num(v) -> bool:
    return isinstance(v, float)


@dataclass
class GroupValues:
    amount_cols: list[int]          # 금액 열로 판정된 열 번호(입력시트 0-based, B=1)
    current: dict[str, float | None]
    prior: dict[str, float | None]
    first_period: bool              # 손익계산서 '당기가 1기인 경우' 판정 (오류검증 N26/N48)
    errors: list[str]


def extract_group_values(grid: list[list], lines: dict[str, int | None], order: list[str],
                         statement: str = "", group: str = "",
                         fallback_values: dict[str, str] | None = None) -> GroupValues:
    """grid: 입력시트 전체(행 리스트, 각 행은 A,B,C.. 셀 리스트). lines: 계정→줄번호(1부터).

    fallback_values: {"지배기업 소유주지분 순이익": "당기순이익"} 처럼, 줄을 못 찾았을 때
    다른 계정 줄의 값을 그대로 쓰는 규칙(오류검증 E24 등).
    """
    fallback_values = fallback_values or {}
    errors: list[str] = []

    def row_values(name):
        ln = lines.get(name)
        if ln is None:
            src = fallback_values.get(name)
            if src and lines.get(src) is not None:
                return row_values(src)
            if (statement, name) in ZERO_IF_MISSING:
                return [0.0] * len(VALUE_COLS)
            errors.append(f"{name}: 계정 줄을 찾지 못함")
            return None
        row = grid[ln - 1] if ln - 1 < len(grid) else []
        return [excel_value(row[c] if c < len(row) else None) for c in VALUE_COLS]

    vals = {n: row_values(n) for n in order}

    # 오류검증 7행 → 6행 → 5행
    amount_cols = []
    for j, c in enumerate(VALUE_COLS):
        col = [v[j] for v in vals.values() if v is not None]
        if any(x == "-" for x in col):
            total = DASH_SENTINEL
        else:
            total = sum(abs(x) for x in col if is_num(x))
        if total > AMOUNT_THRESHOLD:
            amount_cols.append(j)
    n = len(amount_cols)

    def pick(name, ordinals, which):
        v = vals[name]
        if v is None:
            return None
        parts = []
        for k in ordinals:
            if k > n:
                errors.append(f"{name}: {k}번째 금액열 없음(금액열 {n}개)")
                return None
            x = v[amount_cols[k - 1]]
            if not is_num(x):
                if (statement, name, which) in LENIENT or (statement, name, "both") in LENIENT:
                    x = 0.0
                else:
                    errors.append(f"{name}: 숫자가 아닌 값 {x!r}")
                    return None
            parts.append(x)
        return sum(parts)

    # 오류검증 N/O열: 금액열 4·6개 → 당기=1+2번째, 전기=3+4번째 / 1~3개 → 당기=1번째, 전기=2번째
    if n in (4, 6):
        cur_ord, pri_ord = (1, 2), (3, 4)
    elif n in (1, 2, 3):
        cur_ord, pri_ord = (1,), (2,)
    else:
        errors.append(f"지원하지 않는 금액열 개수 {n}")
        cur_ord = pri_ord = None
    current = {k: pick(k, cur_ord, "current") if cur_ord else None for k in order}
    prior = {k: pick(k, pri_ord, "prior") if pri_ord else None for k in order}

    # 당기가 1기인 경우(손익계산서만): 금액열 2개이고 영업이익이 한쪽만 0
    first = False
    if group == "손익계산서" and n == 2 and "영업이익" in order:
        a, b = current.get("영업이익"), prior.get("영업이익")
        first = (a == 0 and b not in (0, None)) or (b == 0 and a not in (0, None))
    return GroupValues(amount_cols=[c for c in (VALUE_COLS[j] for j in amount_cols)],
                       current=current, prior=prior, first_period=first, errors=errors)


def align_sign(extracted: float | None, disclosed) -> float | None:
    """검증 시트 L/M열: 추출값이 음수면 그대로, 양수면 공시서식 값의 부호를 따른다.

    DART 손익계산서는 '영업손실' 행에 양수로 적는 경우가 많아서 부호만으로는 비교할 수 없다.
    """
    if extracted is None:
        return None
    if extracted < 0:
        return extracted
    try:
        return extracted * (-1 if float(disclosed) < 0 else 1)
    except (TypeError, ValueError):
        return extracted
