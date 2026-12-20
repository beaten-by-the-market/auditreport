"""Find the audit issued for the closing date of the prior period."""

import json
import re
from datetime import date, timedelta
from decimal import Decimal

from lxml import html

from _common import LOGS, LIST_URL, Http, Keys, att_from_html, fetch_doc, gz, log, main_url, parse_report_nm, read_env
from documents import ROWS, fiscal_ends
from s05_attach import KINDS, pick
from s08_label import FIELDS, label_parts, parse_num

CACHE = LOGS / "review" / "prior"
DIRECT_ACCOUNTS = {
    "assets": r"자산(?:총계|합계)",
    "liabilities": r"부채(?:총계|합계)",
    "equity": r"자본(?:총계|합계)",
    "equity_parent": r"(?:지배기업|지배회사|지배주주).*(?:지분|자본)",
    "non_controlling": r"비지배(?:주주)?지분(?:총계|합계)?",
    "capital": r"자본금|납입자본",
    "revenue": r"매출(?:액)?",
    "op_income": r"(?:연결)?영업(?:이익|손실|손익)(?:\((?:손실|손익|이익)\))?",
    "pretax": r"(?:연결)?법인세(?:비용)?차감전(?:계속(?:사업|영업))?(?:순)?(?:이익|손실|손익)(?:\((?:손실|손익|이익)\))?",
    "net_income": r"(?:연결)?당기순(?:이익|손실|손익)(?:\((?:손실|손익|이익)\))?",
}


def direct_value(document, field_key, period):
    """Use only a distinct, directly titled account value under a known period header."""
    field = FIELDS.get(field_key)
    if not field:
        return None
    _, expected, account, loss_size, _ = field
    return direct_account_value(document, account, expected, period, loss_size)


def direct_account_value(document, account, expected, period, loss_size=False):
    if not document or account not in DIRECT_ACCOUNTS:
        return None
    root = html.fragment_fromstring(document["markup"], create_parent=True)
    values = {}
    for table in document["tables"]:
        if table["kind"] != expected and not (expected == "IS" and table["kind"] == "CI"):
            continue
        if not table["scale"]:
            continue
        nodes = root.xpath('.//table[@data-review-table=$key]', key=table["key"])
        for node in nodes:
            for row in node.xpath(ROWS):
                cells = row.xpath("./td|./th")
                if not cells:
                    continue
                label = " ".join(cells[0].text_content().split())
                norm = label_parts(label)[2]
                if (account == "equity_parent" and "비지배" in norm) or not re.fullmatch(DIRECT_ACCOUNTS[account], norm):
                    continue
                for cell in cells[1:]:
                    if cell.get("data-review-period") != period:
                        continue
                    text = cell.text_content().strip()
                    raw = Decimal(0) if account == "non_controlling" and text in ("-", "–", "—") else parse_num(text)
                    if raw is not None and (not loss_size or raw < 0):
                        amount = abs(raw) if loss_size else raw
                        values[amount * table["scale"]] = {"label": label, "table": table["key"]}
    if len(values) != 1:
        return None
    amount, location = next(iter(values.items()))
    return {"amount": format(amount, "f"), **location}


def compare_directly(case, prior, current):
    previous = direct_value(prior, case["field_key"], "T")
    if not previous or case["form_number"] is None:
        return None
    shown = direct_value(current, case["field_key"], "T-1")
    filed = Decimal(case["form_number"])
    return {"prior": previous, "current": shown,
            "matches_prior": Decimal(previous["amount"]) == filed,
            "matches_current": Decimal(shown["amount"]) == filed if shown else None}


