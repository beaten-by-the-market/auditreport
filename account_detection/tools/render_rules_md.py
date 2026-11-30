"""규칙 JSON → 마크다운 규칙표 (docs/05_규칙표_자동생성.md) 를 만든다.

사용법:
    python account_detection/tools/render_rules_md.py
        → rules/account_rules.json(최신) 과 rules/account_rules_v12.json 을 읽어
          docs/05_규칙표_자동생성.md 를 다시 쓴다. 규칙을 바꾸면 이 스크립트를 다시 돌린다.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LATEST = ROOT / "rules" / "account_rules.json"
OLD = ROOT / "rules" / "account_rules_v12.json"
OUT = ROOT / "docs" / "05_규칙표_자동생성.md"


def q(s: str) -> str:
    return f"`{s}`" if s else "–"


def short(pid: str) -> str:
    """'연결:영업이익:영업손실' → '영업손실'"""
    parts = pid.split(":")
    return parts[2] if len(parts) > 2 else pid


def cond_text(p: dict, markers: dict) -> str:
    out = []
    if p.get("enabled_if_not_found"):
        out.append(f"{q(short(p['enabled_if_not_found']))} 패턴이 못 찾았을 때만")
    if p.get("window"):
        a = "·".join(short(x) for x in p["window"]["after_any_of"])
        out.append(f"창: [{a}] 발견 후 ~ {q(short(p['window']['before']))} 발견 전 (현재 줄 기준)")
    for c in p.get("conditions") or []:
        if c["type"] == "marker_equals":
            m = markers[c["marker"]]
            terms = ", ".join(short(t["pattern"]) for t in m["terms"])
            out.append(f"줄 ≥ min(위치[{terms}])  (보조열 {m['excel']['col']})")
        elif c["type"] == "pattern_not_yet_found":
            out.append(f"{q(short(c['pattern']))} 경계 패턴 발견 전 (각 줄 기준)")
    return "; ".join(out) or "–"


def table(rules: dict, sid: str) -> list[str]:
    st = rules["statements"][sid]
    markers = {m["id"]: m for m in st.get("markers", [])}
    lines = [f"#### 패턴 ({sid}: `{st['calc_sheet']}` ← `{st['input_sheet']}`, A열 {st['scan']['first_line']}~{st['scan']['last_line']}줄)", "",
             "| order | 결과 계정 | 필수 | 제외 | 무시 | 구간 | 추가 조건 | 후보 | 엑셀 열 (연결/카운트/플래그) |",
             "|---|---|---|---|---|---|---|---|---|"]
    for p in st["patterns"]:
        e = p["excel"]
        lines.append(
            f"| {p['order']} | {p['account']} | {q(p['required'])} | {q(p['excluded'])} | {q(p['ignored'])} | "
            f"{p['section']} | {cond_text(p, markers)} | {'O' if p.get('candidate', True) else '경계용'} | "
            f"{e['char_cols'][0]}–{e['concat_col']} / {e['count_col']} / {e['flag_col']} |")
    lines += ["", f"#### 구간 ({sid})", "", "| 구간 | 필수 | 제외 | 무시 | 0으로 리셋 | 엑셀 상태열 |", "|---|---|---|---|---|---|"]
    for s in st["sections"]:
        lines.append(f"| {s['id']} | {q(s['required'])} | {q(s['excluded'])} | {q(s['ignored'])} | "
                     f"{', '.join(s['reset_by']) + ' 시작 후' if s['reset_by'] else '–'} | {s['excel']['state_col']} |")
    if markers:
        lines += ["", f"#### 보조열(마커) ({sid})", "", "| 열 | 값 | 수식(R1C1) |", "|---|---|---|"]
        for m in markers.values():
            terms = ", ".join(f"{short(t['pattern'])}(못 찾으면 {t['default']})" for t in m["terms"])
            lines.append(f"| {m['excel']['col']} | 줄 번호 ≥ min({terms}) 이면 {m['true_value']}, 아니면 {m['false_value']} | "
                         f"`{m['excel']['formula_r1c1']}` |")
    return lines


def diff(old: dict, new: dict, sid: str) -> list[str]:
    key = lambda p: (p["account"], p["required"], p.get("candidate", True))  # noqa: E731
    A = {key(p): p for p in old["statements"][sid]["patterns"]}
    B = {key(p): p for p in new["statements"][sid]["patterns"]}
    out = []
    for k, pb in B.items():
        pa = A.get(k)
        if not pa:
            out.append(f"| 추가 | {pb['account']} / {q(pb['required'])} | – | 제외 {q(pb['excluded'])}, "
                       f"{'후보' if pb.get('candidate', True) else '경계용'} |")
            continue
        for f in ("excluded", "section", "enabled_if_not_found", "window", "conditions"):
            va, vb = pa.get(f) or None, pb.get(f) or None
            if va != vb:
                fa = q(va) if f == "excluded" else ("–" if not va else "있음")
                fb = q(vb) if f == "excluded" else ("–" if not vb else "있음")
                out.append(f"| 변경 | {pb['account']} / {q(pb['required'])} | {f}: {fa} | {f}: {fb} |")
    for k, pa in A.items():
        if k not in B:
            out.append(f"| 삭제 | {pa['account']} / {q(pa['required'])} | | |")
    return out


def main() -> None:
    new = json.loads(LATEST.read_text(encoding="utf-8"))
    old = json.loads(OLD.read_text(encoding="utf-8"))
    md = ["# 05. 규칙표 (자동 생성)", "",
          "> 이 파일은 `tools/render_rules_md.py` 가 `rules/*.json` 에서 만든다. 직접 고치지 말고 스크립트를 다시 돌린다.",
          "> 읽는 법은 [02 문서](02_계정발견_로직.md) 참고.", "",
          f"## 최신: {new['source']['workbook']}", ""]
    for sid in new["statements"]:
        md += table(new, sid) + [""]
    md += [f"## 변경점: {old['source']['workbook']} → {new['source']['workbook']}", ""]
    for sid in new["statements"]:
        md += [f"### {sid}", "", "| 구분 | 계정 / 필수 글자 | 이전 | 이후 |", "|---|---|---|---|"]
        md += diff(old, new, sid) or ["| – | 변경 없음 | | |"]
        md.append("")
    md += [f"## 이전 버전: {old['source']['workbook']}", ""]
    for sid in old["statements"]:
        md += table(old, sid) + [""]
    OUT.write_text("\n".join(md), encoding="utf-8")
    print(f"saved {OUT}")


if __name__ == "__main__":
    main()
