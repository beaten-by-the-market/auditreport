"""s04 본문 HTML 표 → au_body_field (세로형) · au_field_dict · au_form  — 네트워크를 쓰지 않는다

    python scripts/s04_parse.py [--all] [--rcept 접수번호] [--show]

서식이 3년 사이 바뀌었다(예: 2024-03 서식엔 별도 표에 '가. 결산기간 시작일·종료일' 행이 없고 소제목 기호가
가·나·다 로 하나씩 당겨져 있다 — 코리아나 20240315901351 vs 피에스케이 20260320902071). 그래서
  · 표 종류는 표 순서가 아니라 표 안 글자로 정한다 (TABLE_KINDS, 못 맞추면 unknown)
  · 항목 키는 소제목 기호·번호·'-'·공백을 뗀 항목명으로 만든다 (field_key = 표종류.항목)
  · 열은 열 제목에서 기간을 읽는다 (당해=T, 직전=T-1, 전전=T-2 …, (T-k) 표기, 정정전/정정후=before/after)
  · 스키마는 바꾸지 않는다: 새 항목은 새 field_key 행으로 들어오고, au_field_dict(언제부터 언제까지 쓰인 항목인지)와
    au_form(표 종류·항목 집합이 같은 본문끼리 묶은 서식 변형, 처음·마지막 접수일)으로 개정이 드러난다.

표 펼치기: rowspan·colspan 을 펼쳐 격자를 만든다. 칸마다 원래 셀 번호를 기억해 '같은 셀이 펼쳐진 것'을 구분한다.
행 해석:
  · 한 셀이 행 전체를 덮으면 소제목(section)
  · 열 제목 행(기간 글자가 든 첫 행)보다 왼쪽 = 항목, 오른쪽 = 값
  · 항목 칸이 모두 위에서 내려온 셀(rowspan)이고 첫 값 칸이 숫자가 아닌 글이면 그 칸을 하위 항목으로 본다
    (예: '5. 기타 투자판단에 참고할 사항' 아래 '※ 관련공시 | -')
  · 값 셀 하나가 기간 열을 모두 덮으면 기간 없는 값(period='')
"""
import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).parent))
from _common import connect, log, now, ungz  # noqa: E402

PARSE_VER = 3   # 3: 정정 표는 첫 줄로만 판정 (메디앙스 20250320901231) · 2: 별도 표를 연결보다 먼저 판정 · 횡령배임 표 · '50%초과' 값을 하위 항목으로 오인하던 것 고침

# 표 종류: (이름, 표 글자(공백 제거)에 들어 있어야 하는 말 중 하나) — 위에서부터 먼저 맞는 것
TABLE_KINDS = [
    ("corr_date", ("정정일자",)),
    ("correction", ("정정관련공시서류", "정정항목")),
    # 별도(main)를 연결(con)보다 먼저: 별도 표의 '기타 투자판단 참고사항' 글에 '연결재무내용' 같은 말이 들어가는 회사가 있다
    # (엘컴텍 20240311901146 · 위메이드맥스 20260316901092). 연결 표에는 아래 세 말이 없다.
    ("main", ("감사의견및재무내용", "회계감사인명", "감사보고서수령일자")),
    ("con", ("연결감사의견", "연결재무내용", "연결손익내용")),
    ("cap_impair", ("자본잠식률",)),
    ("pretax_loss", ("법인세비용차감전계속사업손실/자기자본", "법인세비용차감전계속사업손실")),
    ("op_loss", ("영업손실",)),
    ("impair_ratio", ("손상차손비율",)),
    ("embezzle", ("횡령",)),     # 코넥스 서식: '감사보고서상 횡령ㆍ배임사항 기재여부' (다원넥스뷰 20240314600938)
]
SKIP_KEY_SECTION = {"con", "main", "cap_impair", "pretax_loss", "op_loss", "impair_ratio", "corr_date", "embezzle"}
NOT_IN_FORM = {"correction", "corr_date"}

_PERIOD_RE = re.compile(r"사업연도|정정전|정정후|당기|전기|\(T(-\d)?\)")
_VALUE_LIKE = re.compile(r"^[\s\-–—\d,.()%△▲]*$")
_NUMBERED = re.compile(r"^\s*(?:\d{1,2}|[가-하])\s*\.")


def txt(el) -> str:
    return " ".join(el.get_text(" ").replace("\xa0", " ").split())


FIRST_ROW_ONLY = {"corr_date", "correction"}   # 다른 표의 참고사항 글에도 '정정…' 말이 나온다 → 첫 줄에서만 찾는다


