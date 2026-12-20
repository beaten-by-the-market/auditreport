import collections
import concurrent.futures
import gzip
import json
import sys
from pathlib import Path

from lxml import etree
from lxml import html
import pymysql

sys.path[:0] = ["audit_disclosure/scripts", "audit_disclosure/review"]
from _common import connect, ungz
from documents import fiscal_ends
from s08_label import walk_blocks

WORK = Path("audit_disclosure/logs/yoo_validation")
DOCS = WORK / "reports"
TITLE = {"BS":"재무상태표", "IS":"손익계산서", "CI":"포괄손익계산서", "CE":"자본변동표", "CF":"현금흐름표"}

def convert(task):
    key, blob, tables = task
    file = DOCS / (key + ".json.gz")
    try:
        root = html.document_fromstring(ungz(blob))
        body = root.find("body")
        document = etree.Element("DOCUMENT")
        section = etree.SubElement(etree.SubElement(document, "BODY"), "SECTION-1")
        etree.SubElement(section, "TITLE").text = "재무제표"
        sheet = []
        section_kind = None
        last_seq = max(tables, default=-1)
        seq = -1
        pending = []
        dates = [str(d) for d in fiscal_ends(blob)]
        for kind, node in walk_blocks(body if body is not None else root):
            if kind == "text":
                compact = "".join(node.split())
                if len(compact) <= 180:
                    pending.append(node)
                continue
            seq += 1
            if seq > last_seq: break
            spec = tables.get(seq)
            if not spec:
                pending.clear()
                continue
            stmt, unit, ccy, title_source, part = spec
            if stmt != section_kind:
                if section_kind:
                    etree.SubElement(section, "PGBRK")
                if title_source != "table":
                    etree.SubElement(section,"P").text = TITLE[stmt]
                section_kind = stmt
                sheet.append({"A":TITLE[stmt]})
                if stmt == "BS":
                    sheet.append({"A":" / ".join(dates)})
                if unit:
                    sheet.append({"A":"(단위: "+{1:"원",1000:"천원",1000000:"백만원"}.get(unit,"원")+")"})
            for paragraph in pending[-4:]:
                etree.SubElement(section, "P").text = paragraph
            pending.clear()
            if unit and ccy != "FX":
                etree.SubElement(section,"P").text = "(단위: "+{1:"원",1000:"천원",1000000:"백만원"}.get(unit,"원")+")"
            elif ccy == "FX":
                etree.SubElement(section,"P").text = "(단위: 외화)"
            table = etree.SubElement(section, "TABLE")
            group = None
            current_tag = None
            for tr in node.xpath("./thead/tr|./tbody/tr|./tr|./tfoot/tr"):
                tag = "THEAD" if tr.getparent().tag == "thead" else "TBODY"
                if tag != current_tag:
                    current_tag = tag
                    group = etree.SubElement(table, tag)
                new_row = etree.SubElement(group,"TR")
                flat = {}
                col = 0
                for td in tr.xpath("./td|./th"):
                    txt = " ".join(td.text_content().split())
                    cell = etree.SubElement(new_row, td.tag.upper())
                    cell.text = txt
                    for name in ("colspan","rowspan"):
                        val = td.get(name)
                        if val and val.isdigit() and int(val)>1:
                            cell.set(name.upper(),val)
                    if txt and col<26:
                        flat[chr(65+col)] = txt
                    col += int(td.get("colspan","1")) if td.get("colspan","1").isdigit() else 1
                if flat:
                    sheet.append(flat)
        obj = {"xml":etree.tostring(document,encoding="unicode"),"sheet":sheet,"dates":dates}
        file.write_bytes(gzip.compress(json.dumps(obj,ensure_ascii=False).encode("utf8"),compresslevel=2))
        return key, dates, len(section)>1, None
    except Exception as e:
        return key, [], False, str(e)

