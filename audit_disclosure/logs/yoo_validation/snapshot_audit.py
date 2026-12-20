"""Prepare a local validation snapshot using the reports already stored in MySQL."""
import concurrent.futures
from collections import Counter, defaultdict
from datetime import datetime
import gzip
import json
from pathlib import Path
import sys

from prepare_section import TITLE, WORK, convert
from _common import connect, ungz
from s04_parse import parse_body
from s08_label import Doc


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def convert_stored(task):
    key, blob, scope, output = task
    doc = Doc(ungz(blob), tuple(key.split("_")), scope)
    tables = {t.seq: (t.kind, t.unit, t.ccy, t.title_src, t.part) for t in doc.tables if t.kind in TITLE}
    return convert((key, blob, tables), output)


def historical_fields(blob):
    values = defaultdict(dict)
    for row in parse_body(ungz(blob))[0]:
        key, period, num, raw = (row[name] for name in ("field_key", "period", "value_num", "value_text"))
        if row["tbl_kind"] not in ("con", "main", "cap_impair", "pretax_loss", "op_loss", "impairment"):
            continue
        if num is not None:
            raw = format(num.normalize(), "f")
        if raw and (num is not None or raw in ("-", "–", "—") or any(x in key for x in ("리픽싱", "결산기간", "50", "지주"))):
            values[key][period] = raw
    return values


def main(output):
    output.mkdir(parents=True, exist_ok=True)
    reports = output / "reports_section"
    reports.mkdir(exist_ok=True)
    base = {f["id"]: f for f in json.loads((WORK / "filings.json").read_text(encoding="utf-8"))}
    documents = json.loads((WORK / "documents.json").read_text(encoding="utf-8"))

    with connect() as connection, connection.cursor() as db:
        db.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        db.execute("SELECT NOW(6)")
        recorded_at = str(db.fetchone()[0])
        db.execute("""
            SELECT f.rcept_no, f.rcept_no_new, f.corp_code, f.corp_name, f.corp_cls, f.rcept_dt, f.stock_code,
                   a.att_kind, a.status, a.att_rcp_no, a.att_dcm_no, a.att_date, d.status
            FROM au_filing f JOIN au_attach a USING (rcept_no)
            LEFT JOIN au_attach_doc d ON d.att_rcp_no=a.att_rcp_no AND d.att_dcm_no=a.att_dcm_no
            WHERE f.is_final=1 AND f.subject='self' AND f.corp_cls IN ('Y','K')
            ORDER BY f.rcept_no, a.att_kind
        """)
        documents_used = {}
        updated = {}
        for fid, body, corp, name, market, date, stock, scope, status, rcp, dcm, received, stored in db.fetchall():
            f = updated.setdefault(fid, dict(id=fid, body=body, corp=corp, name=name, market=market, date=str(date), stock=stock, docs={}, fields={}))
            key = f"{rcp}_{dcm}" if rcp and dcm else None
            if status == "ok" and stored != "ok":
                status = "not_stored"
            f["docs"][scope] = dict(status=status, key=key, received=str(received) if received else None)
            if key and scope in ("con", "sep") and status == "ok":
                documents_used[key] = (scope, market)
        print("snapshot", recorded_at, "filings", len(updated), "audit attachments", len(documents_used), flush=True)

        supplemental = [f for fid, f in updated.items() if fid not in base and any(d["status"] == "ok" for d in f["docs"].values())]
        body_ids = sorted({f["body"] for f in supplemental if f["body"]})
        body_rows = {}
        for start in range(0, len(body_ids), 100):
            batch = body_ids[start:start + 100]
            db.execute("SELECT rcept_no, html_gz FROM au_body WHERE status='ok' AND rcept_no IN (" + ",".join(["%s"] * len(batch)) + ")", batch)
            for body, blob in db.fetchall():
                body_rows[body] = historical_fields(blob)
        for fid, f in updated.items():
            if fid in base:
                f["fields"] = base[fid]["fields"]
            else:
                f["fields"] = body_rows.get(f["body"], {})
        print("additional filings with saved bodies", len(body_rows), flush=True)

        todo = []
        for key in documents_used:
            saved = reports / (key + ".json.gz")
            if saved.exists():
                doc = json.loads(gzip.decompress(saved.read_bytes()))
                documents[key] = dict(dates=doc["dates"], parsed="<TABLE>" in doc["xml"], error=None)
            elif key not in documents or not any((WORK / folder / (key + ".json.gz")).is_file() for folder in ("reports_section", "reports")):
                todo.append(key)

        with concurrent.futures.ProcessPoolExecutor(max_workers=8) as pool:
            for start in range(0, len(todo), 120):
                batch = [tuple(key.split("_")) for key in todo[start:start + 120]]
                db.execute("SELECT att_rcp_no,att_dcm_no,html_gz FROM au_attach_doc WHERE status='ok' AND (att_rcp_no,att_dcm_no) IN ("
                           + ",".join(["(%s,%s)"] * len(batch)) + ")", sum(batch, ()))
                tasks = [(f"{r}_{d}", blob, documents_used[f"{r}_{d}"][0], reports) for r, d, blob in db.fetchall()]
                for key, dates, parsed, error in pool.map(convert_stored, tasks, chunksize=6):
                    documents[key] = dict(dates=dates, parsed=parsed, error=error)
                print("attachments prepared", min(start + 120, len(todo)), "/", len(todo), flush=True)

        db.execute("SELECT att_rcp_no,att_dcm_no,file_seq,file_kind,status FROM au_attach_file")
        files = [dict(document=f"{r}_{d}", index=n, scope=scope, status=status) for r,d,n,scope,status in db.fetchall()]
        db.execute("SELECT att_rcp_no,att_dcm_no FROM au_attach_doc WHERE status='ok'")
        saved_documents = {f"{r}_{d}" for r,d in db.fetchall()}

    # Keep present-day review scope stable. Include historical submissions with at least one stored audit attachment.
    filings = [f for fid, f in updated.items() if fid in base or any(d["status"] == "ok" for d in f["docs"].values())]
    referenced = {d["key"] for f in filings for d in f["docs"].values() if d["status"] == "ok" and d["key"]}
    write_json(output / "filings.json", filings)
    write_json(output / "documents.json", documents)
    write_json(output / "snapshot.json", {
        "recorded_at": recorded_at,
        "prepared_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "filings_by_year": dict(Counter(f["date"][:4] for f in filings)),
        "stored_audit_attachments": {k: {"scope": info[0], "market": info[1]} for k, info in documents_used.items()},
        "stored_documents_not_referenced": sorted(saved_documents - referenced),
        "files": files,
    })


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