def table_kind(t: str, first_row: str | None = None) -> str:
    s = re.sub(r"\s", "", t)
    f = re.sub(r"\s", "", first_row if first_row is not None else t)
    for name, keys in TABLE_KINDS:
        if any(k in (f if name in FIRST_ROW_ONLY else s) for k in keys):
            return name
    return "unknown"


def period_of(h: str) -> str | None:
    s = re.sub(r"\s", "", h)
    if not s:
        return None
    m = re.search(r"\(T(-\d)?\)", s)
    if m:
        return "T" + (m[1] or "")
    if "정정전" in s:
        return "before"
    if "정정후" in s:
        return "after"
    m = re.search(r"(당해|당기|직전|전기|전+)사업연도", s) or re.match(r"(당기|전기)", s)
    if m:
        w = m[1]
        if w in ("당해", "당기"):
            return "T"
        if w in ("직전", "전기"):
            return "T-1"
        return f"T-{len(w)}"
    return None


def norm_label(s: str) -> str:
    s = s.strip()
    for _ in range(3):
        s = re.sub(r"^[\-–—ㆍ·※*•\s]+", "", s)
        s = re.sub(r"^(?:\d{1,2}|[가-하]|[①-⑳]|\(\d{1,2}\)|\([가-하]\))\s*[.)]\s*", "", s)
    return re.sub(r"\s+", "", s)


def to_num(t: str):
    s = re.sub(r"[\s,]", "", t or "")
    neg = False
    if re.fullmatch(r"\(\d+(\.\d+)?\)", s):
        neg, s = True, s[1:-1]
    s = s.replace("△", "-").replace("▲", "-")
    if not re.fullmatch(r"-?\d+(\.\d+)?", s) or len(s.replace("-", "").split(".")[0]) > 26:
        return None
    try:
        v = Decimal(s)
    except InvalidOperation:
        return None
    return -v if neg else v


def expand(table) -> tuple[list[list[int | None]], list[dict]]:
    """rowspan·colspan 을 펼친 격자 (칸 = 원래 셀 번호) 와 셀 목록."""
    trs = [tr for tr in table.find_all("tr") if tr.find_parent("table") is table]
    occ, cells = {}, []
    for r, tr in enumerate(trs):
        c = 0
        for td in tr.find_all(["td", "th"], recursive=False):
            while (r, c) in occ:
                c += 1
            try:
                rs, cs = max(1, int(td.get("rowspan") or 1)), max(1, int(td.get("colspan") or 1))
            except ValueError:
                rs, cs = 1, 1
            cid = len(cells)
            cells.append({"text": txt(td), "r": r, "c": c, "rs": rs, "cs": cs})
            for i in range(rs):
                for j in range(cs):
                    occ[(r + i, c + j)] = cid
            c += cs
    if not occ:
        return [], cells
    nrow = len(trs)
    ncol = max(c for _, c in occ) + 1
    return [[occ.get((r, c)) for c in range(ncol)] for r in range(nrow)], cells


def dedupe(ids):
    out = []
    for x in ids:
        if x is not None and x not in out:
            out.append(x)
    return out


