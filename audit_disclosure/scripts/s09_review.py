"""s09 정답 위치 라벨(s08) 중 규칙으로 못 정한 것·표본을 LLM(세션 안 에이전트)이 검토 — 꾸러미 만들기 / 결과 넣기

    python scripts/s09_review.py pack [--agents 4] [--seed 7]   → logs/review/pack_{k}.jsonl, logs/review/README_agent.md
    (에이전트가 logs/review/out_{k}.jsonl 을 쓴다. 중단 후 보충분은 codex_{k}.jsonl, 재검수 수정분은 qa_{k}.jsonl)
    python scripts/s09_review.py ingest                          → lb_review
    python scripts/s09_review.py report                          → 묶음별 판정 집계

네트워크를 쓰지 않는다. 외부 LLM API 도 부르지 않는다(세션 안 에이전트가 꾸러미 파일을 읽고 판정을 파일로 쓴다).

묶음 (lb_label 기준)
  A multi_diff      후보 행이 여럿이고 값이 다름 — 전부. 정답 행을 고른다
  B nf_other        못 찾음·원인 미분류 — 전부. 원인을 분류한다
  C nf_* · calc     못 찾음·규칙이 원인을 붙인 것 — 원인마다 최대 15건. 규칙의 원인 판정이 맞는지 본다
  D multi_same      후보 여럿·값 같음 — 50건. 정말 구분이 필요 없는지 본다
  E unique·struct   확정 라벨 — 무작위 400건(struct 200 · unique 200). 고른 행이 서식 항목과 같은 뜻인지 본다 → 라벨 정확도

꾸러미 한 건에는 서식 항목·공시 값(T, T-1)·DeepSearch 값, 그 필드가 있어야 할 재무제표(BS/IS)의 행 전부
(행 이름·위 머리줄·당기·전기 값), 후보 칸(상위 10), 규칙이 고른 칸을 담는다. 에이전트는 HTML 을 열 필요가 없다.
"""
import argparse
import csv
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import LOGS, connect, log, now  # noqa: E402

REVIEW = LOGS / "review"
C_REASONS = ["nf_form_diff", "nf_restate", "nf_sign", "nf_typo", "nf_ci_value", "nf_period", "nf_round", "nf_unit", "calc"]
VERDICTS = {
    "A": {"pick", "ambiguous", "form_error", "nested"},
    "B": {"cause"},
    "C": {"cause"},
    "D": {"harmless", "pick", "ambiguous", "nested"},
    "E": {"correct", "wrong", "unsure"},
}