class PriorAudits:
    def __init__(self, cur, fetch=False):
        self.cur = cur
        self.http = Http(delay=0.8, timeout=20, tries=2) if fetch else None
        self.keys = Keys(read_env()) if fetch else None

    def find_for_review(self, corp, closing, before, scope):
        source = self.find(corp, closing, before, scope)
        if source:
            return {**source, "scope": scope}
        if scope != "con":
            return None
        separate = self.find(corp, closing, before, "sep")
        if not separate or separate["source"] != "exchange":
            return None
        # A missing download alone does not establish that the issuer filed only separate statements.
        self.cur.execute("""SELECT a.status, EXISTS (
                              SELECT 1 FROM au_body_field b
                              WHERE b.rcept_no=f.rcept_no_new AND b.tbl_kind='con' AND b.value_num IS NOT NULL
                            )
                            FROM au_filing f JOIN au_attach a USING (rcept_no)
                            WHERE f.rcept_no=%s AND a.att_kind='con'""", (separate["rno"],))
        if self.cur.fetchone() == ("absent", 0):
            return {**separate, "scope": "sep", "separate_only": True}
        return None

    def find(self, corp, closing, before, scope):
        """Check the report's own closing date and prefer the latest version available on the filing date."""
        self.cur.execute("""SELECT f.rcept_no, f.rcept_dt, a.att_rcp_no, a.att_dcm_no, a.url, d.html_gz
                            FROM au_filing f JOIN au_attach a USING (rcept_no)
                            JOIN au_attach_doc d USING (att_rcp_no, att_dcm_no)
                            WHERE f.corp_code=%s AND f.subject='self' AND f.rcept_dt BETWEEN %s AND %s
                              AND (a.att_date IS NULL OR a.att_date='' OR a.att_date <= %s)
                              AND a.att_kind=%s AND a.status='ok' AND d.status='ok'
                            ORDER BY f.rcept_dt DESC, f.rcept_no DESC""",
                         (corp, closing.strftime("%Y%m%d"), before, before, scope))
        seen = set()
        for rno, received, rcp, dcm, url, blob in self.cur.fetchall():
            if (rcp, dcm) in seen:
                continue
            seen.add((rcp, dcm))
            if fiscal_ends(blob)[:1] == [closing]:
                return {"rno": rno, "date": received, "url": url, "blob": blob, "source": "exchange",
                        "rcp": rcp, "dcm": dcm}
        meta = CACHE / f"{corp}_{closing}_{scope}_{before}.json"
        if meta.exists():
            stored = json.loads(meta.read_text(encoding="utf-8"))
            if stored:
                blob = meta.with_suffix(".html.gz").read_bytes()
                if fiscal_ends(blob)[:1] == [closing]:
                    return {**stored, "blob": blob}
            if stored or not self.http:
                return None
        if self.http is None:
            return None
        try:
            result = self.retrieve(corp, closing, before, scope)
        except (RuntimeError, ValueError) as exc:
            log(f"전년도 원문 수집 실패 {corp} {closing} {scope} ({type(exc).__name__})")
            return None
        if result:
            CACHE.mkdir(parents=True, exist_ok=True)
            meta.with_suffix(".html.gz").write_bytes(result["blob"])
            meta.write_text(json.dumps({k: v for k, v in result.items() if k != "blob"}, ensure_ascii=False),
                            encoding="utf-8")
        return result

    def listing(self, corp, start, end, kind):
        while True:
            result = self.http.get(LIST_URL, params={"crtfc_key": self.keys.cur, "corp_code": corp,
                "bgn_de": start, "end_de": end, "pblntf_detail_ty": kind, "sort": "date", "sort_mth": "desc",
                "last_reprt_at": "N", "page_count": 100}).json()
            if result["status"] != "020":
                break
            self.keys.rotate()
        if result["status"] == "013":
            return []
        if result["status"] != "000" or result.get("total_page", 1) > 1:
            raise RuntimeError(f"OpenDART 목록 상태 {result['status']}")
        return result["list"]

    def retrieve(self, corp, closing, before, scope):
        start = closing.strftime("%Y%m%d")
        current_date = date(int(before[:4]), int(before[4:6]), int(before[6:8]))
        # Limit the archive lookup to the prior closing year's normal reporting season.
        end = min(current_date, closing + timedelta(days=180)).strftime("%Y%m%d")
        if end <= start:
            return None
        for kind, source_type in (("I001", "exchange"), ("F002" if scope == "con" else "F001", "standalone"),
                                  ("C001", "registration")):
            for entry in self.listing(corp, start, end, kind):
                rno, received = entry["rcept_no"], entry["rcept_dt"]
                if kind == "I001":
                    filing = parse_report_nm(entry["report_nm"])
                    if not filing or filing["subject"] != "self":
                        continue
                if kind == "C001" and "증권신고서" not in entry["report_nm"]:
                    continue
                if source_type != "standalone":
                    options = [item for item in att_from_html(self.http.get(main_url(rno)).text)
                               if KINDS.get("".join(item["name"].split())) == scope
                               and (not item["date"] or item["date"] <= before)]
                    if not options:
                        continue
                    latest = pick(options)
                    url = latest["url"]
                else:
                    url = main_url(rno)
                _, raw = fetch_doc(self.http, self.http.get(url).text)
                if not raw:
                    continue
                blob = gz(raw)
                if fiscal_ends(blob)[:1] == [closing]:
                    return {"rno": rno, "date": received, "url": url, "blob": blob,
                            "source": source_type, "rcp": None, "dcm": None}
        return None