def parse_table(table, kind: str) -> list[dict]:
    G, cells = expand(table)
    if not G:
        return []
    ncol = len(G[0])
    # 열 제목 행: 기간 글자가 든 셀이 있고 첫 열은 기간이 아닌 첫 행. 칸(열) → (기간, 제목 원문)
    hrow, vcols = None, {}
    for r, row in enumerate(G):
        per = {c: (period_of(cells[cid]["text"]), cells[cid]["text"]) for c, cid in enumerate(row) if cid is not None}
        per = {c: v for c, v in per.items() if v[0]}
        if per and min(per) > 0:
            hrow, vcols = r, per
            break
    vstart = min(vcols) if vcols else 1
    out, section = [], ""
    if hrow is not None:
        lab = dedupe([G[hrow][c] for c in range(vstart)])
        if lab and cells[lab[0]]["text"] not in ("구분", "", "정정항목"):
            section = cells[lab[0]]["text"]
    seen, nvals_by_label = Counter(), {}
    for r in range(len(G)):
        if r == hrow:
            continue
        row = G[r]
        ids = dedupe(row)
        if not ids:
            continue
        if len(ids) == 1 and ncol > 1 and cells[ids[0]]["cs"] >= ncol:
            t = cells[ids[0]]["text"]
            if t and t != "-":
                section = t
            continue
        under_header = hrow is not None and r > hrow
        if under_header:
            lab_ids = dedupe([row[c] for c in range(vstart)])
            val_ids = [i for i in ids if i not in lab_ids]
        else:                                    # 열 제목 위 행 · 열 제목 없는 표: 첫 셀 = 항목, 나머지 = 값
            lab_ids, val_ids = ids[:1], ids[1:]
        inherited = all(cells[i]["r"] < r for i in lab_ids)
        sub_label = False
        # 하위 항목: 항목 칸이 위에서 내려왔고, 첫 값 칸이 글이며, 윗줄(같은 항목)과 값 칸 수가 다를 때.
        # '5. 기타 투자판단…(값 1칸)' 아래 '※ 관련공시 | -'(2칸)는 하위 항목, 법차손 표 둘째 줄 '50%초과 | - | -'(윗줄과
        # 같은 3칸)는 값이다 (알파칩스 20240307900421).
        if inherited and len(val_ids) >= 2 and cells[val_ids[0]]["r"] == r \
                and not _VALUE_LIKE.match(cells[val_ids[0]]["text"]) \
                and nvals_by_label.get(tuple(lab_ids)) != len(val_ids):
            lab_ids, val_ids, sub_label = lab_ids + val_ids[:1], val_ids[1:], True
        nvals_by_label.setdefault(tuple(lab_ids), len(val_ids))
        if not val_ids:
            continue
        # 정정 표 안의 '3.연결 재무내용(원) | - | -' 같은 줄 = 소제목 (연결·별도 같은 항목명을 가른다)
        if kind.startswith("correction") and len(lab_ids) == 1 and _NUMBERED.match(cells[lab_ids[0]]["text"]) \
                and all(cells[i]["text"] in ("", "-") for i in val_ids):
            section = cells[lab_ids[0]]["text"]
            continue
        item_raw = " | ".join(cells[i]["text"] for i in lab_ids if cells[i]["text"])
        item_norm = "_".join(x for x in (norm_label(cells[i]["text"]) for i in lab_ids) if x) or "(빈항목)"
        base = kind if kind.rstrip("0123456789") in SKIP_KEY_SECTION else ".".join(
            x for x in (kind, norm_label(section)) if x)
        key = f"{base}.{item_norm}"[:240]
        seen[key] += 1
        if seen[key] > 1:
            key = f"{key}#{seen[key]}"
        for k, vid in enumerate(val_ids):
            cell = cells[vid]
            covered = [c for c in range(cell["c"], cell["c"] + cell["cs"]) if c in vcols] if under_header else []
            pers = {vcols[c][0] for c in covered}
            if sub_label and len(val_ids) == 1:  # '※ 관련공시 | -' — 값 하나뿐인 하위 항목은 기간 없음
                period, col_raw = "", ""
            elif len(pers) == 1:                 # 기간 열 하나(또는 같은 기간으로 펼쳐진 열들)
                period, col_raw = vcols[covered[0]]
            else:                                # 기간 열을 여럿 덮거나 기간 열 밖 → 기간 없는 값
                period, col_raw = "", ""
            out.append({"row_seq": r, "val_seq": k, "tbl_kind": kind, "field_key": key, "period": period,
                        "section": section[:300], "item_raw": item_raw[:600], "col_raw": col_raw[:200],
                        "value_text": cell["text"], "value_num": to_num(cell["text"])})
    return out


def parse_body(html: str) -> tuple[list[dict], list[str]]:
    soup = BeautifulSoup(html, "lxml")
    rows, kinds, used = [], [], Counter()
    tables = [t for t in soup.find_all("table") if not t.find_parent("table")]
    for ti, t in enumerate(tables):
        tr0 = next((tr for tr in t.find_all("tr") if tr.find_parent("table") is t), None)
        k = table_kind(txt(t), txt(tr0) if tr0 else "")
        used[k] += 1
        if used[k] > 1:
            k = f"{k}{used[k]}"
        got = parse_table(t, k)
        if got:                       # 값이 없는 표('-' 한 칸 등)는 서식 서명에 넣지 않는다
            kinds.append(k)
        for x in got:
            x["tbl_seq"] = ti
            rows.append(x)
    return rows, kinds


def form_sig(rows: list[dict], kinds: list[str]) -> tuple[str, str, list[str]]:
    ks = [k for k in kinds if re.sub(r"\d+$", "", k) not in NOT_IN_FORM]
    keys = sorted({r["field_key"] for r in rows if re.sub(r"\d+$", "", r["tbl_kind"]) not in NOT_IN_FORM})
    sig = hashlib.md5(json.dumps([ks, keys], ensure_ascii=False).encode()).hexdigest()[:10]
    return sig, ",".join(ks), keys