AGENT_GUIDE = """# 정답 위치 라벨 검토 — 에이전트 안내

배경: 상장사가 거래소에 낸 '감사보고서 제출' 공시 본문(수기 입력)의 재무 값이 첨부 감사보고서(DRT 를 렌더링한 HTML)의 어느 칸에서
왔는지를 규칙으로 찾아 두었다(s08). 규칙으로 못 정했거나 표본 검수가 필요한 건을 판정한다. 공시 본문은 사람이 입력해서 드물게 틀린다.

입력: pack_{k}.jsonl 한 줄 = 한 건. 주요 키
  id · bucket(A~E) · corp · market(K 코스닥/Y 유가) · field_key · field_text(서식 항목 원문) · basis(con 연결/sep 별도/conpref 연결 있으면 연결)
  period(T 당해/T-1 직전) · form_value(공시 본문 값, 원) · form_values(T·T-1 둘 다) · same_as(본문에서 값이 같은 다른 필드) · ds_value(DeepSearch 값, 천원 반올림·재작성 섞임, 참고만)
  status·reason(규칙 결과) · pick(규칙이 고른 칸: doc/tbl/row/label/ctx/head/cell/col) · cands(후보 칸 상위 10)
  stmts: {문서: [{tbl, kind, title, unit, rows:[[row, label, head(귀속 머리줄 등), t값, t-1값]...]}]} — 금액은 표 원문이며 해당 표 단위(unit)를 적용한다.
판정 기준
  - 서식 항목의 뜻: con.* = 연결, main.* = 별도. 지배기업소유주지분순이익 = 당기순이익 중 지배기업 소유주 귀속분(총포괄이익 귀속이 아님).
    cap_impair.자기자본·자본총계[비지배지분 제외] = 지배기업 소유주지분. pretax_loss.자기자본[비지배지분 포함] = 자본총계.
    pretax_loss.법인세비용차감전계속사업손실·op_loss.영업손실 = 손실 크기(양수로 적음, 이익이면 '-').
  - 같은 값이 여러 칸에 있으면 재무제표 본문(재무상태표·손익계산서)의 그 항목 행을 우선한다. 해당 항목이 본문에 없으면 다른 표에서 확인 가능한 근거를 적는다.
출력: out_{k}.jsonl 에 한 건 한 줄(JSON), 입력 순서대로 빠짐없이
  {"id":…, "verdict":…, "pick":{"doc":"con|sep","tbl":n,"row":n}|null, "cause":…|null, "confidence":"high|medium|low", "note":"한국어 한 문장"}
  verdict
    A: "pick"(정답 행을 pick 에) · "ambiguous"(정말 못 가림) · "form_error"(공시 본문이 틀림 — cause 에 유형)
    B·C: "cause" — cause 는 form_typo(자릿수·숫자 오타) · form_sign(부호) · form_unit(단위) · form_other_item(다른 항목 값을 적음, 예: 총포괄이익) ·
         form_calc(문서 값으로 계산한 값, 예: 자본총계−비지배지분) · restated(직전 연도 재작성값) · period(다른 기간 값) · rounding(단위 반올림) ·
         definition(정의 차이, 예: 금융업 매출 = 여러 수익 합) · fx(외화) · parse_miss(값이 문서에 있는데 규칙이 못 찾음 — pick 에 위치) · unknown
         C 는 규칙 reason 과 같으면 note 에 "규칙과 같음", 다르면 이유를 적는다.
    D: "harmless"(어느 칸이든 값·뜻이 같아 검증 결과 같음) · "pick"(뜻으로 가려야 함 — pick 에 정답) · "ambiguous"(의미상 구분이 필요하지만 위치를 확인하지 못함)
    E: "correct" · "wrong"(pick 에 정답 행, 없으면 null) · "unsure"
    A·D 공통: "nested" — 중첩 표의 일치 행이 원문에서 확인되나 s08 표 번호가 없으면 cause="parse_miss", pick=null, note에 바깥 표·안쪽 표·행·기간을 적는다(0부터).
  confidence: high = 표만 보고 확실, medium = 그럴듯함, low = 추측. low 는 사람 검토 대상이 된다.
주의: 파일·DB 를 고치지 말 것(out 파일만 쓴다). 네트워크 금지. 추측으로 채우지 말고 모르면 unsure/unknown + low.
"""


def doc_of(cur, rno: str, basis: str):
    cur.execute("SELECT att_kind, att_rcp_no, att_dcm_no FROM au_attach WHERE rcept_no=%s AND status='ok' AND att_kind IN ('sep','con')",
                (rno,))
    d = {k: (r, m) for k, r, m in cur.fetchall()}
    if basis == "conpref":
        return [("con", d["con"])] if "con" in d else ([("sep", d["sep"])] if "sep" in d else [])
    if basis == "seppref":
        return [("sep", d["sep"])] if "sep" in d else ([("con", d["con"])] if "con" in d else [])
    return [(basis, d[basis])] if basis in d else []


