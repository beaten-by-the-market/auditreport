"""계정 발견 로직 레퍼런스 구현.

엑셀 '연결재무제표' / '개별재무제표' 시트(계산용시트)와 '오류검증' 시트의 계정 위치 결정
부분을 그대로 옮긴 것이다. 규칙 데이터는 rules/account_rules.json 에서 읽는다.

    from account_finder import load_rules, find_accounts
    rules = load_rules()
    result = find_accounts(lines, rules, "연결")   # lines = DRT 붙여넣기 A열 문자열 목록
    result.accounts["자산총계"].line              # 1부터 시작하는 줄 번호 (= 입력시트1 행 번호)

설계 원칙: 엑셀과 같은 결과를 내는 것이 1순위다(tools/validate_with_excel.py 로 검증).
엑셀의 특이 동작은 고치지 않고 그대로 두되, 해당 위치에 'EXCEL-QUIRK' 주석을 달았다.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_RULES = Path(__file__).resolve().parent.parent / "rules" / "account_rules.json"


def load_rules(path: str | Path = DEFAULT_RULES) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 1. 줄 단위 일치 판정
# ---------------------------------------------------------------------------
def to_text(cell) -> str:
    """엑셀 FIND 는 숫자 셀도 문자열로 바꿔서 찾는다. 빈 셀은 빈 문자열."""
    if cell is None:
        return ""
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    return str(cell)


def line_matches(line: str, required: str, excluded: str) -> bool:
    """필수 글자를 모두 포함하고 제외 글자를 하나도 포함하지 않으면 True.

    엑셀 원본: 글자마다 IFERROR(MID(line, FIND(ch, line), 1), "") 로 '있으면 그 글자,
    없으면 빈칸'을 만든 뒤, 전부 이어 붙인 문자열이 필수 글자만 이어 붙인 문자열과
    같은지 비교한다. 블록 안의 글자가 서로 중복되지 않으므로(추출 시 검증) 아래
    집합 판정과 정확히 같다. 글자 순서, 띄어쓰기, 로마숫자/기호는 영향이 없다.
    """
    return all(ch in line for ch in required) and not any(ch in line for ch in excluded)


# ---------------------------------------------------------------------------
# 2. 결과 자료형
# ---------------------------------------------------------------------------
@dataclass
class PatternResult:
    id: str
    account: str
    enabled: bool            # enabled_if_not_found 조건 통과 여부
    line: int | None         # 처음 잡힌 줄 번호(1부터). 없으면 None
    counts: list[int]        # 줄마다 누적 카운트(엑셀 카운트 열과 같은 값) — 추적용


@dataclass
class AccountResult:
    name: str
    line: int | None                     # 최종 채택된 줄 번호
    pattern_id: str | None               # 채택된 패턴
    candidates: list[str] = field(default_factory=list)   # 잡힌 패턴들(우선순위 순)
    via_fallback: str | None = None      # 대체계정으로 찾았으면 그 계정명

    @property
    def duplicate(self) -> bool:
        """오류검증 B열 '오류방지용: 1이어야함' 이 1이 아닌 경우."""
        return len(self.candidates) != 1


@dataclass
class DetectionResult:
    statement: str
    lines_scanned: int
    section_states: dict[str, list[int]]
    patterns: dict[str, PatternResult]
    accounts: dict[str, AccountResult]


# ---------------------------------------------------------------------------
# 3. 구간(재무상태표/손익계산서/자본변동표) 판정
# ---------------------------------------------------------------------------
def compute_section_states(lines: list[str], sections: list[dict]) -> dict[str, list[int]]:
    """줄마다 각 구간의 상태값을 계산한다.

    상태값 = (지금까지 그 구간 제목과 일치한 줄 수). 단, reset_by 에 적힌 다른 구간의
    상태값이 0보다 크면 0. 예) 재무상태표 상태는 손익계산서·자본변동표가 시작되면 0.
    패턴은 '해당 구간 상태 == 1' 인 줄에서만 센다. 즉 제목이 처음 나온 줄부터, 같은
    제목이 두 번째로 나오거나 다음 표가 시작되기 직전 줄까지가 탐색 구간이다.
    """
    by_id = {s["id"]: s for s in sections}
    cum = {}
    for s in sections:
        c, out = 0, []
        for line in lines:
            if line_matches(line, s["required"], s["excluded"]):
                c += 1
            out.append(c)
        cum[s["id"]] = out

    states: dict[str, list[int]] = {}

    def state(sid: str) -> list[int]:
        if sid not in states:
            resets = [state(r) for r in by_id[sid]["reset_by"]]
            states[sid] = [0 if any(r[i] > 0 for r in resets) else cum[sid][i]
                           for i in range(len(lines))]
        return states[sid]

    for s in sections:
        state(s["id"])
    return states


# ---------------------------------------------------------------------------
# 4. 패턴 탐색
# ---------------------------------------------------------------------------
class _Engine:
    """패턴 카운트·플래그·마커를 의존 순서대로 지연 계산한다.

    의존 관계: 창(window) → 다른 패턴 카운트 / 조건(conditions) → 마커·다른 패턴 카운트 /
    마커 → 다른 패턴의 '위치'(엑셀 12행 MATCH) / 조건부 라벨 → 다른 패턴의 발견 여부.
    """

    def __init__(self, lines, stmt, states):
        self.lines, self.stmt, self.states = lines, stmt, states
        self.by_id = {p["id"]: p for p in stmt["patterns"]}
        self.markers = {m["id"]: m for m in stmt.get("markers", [])}
        self._counts, self._marker_vals, self._busy = {}, {}, set()

    # 카운트 열 ------------------------------------------------------------
    def counts(self, pid: str) -> list[int]:
        if pid in self._counts:
            return self._counts[pid]
        if pid in self._busy:
            raise ValueError(f"순환 의존: {pid}")
        self._busy.add(pid)
        p, n = self.by_id[pid], len(self.lines)
        gate = self.states[p["section"]]
        conds = []
        for cnd in p.get("conditions") or []:
            if cnd["type"] == "marker_equals":
                mv, val = self.marker(cnd["marker"]), cnd["value"]
                conds.append(lambda i, mv=mv, val=val: mv[i] == val)
            elif cnd["type"] == "pattern_not_yet_found":
                oc = self.counts(cnd["pattern"])
                conds.append(lambda i, oc=oc: oc[i] == 0)
            else:
                raise ValueError(f"모르는 조건 {cnd}")
        # COUNTIFS(구간==1, 일치, 추가조건…) : 17행부터 현재 줄까지 누적
        c, base = 0, []
        for i, line in enumerate(self.lines):
            if gate[i] == 1 and line_matches(line, p["required"], p["excluded"])                     and all(f(i) for f in conds):
                c += 1
            base.append(c)
        w = p.get("window")
        if w:
            # 창(window) 조건: 'after_any_of' 중 하나라도 현재 줄에서 카운트>0 이고
            # 'before' 는 아직 0 인 줄에서만 카운트를 살려 둔다.
            # EXCEL-QUIRK: 카운트 자체는 구간 시작부터 누적이다. 창이 열리기 전에 이미 일치한
            # 줄이 있으면, 창이 열리는 줄(=영업이익 줄)에서 처음 잡힌 것으로 처리된다.
            after = [self.counts(a) for a in w["after_any_of"]]
            before = self.counts(w["before"])
            base = [base[i] if sum(a[i] for a in after) > 0 and before[i] == 0 else 0
                    for i in range(n)]
        self._busy.discard(pid)
        self._counts[pid] = base
        return base

    # 플래그 열 / 12행 위치 --------------------------------------------------
    def first_hit(self, pid: str) -> int | None:
        cnt = self.counts(pid)
        return next((i + 1 for i in range(len(cnt))
                     if cnt[i] > 0 and (cnt[i - 1] if i else 0) == 0), None)

    def enabled(self, pid: str) -> bool:
        dep = self.by_id[pid].get("enabled_if_not_found")
        return not (dep and self.first_hit(dep) is not None)

    def position(self, pid: str) -> int | None:
        """엑셀 12행 MATCH(라벨, 플래그열, 0). 라벨이 빈칸(비활성)이면 첫 빈칸 줄을 돌려준다."""
        hit = self.first_hit(pid)
        if self.enabled(pid):
            return hit
        # EXCEL-QUIRK: 비활성 패턴은 라벨이 "" 이라 플래그열 전체가 빈칸 → MATCH("") = 1
        return 1 if self.lines else None

    # 마커(보조열) ------------------------------------------------------------
    def marker(self, mid: str) -> list[int]:
        if mid in self._marker_vals:
            return self._marker_vals[mid]
        m = self.markers[mid]
        if m["type"] != "line_ge_min_position":
            raise ValueError(f"모르는 마커 {m['type']}")
        # =IF(ROW()-16 >= MIN(IFERROR(위치1,기본1), …), true_value, false_value)
        # EXCEL-QUIRK: 기본값이 0 인 항(순이익 패턴)을 못 찾으면 MIN=0 → 모든 줄이 true
        lo = min((self.position(t["pattern"]) if self.position(t["pattern"]) is not None
                  else t["default"]) for t in m["terms"])
        vals = [m["true_value"] if (i + 1) >= lo else m["false_value"]
                for i in range(len(self.lines))]
        self._marker_vals[mid] = vals
        return vals


def find_patterns(lines: list[str], stmt: dict, states) -> dict[str, PatternResult]:
    eng = _Engine(lines, stmt, states)
    results = {}
    for p in stmt["patterns"]:
        results[p["id"]] = PatternResult(p["id"], p["account"], eng.enabled(p["id"]),
                                         eng.first_hit(p["id"]), eng.counts(p["id"]))
    find_patterns.last_engine = eng          # 추적·검증용
    return results


# ---------------------------------------------------------------------------
# 5. 계정 결정 (오류검증 시트의 HLOOKUP 단계)
# ---------------------------------------------------------------------------
def resolve_account(name: str, stmt: dict, pats: dict[str, PatternResult]) -> AccountResult:
    """같은 계정명을 내는 패턴 중 '엑셀 열 순서(=order)상 가장 앞'의 잡힌 패턴을 채택.

    candidate=False 인 패턴(11행 결과 라벨이 없는 경계용 블록)은 후보가 아니다.
    """
    cands = [p["id"] for p in sorted(stmt["patterns"], key=lambda q: q["order"])
             if p.get("candidate", True) and p["account"] == name
             and pats[p["id"]].enabled and pats[p["id"]].line]
    first = cands[0] if cands else None
    return AccountResult(name, pats[first].line if first else None, first, cands)


def find_accounts(lines: list, rules: dict, statement: str,
                  limit_to_excel_range: bool = True) -> DetectionResult:
    """DRT A열 줄 목록에서 계정 위치를 찾는다.

    limit_to_excel_range=True 이면 엑셀처럼 앞 325줄(rules.scan.last_line)만 본다.
    """
    stmt = rules["statements"][statement]
    text = [to_text(x) for x in lines]
    if limit_to_excel_range:
        text = text[: stmt["scan"]["last_line"]]
    states = compute_section_states(text, stmt["sections"])
    pats = find_patterns(text, stmt, states)

    accounts: dict[str, AccountResult] = {}
    for group in rules["accounts"][statement]:
        for acc in group["accounts"]:
            res = resolve_account(acc["name"], stmt, pats)
            if res.line is None and acc.get("fallback_account"):
                fb = resolve_account(acc["fallback_account"], stmt, pats)
                if fb.line is not None:
                    fb.name, fb.via_fallback = acc["name"], acc["fallback_account"]
                    res = fb
            accounts[acc["name"]] = res
    return DetectionResult(statement, len(text), states, pats, accounts)