def main():
    DOCS.mkdir(parents=True,exist_ok=True)
    by_doc = collections.defaultdict(dict)
    filings = {}
    with connect() as connection, connection.cursor() as cur:
        cur.execute("""SELECT rcept_no, rcept_no_new, corp_code, corp_name, corp_cls, rcept_dt, stock_code
                       FROM au_filing WHERE is_final=1 AND subject='self' AND corp_cls IN ('Y','K')
                       AND rcept_dt BETWEEN '20240101' AND '20261231' ORDER BY rcept_no""")
        for rno,body,corp,name,market,date,stock in cur:
            filings[rno] = dict(id=rno,body=body,corp=corp,name=name,market=market,date=str(date),stock=stock,docs={},fields={})
        cur.execute("""SELECT a.rcept_no,a.att_kind,a.status,a.att_rcp_no,a.att_dcm_no,a.att_date
                       FROM au_attach a JOIN au_filing f USING(rcept_no)
                       WHERE f.is_final=1 AND f.subject='self' AND f.corp_cls IN ('Y','K')
                       AND f.rcept_dt BETWEEN '20240101' AND '20261231'""")
        for rno,kind,status,r,d,dt in cur:
            filings[rno]["docs"][kind] = dict(status=status,key=f"{r}_{d}" if r and d else None,received=str(dt) if dt else None)
        cur.execute("""SELECT DISTINCT f.rcept_no,b.field_key,b.period,b.value_num,b.value_text
                       FROM au_filing f JOIN au_body_field b ON b.rcept_no=f.rcept_no_new
                       WHERE f.is_final=1 AND f.subject='self' AND f.corp_cls IN ('Y','K')
                         AND f.rcept_dt BETWEEN '20240101' AND '20261231'
                         AND b.tbl_kind IN ('con','main','cap_impair','pretax_loss','op_loss','impairment')
                         AND (b.value_num IS NOT NULL OR b.field_key LIKE '%%리픽싱%%' OR b.field_key LIKE '%%결산기간%%'
                              OR b.field_key LIKE '%%50%%' OR b.field_key LIKE '%%지주%%')
                         AND b.period IN ('T','T-1','T-2','T-3','T-4','')""")
        for rno,key,period,num,raw in cur:
            if num is not None:
                raw = format(num.normalize(),'f')
            if raw:
                filings[rno]["fields"].setdefault(key,{})[period] = raw
        wanted = {d['key'] for f in filings.values() for d in f['docs'].values() if d['status']=='ok' and d['key']}
        cur.execute("""SELECT att_rcp_no,att_dcm_no,tbl_seq,stmt_kind,unit_scale,ccy,title_src,part_no
                       FROM lb_stmt_table WHERE stmt_kind IN ('BS','IS','CI','CE','CF') ORDER BY att_rcp_no,att_dcm_no,tbl_seq""")
        for r,d,seq,*spec in cur:
            key=f"{r}_{d}"
            if key in wanted:
                by_doc[key][seq] = spec
    (WORK/"filings.json").write_text(json.dumps(list(filings.values()),ensure_ascii=False),encoding="utf8")
    print("filings",len(filings),"attachments",len(wanted),"indexed",len(by_doc),flush=True)
    meta = {}
    todo = []
    for key in sorted(wanted):
        saved=DOCS / (key+".json.gz")
        if saved.exists():
            obj=json.loads(gzip.decompress(saved.read_bytes()))
            meta[key]=dict(dates=obj["dates"],parsed="<TABLE>" in obj["xml"],error=None)
        else:
            todo.append(key)
    with concurrent.futures.ProcessPoolExecutor(max_workers=6) as pool, connect() as c, c.cursor() as q:
        for start in range(0,len(todo),120):
            batch=todo[start:start+120]
            keys=[tuple(key.split("_")) for key in batch]
            q.execute("SELECT att_rcp_no,att_dcm_no,html_gz FROM au_attach_doc WHERE status='ok' AND (att_rcp_no,att_dcm_no) IN ("+",".join(["(%s,%s)"]*len(keys))+")",sum(keys,()))
            tasks=[(f"{r}_{d}",blob,by_doc.get(f"{r}_{d}",{})) for r,d,blob in q]
            for key, dates, parsed, err in pool.map(convert,tasks,chunksize=6):
                meta[key]=dict(dates=dates,parsed=parsed,error=err)
            if start%600==0:
                print("converted",len(meta),flush=True)
    # Audit statements already downloaded for pre-list dates or pre-IPO periods in the review cache.
    cache = Path("audit_disclosure/logs/review/prior")
    fallback = []
    for f in cache.glob("*.json"):
        obj=json.loads(f.read_text(encoding="utf8"))
        source=f.with_suffix(".html.gz")
        if not obj or not source.exists():
            continue
        corp,closing,scope,as_of=f.stem.split("_")
        # Prospectus or standalone sources have no exchange attachment number; use the cache name.
        key=obj["rcp"]+"_"+obj["dcm"] if obj.get("rcp") and obj.get("dcm") else "prior_"+f.stem
        if key not in meta:
            from s08_label import Doc
            blob=source.read_bytes()
            audit=Doc(ungz(blob),(obj.get("rcp"),obj.get("dcm")),scope)
            tables={t.seq:[t.kind,t.unit,t.ccy,t.title_src,t.part] for t in audit.tables if t.kind in TITLE}
            _,dates,parsed,err=convert((key,blob,tables))
            meta[key]=dict(dates=dates,parsed=parsed,error=err)
        fallback.append(dict(corp=corp,closing=closing,scope=scope,key=key,received=str(obj["date"]),
                             source=obj.get("source"),as_of=as_of))
    (WORK/"documents.json").write_text(json.dumps(meta,ensure_ascii=False),encoding="utf8")
    (WORK/"cached_prior.json").write_text(json.dumps(fallback,ensure_ascii=False),encoding="utf8")
    print("completed",len(meta),"parsed",sum(x["parsed"] for x in meta.values()),"cached",len(fallback),flush=True)

if __name__=="__main__":
    main()