def stmt_rows(cur, rcp: str, dcm: str, kind: str):
    cur.execute("""SELECT tbl_seq, stmt_kind, title, unit_raw FROM lb_stmt_table WHERE att_rcp_no=%s AND att_dcm_no=%s AND stmt_kind=%s
                   ORDER BY tbl_seq""", (rcp, dcm, kind))
    out = []
    for tbl, k, title, unit in cur.fetchall():
        cur.execute("""SELECT row_seq, label_raw, COALESCE(NULLIF(head_attr,''), ctx), text_t, text_t1 FROM lb_stmt_row
                       WHERE att_rcp_no=%s AND att_dcm_no=%s AND tbl_seq=%s ORDER BY row_seq""", (rcp, dcm, tbl))
        rows = [[r, (lab or "")[:60], (h or "")[:30], t or "", t1 or ""] for r, lab, h, t, t1 in cur.fetchall()]
        out.append({"tbl": tbl, "kind": k, "title": (title or "")[:60], "unit": unit or "", "rows": rows})
    return out


def select_items(cur, seed: int):
    rnd = random.Random(seed)
    items = []

    def fetch(where, args=()):
        cur.execute(f"SELECT rcept_no, field_key, period, status, reason FROM lb_label WHERE {where} ORDER BY rcept_no, field_key, period", args)
        return cur.fetchall()

    items += [("A", *r) for r in fetch("status='multi_diff'")]
    items += [("B", *r) for r in fetch("status='nf_other'")]
    for rs in C_REASONS:
        rows = fetch("status=%s", (rs,))
        items += [("C", *r) for r in rnd.sample(rows, min(15, len(rows)))]
    rows = fetch("status='multi_same'")
    items += [("D", *r) for r in rnd.sample(rows, min(50, len(rows)))]
    for st in ("struct", "unique"):
        rows = fetch("status=%s", (st,))
        items += [("E", *r) for r in rnd.sample(rows, min(200, len(rows)))]
    return items


def build_packet(cur, k: int, item) -> dict:
    bucket, rno, fk, per, status, reason = item
    cur.execute("""SELECT l.corp_cls, l.basis, l.stmt_expect, l.form_text, l.form_value, l.same_as, l.ds_value, l.pick_doc, l.pick_tbl,
                          l.pick_row, l.pick_label_raw, l.pick_ctx, l.pick_head, l.pick_cell_text, l.pick_col_period, l.n_cand_rows, f.corp_name
                   FROM lb_label l JOIN au_filing f USING (rcept_no) WHERE l.rcept_no=%s AND l.field_key=%s AND l.period=%s""", (rno, fk, per))
    (cls, basis, stexp, ftext, fval, same_as, dsv, pdoc, ptbl, prow, plab, pctx, phead, pcell, pcol, ncr, corp) = cur.fetchone()
    cur.execute("SELECT period, form_text FROM lb_label WHERE rcept_no=%s AND field_key=%s", (rno, fk))
    fvals = {p: t for p, t in cur.fetchall()}
    cur.execute("SELECT rcept_no_new FROM au_filing WHERE rcept_no=%s", (rno,))
    body = cur.fetchone()[0]
    cur.execute("SELECT MIN(item_raw) FROM au_body_field WHERE rcept_no=%s AND field_key=%s", (body, fk))
    item_raw = (cur.fetchone() or [""])[0] or ""
    cur.execute("""SELECT doc_kind, tbl_seq, stmt_kind, row_seq, col_period, label_raw, head_attr, cell_text, score, is_top
                   FROM lb_cand WHERE rcept_no=%s AND field_key=%s AND period=%s ORDER BY cand_seq LIMIT 10""", (rno, fk, per))
    cands = [{"doc": d, "tbl": t, "kind": s, "row": r, "col": c, "label": (lab or "")[:50], "head": (h or "")[:30],
              "cell": cell, "top": int(top or 0)} for d, t, s, r, c, lab, h, cell, sc, top in cur.fetchall()]
    stmts = {}
    for dk, (rcp, dcm) in doc_of(cur, rno, basis if basis in ("con", "sep", "conpref", "seppref") else "conpref"):
        stmts[dk] = stmt_rows(cur, rcp, dcm, stexp or "IS")
    return {"id": f"{k}:{rno}:{fk}:{per}", "bucket": bucket, "rcept_no": rno, "corp": corp, "market": cls, "field_key": fk,
            "field_text": item_raw, "basis": basis, "period": per, "form_value": ftext, "form_values": fvals,
            "same_as": same_as or "", "ds_value": str(dsv) if dsv is not None else "", "status": status, "reason": reason or "",
            "pick": {"doc": pdoc, "tbl": ptbl, "row": prow, "label": plab, "ctx": pctx, "head": phead, "cell": pcell, "col": pcol}
            if pdoc else None, "n_cand_rows": ncr, "cands": cands, "stmts": stmts}