def rebuild_derived(cur):
    cur.execute("DELETE FROM au_field_dict")
    cur.execute("""INSERT INTO au_field_dict (field_key, tbl_kind, item_example, periods, n_bodies, first_dt, last_dt)
                   SELECT field_key, MIN(tbl_kind), MIN(item_raw),
                          GROUP_CONCAT(DISTINCT NULLIF(period,'') ORDER BY period SEPARATOR ','),
                          COUNT(DISTINCT rcept_no), MIN(LEFT(rcept_no,8)), MAX(LEFT(rcept_no,8))
                   FROM au_body_field GROUP BY field_key""")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="이미 파싱한 본문도 다시")
    ap.add_argument("--rcept", help="이 접수번호 하나만 (확인용)")
    ap.add_argument("--show", action="store_true", help="--rcept 결과를 화면에 찍고 저장하지 않는다")
    a = ap.parse_args()

    conn = connect()
    cur = conn.cursor()
    if a.rcept:
        cur.execute("SELECT rcept_no, html_gz FROM au_body WHERE rcept_no=%s AND status='ok'", (a.rcept,))
    else:
        cur.execute(f"""SELECT rcept_no, html_gz FROM au_body WHERE status='ok'
                        {"" if a.all else "AND (parse_ver IS NULL OR parse_ver<%s)"} ORDER BY rcept_no""",
                    () if a.all else (PARSE_VER,))
    todo = cur.fetchall()
    log(f"파싱 대상 {len(todo):,}건")
    forms = {}
    for i, (rno, h) in enumerate(todo, 1):
        rows, kinds = parse_body(ungz(h))
        sig, ks, keys = form_sig(rows, kinds)
        if a.show:
            print(rno, sig, ks)
            for x in rows:
                print(f"  t{x['tbl_seq']} r{x['row_seq']} {x['field_key']:<55} {x['period']:<6} {x['value_text'][:60]}")
            continue
        forms[sig] = (ks, keys)
        cur.execute("DELETE FROM au_body_field WHERE rcept_no=%s", (rno,))
        cur.executemany("""INSERT INTO au_body_field (rcept_no,tbl_seq,row_seq,val_seq,tbl_kind,field_key,period,section,
                                                      item_raw,col_raw,value_text,value_num)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        [(rno, x["tbl_seq"], x["row_seq"], x["val_seq"], x["tbl_kind"], x["field_key"], x["period"],
                          x["section"], x["item_raw"], x["col_raw"], x["value_text"], x["value_num"]) for x in rows])
        cur.execute("UPDATE au_body SET form_sig=%s, parse_ver=%s, parsed_at=%s WHERE rcept_no=%s",
                    (sig, PARSE_VER, now(), rno))
        if i % 500 == 0:
            conn.commit()
            log(f"  {i:,}/{len(todo):,}")
    if a.show:
        return
    conn.commit()

    # 파생 테이블: 서식 변형 · 항목 사전 (전체에서 다시 만든다)
    cur.execute("SELECT form_sig, COUNT(*), MIN(LEFT(rcept_no,8)), MAX(LEFT(rcept_no,8)), MIN(rcept_no) "
                "FROM au_body WHERE form_sig IS NOT NULL GROUP BY form_sig")
    agg = cur.fetchall()
    known = {}
    cur.execute("SELECT form_sig, tbl_kinds, field_keys FROM au_form")
    for s, k, f in cur.fetchall():
        known[s] = (k, json.loads(f) if f else [])
    known.update(forms)
    cur.execute("DELETE FROM au_form")
    for s, n, d0, d1, ex in agg:
        ks, keys = known.get(s, ("", []))
        if not keys:        # 이번에 안 본 옛 서명: 예시 본문의 필드에서 다시 만든다
            cur.execute("SELECT DISTINCT field_key FROM au_body_field WHERE rcept_no=%s ORDER BY 1", (ex,))
            keys = [r[0] for r in cur.fetchall()]
        cur.execute("""INSERT INTO au_form (form_sig,tbl_kinds,n_fields,field_keys,n_bodies,first_dt,last_dt,example_rcept_no)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (s, ks, len(keys), json.dumps(keys, ensure_ascii=False), n, d0, d1, ex))
    rebuild_derived(cur)
    conn.commit()
    cur.execute("SELECT form_sig, n_bodies, first_dt, last_dt, tbl_kinds FROM au_form ORDER BY n_bodies DESC LIMIT 15")
    log("서식 변형 상위:")
    for r in cur.fetchall():
        print("   ", r)
    cur.execute("SELECT tbl_kind, COUNT(*) FROM au_body_field GROUP BY 1 ORDER BY 2 DESC")
    log("표 종류별 값 수: " + ", ".join(f"{k}={n:,}" for k, n in cur.fetchall()))


if __name__ == "__main__":
    main()
