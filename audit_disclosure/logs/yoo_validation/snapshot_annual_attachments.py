"""Export the audit XML attachments already stored by the periodic-report collector."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import gzip
import json
from pathlib import Path
import re
import sys

from pymysql.cursors import SSCursor
from lxml import etree
from prepare_section import connect
from snapshot_audit import write_json

ROOT = Path(__file__).resolve().parents[3]


def strict_xml(xml):
    return etree.fromstring(xml.encode("utf-8"), etree.XMLParser(resolve_entities=False, no_network=True))


def prepare_xml(xml):
    try:
        strict_xml(xml)
        return xml, "strict"
    except etree.XMLSyntaxError:
        # DART sometimes leaves angle-bracketed Korean text or a literal ampersand in notes.
        xml = re.sub(r"<[/]?\s*[가-힣][^<>\r\n]*>", lambda m: m[0].replace("<", "&lt;").replace(">", "&gt;"), xml)
        xml = re.sub(r"&(?!amp;|lt;|gt;|apos;|quot;|#[0-9]+;|#x[0-9A-Fa-f]+;)", "&amp;", xml)
    try:
        strict_xml(xml)
        return xml, "escaped_text"
    except etree.XMLSyntaxError:
        doc = etree.fromstring(xml.encode("utf-8"), etree.XMLParser(recover=True, resolve_entities=False, no_network=True))
        if doc is None:
            return xml, "failed"
        normalized = etree.tostring(doc, encoding="unicode")
        try:
            strict_xml(normalized)
        except etree.XMLSyntaxError:
            return xml, "failed"
        return normalized, "recovered_markup"


def prepare_file(path):
    raw = json.loads(gzip.decompress(path.read_bytes()))
    if "preparation" in raw:
        return path.stem.removesuffix(".json"), raw["preparation"]
    xml, status = prepare_xml(raw["xml"])
    raw.update(xml=xml, preparation=status)
    temp = path.with_suffix(".tmp")
    temp.write_bytes(gzip.compress(json.dumps(raw, ensure_ascii=False).encode("utf-8"), compresslevel=2))
    temp.replace(path)
    return path.stem.removesuffix(".json"), status


def prepare_files(output):
    inventory = output / "inventory.json"
    listed = json.loads(inventory.read_text(encoding="utf-8"))
    with ProcessPoolExecutor(max_workers=6) as pool:
        statuses = dict(pool.map(prepare_file, (output / "reports_section").glob("*.json.gz"), chunksize=12))
    for item in listed["audit_reports"]:
        item["preparation"] = statuses[item["key"]]
    write_json(inventory, listed)
    print("XML preparation", {status: list(statuses.values()).count(status) for status in set(statuses.values())})


def main(corpus):
    output = corpus / "annual"
    reports = output / "reports_section"
    reports.mkdir(parents=True, exist_ok=True)
    market_by_filing = {}
    with (ROOT / "dart_collect/logs/targets_20251201_20261130.csv").open(encoding="utf-8-sig") as stream:
        market_by_filing = {r["rcept_no"]: r["corp_cls"] for r in csv.DictReader(stream)}
    market_by_corp = {r["corp"]: r["market"] for r in json.loads((corpus / "filings.json").read_text(encoding="utf-8"))}
    filings, documents, unclassified, chosen = {}, {}, [], []
    with connect() as connection, connection.cursor(SSCursor) as cursor:
        cursor.execute("""
            SELECT f.rcept_no, f.corp_code, f.corp_name, f.rcept_dt, f.period_end,
                   x.file_seq, x.file_name, x.body_gz
            FROM dart_periodic.pr_filing f JOIN dart_periodic.pr_filing_xml x USING(rcept_no)
            WHERE f.doc_class='annual' AND x.is_main=0
            ORDER BY f.rcept_no,x.file_seq
        """)
        for fid, corp, name, date, period, sequence, filename, blob in cursor:
            key = f"{fid}_{sequence}"
            xml = gzip.decompress(blob).decode("utf-8", errors="replace") if blob else ""
            marker = re.search(r"<DOCUMENT-NAME\b[^>]*>([^<]+)</DOCUMENT-NAME>", xml[:4000])
            kind = "".join(marker[1].split()) if marker else ""
            if kind not in ("감사보고서", "연결감사보고서"):
                unclassified.append({"id": fid, "file": filename, "kind": kind})
                continue
            market = market_by_filing.get(fid) or market_by_corp.get(corp)
            scope = "con" if kind == "연결감사보고서" else "sep"
            # File sequence remains unique even if an annual report includes an amended attachment for the same scope.
            f = dict(id=f"{fid}-{sequence}", parentFiling=fid, corp=corp, name=name, market=market or "K", date=str(date), docs={scope: {"key": key, "status": "ok"}})
            filings[key] = f
            documents[key] = {"dates": [str(period)] if period else [], "parsed": True}
            chosen.append({"key": key, "market": market, "scope": scope, "filename": filename})
            path = reports / (key + ".json.gz")
            if not path.exists():
                path.write_bytes(gzip.compress(json.dumps({"xml": xml, "dates": documents[key]["dates"]}, ensure_ascii=False).encode("utf-8"), compresslevel=2))
    write_json(output / "filings.json", list(filings.values()))
    write_json(output / "documents.json", documents)
    write_json(output / "inventory.json", {"audit_reports": chosen, "unclassified": unclassified})
    print("annual audit attachments", len(filings), "unclassified", len(unclassified), "market unavailable", sum(not a["market"] for a in chosen))
    prepare_files(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--prepare-existing", action="store_true")
    args = parser.parse_args()
    if args.prepare_existing:
        prepare_files(args.snapshot.resolve() / "annual")
    else:
        main(args.snapshot.resolve())