def cmd_pack(a):
    conn = connect()
    cur = conn.cursor()
    items = select_items(cur, a.seed)
    REVIEW.mkdir(parents=True, exist_ok=True)
    (REVIEW / "README_agent.md").write_text(AGENT_GUIDE, encoding="utf-8")
    random.Random(a.seed).shuffle(items)
    items.sort(key=lambda x: x[0])                       # 묶음 순으로 두되 에이전트마다 고르게 나눈다
    parts = [[] for _ in range(a.agents)]
    for i, it in enumerate(items):
        parts[i % a.agents].append(it)
    for k, part in enumerate(parts, 1):
        with (REVIEW / f"pack_{k}.jsonl").open("w", encoding="utf-8") as f:
            for it in part:
                f.write(json.dumps(build_packet(cur, k, it), ensure_ascii=False, default=str) + "\n")
        log(f"pack_{k}.jsonl {len(part)}건 {dict(Counter(x[0] for x in part))}")
    log(f"모두 {len(items)}건 → {REVIEW}")


def read_jsonl(path):
    with path.open(encoding="utf-8-sig") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as e:
                raise SystemExit(f"{path.name}:{line_no}: 잘못된 JSON ({e})") from e
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                raise SystemExit(f"{path.name}:{line_no}: ID가 없거나 잘못됨")
            yield row


def read_reviews():
    packs = sorted(REVIEW.glob("pack_*.jsonl"))
    if not packs:
        raise SystemExit(f"검토 꾸러미가 없습니다: {REVIEW}")
    reviews = []
    keys = set()
    for pf in packs:
        packets = {}
        for packet in read_jsonl(pf):
            key = (packet["rcept_no"], packet["field_key"], packet["period"])
            if key in keys or packet["id"] in packets:
                raise SystemExit(f"{pf.name}: 중복 공시 필드 {packet['id']}")
            keys.add(key)
            packets[packet["id"]] = packet
        by_id = {}
        for prefix in ("out_", "codex_", "qa_"):
            path = pf.with_name(pf.name.replace("pack_", prefix, 1))
            if not path.exists():
                continue
            seen = set()
            for out in read_jsonl(path):
                rid = out["id"]
                if rid not in packets or rid in seen or ((rid in by_id) != (prefix == "qa_")):
                    raise SystemExit(f"{path.name}: 검토 대상과 일치하지 않는 ID {rid}")
                seen.add(rid)
                by_id[rid] = (out, path.name)
        missing = packets.keys() - by_id.keys()
        if missing:
            raise SystemExit(f"{pf.name}: 미완료 {len(missing)}건 (예: {min(missing)})")
        for rid, (out, source) in by_id.items():
            packet = packets[rid]
            if packet["bucket"] == "B" and out.get("verdict") == "unknown":
                out["verdict"] = "cause"  # 기존 Sonnet 파일은 일부 원인을 verdict에도 기록했다.
            if out.get("verdict") not in VERDICTS[packet["bucket"]] or out.get("confidence") not in {"high", "medium", "low"}:
                raise SystemExit(f"{source}: 판정 값 오류 {rid}")
            pick = out.get("pick")
            if pick is not None and (not isinstance(pick, dict) or pick.get("doc") not in {"con", "sep"} or
                                     any(type(pick.get(k)) is not int or pick[k] < 0 for k in ("tbl", "row"))):
                raise SystemExit(f"{source}: 위치 값 오류 {rid}")
            if out["verdict"] == "pick" and pick is None:
                raise SystemExit(f"{source}: 위치가 필요한 판정 {rid}")
            reviews.append((packet, out, source))
    return reviews


def cmd_ingest(a):
    reviews = read_reviews()
    reviewed_at = now()
    rows = []
    with connect() as conn, conn.cursor() as cur:
        for p, o, source in reviews:
            key = (p["rcept_no"], p["field_key"], p["period"])
            cur.execute("""SELECT status, form_text FROM lb_label WHERE rcept_no=%s AND field_key=%s AND period=%s""", key)
            if cur.fetchone() != (p["status"], p["form_value"]):
                raise SystemExit(f"꾸러미가 현재 라벨과 일치하지 않습니다: {p['id']}")
            pick = o.get("pick") or {}
            rows.append((*key, p["bucket"], p["status"], o["verdict"], pick.get("doc"), pick.get("tbl"),
                         pick.get("row"), o.get("cause"), o["confidence"], (o.get("note") or "")[:500], source, reviewed_at))
        cur.executemany("""REPLACE INTO lb_review (rcept_no, field_key, period, bucket, rule_status, verdict, pick_doc, pick_tbl, pick_row,
                                                  cause, confidence, note, source, reviewed_at)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", rows)
        conn.commit()
    log(f"lb_review {len(rows)}건 반영")


def export_human_review(path):
    rows = []
    for p, o, source in read_reviews():
        if o["confidence"] == "low" or o.get("cause") == "unknown" or o["verdict"] in {"ambiguous", "form_error", "wrong", "unsure"}:
            rule, pick = p.get("pick") or {}, o.get("pick") or {}
            rows.append((p["bucket"], p["rcept_no"], p["corp"], p["market"], p["field_key"], p["period"], p["form_value"],
                         p["status"], o["verdict"], o.get("cause"), o["confidence"],
                         rule.get("doc"), rule.get("tbl"), rule.get("row"), rule.get("label"),
                         pick.get("doc"), pick.get("tbl"), pick.get("row"), o.get("note"), source))
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(("bucket", "rcept_no", "corp", "market", "field_key", "period", "form_value", "rule_status", "verdict",
                         "cause", "confidence", "rule_doc", "rule_tbl", "rule_row", "rule_label", "review_doc", "review_tbl",
                         "review_row", "note", "source"))
        writer.writerows(sorted(rows, key=lambda r: r[:2] + r[4:6]))
    log(f"사람 검토 대상 {len(rows)}건 → {path}")


def cmd_report(a):
    conn = connect()
    cur = conn.cursor()
    cur.execute("SELECT bucket, verdict, confidence, COUNT(*) FROM lb_review GROUP BY 1,2,3 ORDER BY 1,2,3")
    agg = defaultdict(list)
    for b, v, c, n in cur.fetchall():
        agg[b].append((v, c, n))
    for b in sorted(agg):
        print(b, agg[b])
    cur.execute("SELECT bucket, cause, COUNT(*) FROM lb_review WHERE cause IS NOT NULL GROUP BY 1,2 ORDER BY 1,3 DESC")
    for r in cur.fetchall():
        print("  ", r)
    if a.human_csv:
        export_human_review(a.human_csv)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    p.add_argument("--agents", type=int, default=4)
    p.add_argument("--seed", type=int, default=7)
    sub.add_parser("ingest")
    sub.add_parser("report").add_argument("--human-csv", type=Path)
    a = ap.parse_args()
    {"pack": cmd_pack, "ingest": cmd_ingest, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main()
