"""원본 Yoo HTML(ZIP) 대비 개선판(yoo_html/2026-12-matching)의 변경 내역 페이지를 만든다.
원래 코드를 관리하던 사람이 '어느 파일의 어느 함수가 왜 바뀌었는지'를 위에서부터 찾아갈 수 있게:
  1) 폴더 트리(바뀐 파일·새 파일 표시)  2) 파일별 주제 요약  3) 주제별 전/후 코드
Usage: python -X utf8 build_changes.py
출력: yoo_html/2026-12-matching/guide/changes.html, guide/assets/changes-data.js"""
import difflib, html as h, json, re, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ZIP = ROOT / "yoo_html" / "audit_report_verifier_restored_txt변환+kospi삭제.zip"
NEW = ROOT / "yoo_html" / "2026-12-matching"
GUIDE = NEW / "guide"

# 주제: 원래 개발자가 '무엇 때문에 바뀌었나'로 찾아갈 수 있게, 함수 이름마다 직접 지정한다(이름 추측 대신)
TOPIC_LIST = [
    ("module", "공통 모듈 연결", "두 시장 화면이 같은 계정 매칭 규칙을 쓰도록 audit-matching.js(YooMatching, 화면에서는 YM)를 불러오고, 원래 함수는 KQ_BASE·KP_BASE에 보관한 뒤 덮어씁니다. 모듈의 상수(공시 항목 이름)도 여기에 둡니다."),
    ("name", "계정 이름 규칙(정규표현식)", "번호·띄어쓰기·주석 번호를 지우고 계정명을 비교하는 규칙과, 계정별로 인정하는 표기 목록입니다."),
    ("select", "계정 행 고르기", "재무제표 행 목록을 만들어 공통 모듈의 resolve로 대응 행을 고릅니다. 후보가 여럿이면 위치·구간으로 하나를 정합니다."),
    ("sign", "손익 부호", "손익의 부호를 표 안의 계산(매출총이익 − 판관비, 영업손익 ± 영업외 항목, 세전 − 법인세, 당기순손익 − 비지배)으로 먼저 정하고, 계산할 수 없으면 '손실' 표기·괄호·손실을 양수로 적는 구간을 봅니다. '손실(이익)' 표기에서 계산도 안 되고 부호만 다르면 확인 필요로 둡니다."),
    ("check", "검산", "자산 = 부채 + 자본처럼 재무제표 안의 숫자끼리 맞는지 확인합니다(공시 금액은 쓰지 않음)."),
    ("attrib", "지배주주 순이익 귀속·합산", "당기순이익의 지배기업 몫을 귀속 구간에서 찾고, 계속·중단영업 합산과 비지배 몫 0 판단을 합니다. 전체 귀속 칸이 빈 기간은 계속영업 귀속의 지배 몫을 쓰고, 귀속 구간이 두 번 나와 금액이 다른 기간은 자본변동표 '당기순이익' 줄의 지배 소계로 맞는 쪽을 가립니다."),
    ("equity", "자본변동표", "자본변동표를 열 × 줄 격자로 읽어 자본금과 지배주주 순이익의 근거로 쓰고, 근거 칸을 화면에 표시합니다."),
    ("history", "과거 사업연도 비교", "공시 본문의 직전 연도 값은 올해 감사보고서의 전기 열과 비교하고(작년 감사보고서·작년 공시 값은 참고), 하단 검증표의 과거 값은 그 해 '감사보고서 제출' 공시와 대조합니다. 과거 감사보고서를 결산일로 고르며, 합병 전 스팩 보고서를 구분합니다."),
    ("unit", "하단 단위서식", "자본잠식률·3개년 손실률·5개년 영업손실 표의 금액을 상단에서 찾은 계정으로 다시 쓰고 비율을 계산합니다."),
    ("finance", "금융업 예외", "여러 수익을 더해야 하는 금융업 매출액을 자동 확정하지 않습니다."),
    ("read", "재무제표·표 읽기", "제목이 표 밖 문단에 있는 재무제표, 이어지는 표, 병합 머리글, 당기·전기 열(기수 오기·빈 머리글 보정), 단위를 읽습니다."),
    ("compare", "상단 비교 판정", "공시값과 감사보고서 값을 비교해 일치·불일치·확인 필요를 정합니다(기간별 판정, 원문 검산 경고, 단위 보정)."),
    ("view", "근거 표시·화면", "결과를 누르면 근거 칸을 강조하고, 자본변동표·별도 보고서로 넘어가는 처리와 입력칸·안내 카드 등 화면 요소입니다."),
    ("etc", "기타", "버전 표기, 구분 주석 등 동작에 영향이 없는 변경입니다."),
]
TOPIC_ORDER = [k for k, _, _ in TOPIC_LIST]
TOPIC_META = {k: (n, d) for k, n, d in TOPIC_LIST}
NAME_TOPIC = {}
for _topic, _names in {
    "module": "YooMatching PRETAX NET PARENT_NET PARENT_EQUITY NCI CAPITAL REVENUE OPERATING YM KQ_BASE KP_BASE",
    "name": "parent nonControlling comprehensiveTotal notAttribution perShare ownerHeader partHeader netHeader netRule netExclude pretaxRule operatingRule aliases stripNote stripPrefix label numericText statementPattern statementKey isNoteTitle stripNoteRef",
    "select": "valueKey fromCandidates headerTotal resolve netNamesOf KQ_ROWS drtRows KQ_FIELD resolveDrtField resolveDrtFieldRaw findDrtField findDrtByAliases resolveParentEquity kpStatementRows kpResolve kpResolveRaw resolveReportLine comparisonStatement",
    "sign": "firstNetLine signedFields signedAmount lossSectionSign",
    "check": "balanceCheck balanceFailedColumns balanceDetail subtract withinCoarseUnit KQ_BAL kqBalanceOk KP_BAL kpBalanceOk",
    "attrib": "zeroNciByComprehensive parentFromComprehensive splitParent",
    "equity": "seText seNumeric seWord equityTable seDate equityEnds equityNetRows capitalFromEquity parentFromEquity zeroNciByEquityChanges KQ_EQ kqEquityChanges kqPlace kpColIndex kpColKey kpEquityChanges equityStatementTable",
    "history": "fiscalDates NO_PRIOR_PERIOD isPeriodPlaceholder hasNoPriorPeriod yearsBefore expectedClosing pickReport sameClosing companyIdentity HISTORY_UNIT HISTORY_AGE historyKeyFor historyName historyData historyCorp historyLookup historySame historyNames KQ_FISCAL_LOOSE reportDates reportEnds kqPeriodCheck kqPeriodReason kqIsSpac kqHistoryCtx kqHistorySource kqHistoryMerge kqHistoryApply kqHistoryKey priorFor priorFilesChanged addPriorReport togglePriorSepOnly clearPriorFiles renderPriorList resetAll kqNoPrior kqReferenceText readDraftPeriod kpPeriodIssue kpReportDates kpAddPrior kpIsSpac kpPriorFor priorWorkbookChanged kpTogglePriorSepOnly kpClearPriors kpRenderPriors switchReport kpHistoryCtx kpHistorySource kpHistoryMerge KP_FISCAL",
    "unit": "lossRate isRefixingApplied KQ_UNIT_SPEC KQ_ACCT KQ_ACCT_NAME unitRawById kqHasCon kqUnitAccount kqUnitInfo kqUnitAccountResult kqUnitAccountResultBase kqNumberOrDash kqUnitCalc kqImpairmentSuspect verifyUnitForms unitDrtRefs KP_UNIT kpUnitAccount unitValidation kpUnitValidationBase",
    "finance": "financiallyStructured",
    "read": "kqFirstRowsText extractStmts KQ_META tableColumnMeta pickPeriodValue KQ_FX detectStatementUnit reportScope kqPrecedingPeriodRows kqPeriodColsWithBlankHeader KP_STMT_NAME KP_SHEET sheetRows rowLabel kpFirstText KP_RANGES findStatementRanges KP_FX statementUnit KP_PERIODS kpPeriodColumns statementAmounts",
    "compare": "kqInfo kqCompare verifyAll kqAmount kpJudge kpSource comparisonResult kpCompareBase",
    "view": "renderViewerHeader kpEvidence showEvidence markEvidenceRow renderStatement markUnitEvidence showUnitEvidence",
}.items():
    for _n in _names.split():
        NAME_TOPIC[_n] = _topic
# 이름이 없는 작은 수정은 내용으로 고른다
TEXT_TOPIC = [
    ("module", r"audit-matching\.js"),
    ("history", r"disclosure-values|historyCorp|historyStatus|과거 공시|draftPeriod|DraftPeriod|결산기간"),
    ("equity", r"자본변동표|equity"),
    ("unit", r"unitValidation|UNIT_|단위서식"),
    ("view", r"<style|evidence|Evidence|guide/index\.html|selectedStmt|renderStatement|<input|<label|<button|class="),
    ("etc", r"Version|<title>"),
]


# 원본 코드 중간을 직접 고친 작은 수정: 내용 → (주제, 설명)
EDIT_NOTES = [
    (r"Version 26\.12", "etc", "버전 표기: 'Version 26.11 · 베타 버전' → 'Version 26.12 · 계정 매칭 개선판'."),
    (r"\.prior-bar\{", "history", "과거 감사보고서(엑셀) 목록 표시용 서식(prior-bar, prior-chip)을 추가했습니다."),
    (r'src="\./audit-matching\.js"', "module", "공통 계정 매칭 모듈(audit-matching.js)과 과거 공시 값 데이터(disclosure-values.js)를 불러옵니다."),
    (r'id="prior-bar"', "history", "검증 실행 버튼 위에 '과거 감사보고서 추가'(여러 개 선택) 버튼과 목록을 넣었습니다."),
    (r"S\.draftPeriod=d\.period", "history", "공시 초안에서 읽은 결산기간을 S.draftPeriod로 보관합니다(과거 연도 비교에 사용)."),
    (r"function readDraftPeriod", "history", "공시 초안 표에서 결산기간 시작일·종료일(당기·직전)을 읽는 함수를 추가했습니다."),
    (r"let period;|period=readDraftPeriod|unitForms,period\}", "history", "초안 읽기(HTML·XLSX) 결과에 결산기간(period)을 함께 돌려줍니다."),
    (r"당\\s\*기\|전\\s\*기|!norms\[0\]&&hasNote", "read", "'당 기'처럼 띄어 쓴 열 머리글과, 첫 칸이 빈 머리글 행도 열 머리글로 인정합니다."),
    (r"miss\?\(r\?\.reason", "compare", "'값 없음' 항목에도 판정 사유(예: 직전 결산기간 없음)를 보여 줍니다."),
    (r"no_prior_period", "history", "직전 결산기간이 없는 공시(첫 결산)는 '비교 대상 없음'으로 표시합니다."),
    (r"result\.refs\[0\]\?\.stmt==='SE'", "equity", "하단 표의 근거가 자본변동표면 자본변동표 탭의 해당 칸을 강조합니다."),
    (r"equityStatementTable\(rows,range\)", "equity", "자본변동표 탭은 모든 열이 보이는 표로 그립니다(근거 칸을 열 문자로 찾기 위해)."),
    (r"const evKind=", "view", "근거가 별도 보고서·자본변동표에 있으면 그 보고서와 탭으로 이동해 칸을 강조합니다."),
    (r"names\[evKind\]", "view", "근거 설명 문구에 실제 근거가 있는 보고서·자본변동표 줄 이름을 적습니다."),
    (r"if\(viewerMode!=='financial'\)return;const comp", "view", "근거가 다른 보고서(별도)에 있을 때도 칸 강조가 동작하도록 조건을 고쳤습니다."),
    (r"hasNoPriorPeriod", "history", "공시 서식의 직전 결산기간이 비어 있으면(첫 결산) 직전 비교를 제외합니다."),
    (r"guide/index\.html", "view", "시작 화면에 안내서(설명) 카드를 추가했습니다."),
    (r"아래 덧붙인 코드 블록으로 바뀜", "module", "원본 스크립트 끝(</script>)을 닫고 개선 코드 블록을 이어 붙였습니다."),
]


def edit_note(text):
    for pattern, topic, note in EDIT_NOTES:
        if re.search(pattern, text):
            return topic, note
    return None, None


def leading_comment(lines):
    """정의 바로 위·첫머리의 주석을 설명으로 쓴다."""
    out = []
    for ln in lines:
        s = ln.strip()
        if re.match(r"(//|/\*|\*)", s):
            s = re.sub(r"^(/\*\*?|//+|\*/?)\s*", "", s).rstrip("*/ ").strip()
            s = re.sub(r"^─+\s*|\s*─+$", "", s)
            if s:
                out.append(s)
        elif out or s:
            break
    return " ".join(out)[:400]


def classify(name, text):
    base = (name or "").split(".")[-1]
    if base in NAME_TOPIC:
        return NAME_TOPIC[base]
    for key, pattern in TEXT_TOPIC:
        if re.search(pattern, text):
            return key
    return "etc"


# ── JS 함수 본문 잘라내기(문자열·주석·정규식 안의 괄호는 건너뜀: 대략적) ──
def match_brace(src, start):
    depth, i, n = 0, start, len(src)
    quote = None
    while i < n:
        c = src[i]
        if quote:
            if c == "\\":
                i += 2; continue
            if c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        elif src.startswith("//", i):
            j = src.find("\n", i); i = n if j < 0 else j; continue
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2); i = n if j < 0 else j + 2; continue
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


DEF_RE = re.compile(r"(?m)(?:^|[;}\s])(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(|^\s*([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?function\b")


def original_functions(src):
    """원본 소스에서 함수 이름 → (시작 줄, 본문 줄들)"""
    out = {}
    for m in DEF_RE.finditer(src):
        name = m.group(1) or m.group(2)
        brace = src.find("{", m.end())
        if brace < 0:
            continue
        end = match_brace(src, brace)
        if end < 0:
            continue
        start = src.rfind("\n", 0, m.start() + 1) + 1
        line = src.count("\n", 0, start) + 1
        body = src[start:end + 1]
        if body.count("\n") > 600:
            body = "\n".join(body.split("\n")[:600]) + "\n… (이하 생략)"
        out.setdefault(name, (line, body))
    return out


def top_level_segments(lines, offset, level=0):
    """덧붙인 블록을 최상위 정의 단위로 자른다. 정의 바로 위 주석 줄은 함께 묶는다."""
    text = "\n".join(lines)
    starts = []
    depth, pos = 0, 0
    line_start = [0]
    for ln in lines:
        line_start.append(line_start[-1] + len(ln) + 1)
    # 줄마다 시작 시점의 괄호 깊이
    depths, quote, i = [], None, 0
    for k, ln in enumerate(lines):
        depths.append(depth)
        j = 0
        while j < len(ln):
            c = ln[j]
            if quote:
                if c == "\\": j += 2; continue
                if c == quote and quote != "`": quote = None
                elif c == "`" and quote == "`": quote = None
            elif c in "'\"`": quote = c
            elif ln.startswith("//", j): break
            elif c == "{": depth += 1
            elif c == "}": depth = max(0, depth - 1)
            j += 1
        if quote and quote in "'\"":
            quote = None
    for k, ln in enumerate(lines):
        if depths[k] == level and re.match(r"\s*(?:async\s+)?function\s+\w|\s*(?:const|let|var)\s+\w|\s*\w[\w.]*\s*=\s*(?:async\s+)?function|\s*\w[\w.]*\s*=\s*\(|\s*(?:document|window)\.|\s*for\s*\(|\s*Object\.assign", ln):
            # 위쪽 주석 줄 포함
            s = k
            while s > 0 and depths[s - 1] == level and re.match(r"\s*(//|/\*|\*)", lines[s - 1]) and (not starts or s - 1 > starts[-1]):
                s -= 1
            if not starts or s > starts[-1]:
                starts.append(s)
    if not starts or starts[0] != 0:
        starts.insert(0, 0)
    segs = []
    for a, b in zip(starts, starts[1:] + [len(lines)]):
        chunk = lines[a:b]
        if not "".join(chunk).strip():
            continue
        name = None
        for ln in chunk:
            m = re.match(r"\s*(?:async\s+)?function\s+([\w$]+)|\s*(?:const|let|var)\s+([\w$]+)|\s*([\w$][\w$.]*)\s*=", ln)
            if m and not re.match(r"\s*(//|/\*|\*)", ln):
                name = next(x for x in m.groups() if x)
                break
        segs.append({"name": name, "start": offset + a + 1, "lines": chunk})
    return segs


def file_changes(path, old_text, new_text):
    a, b = old_text.splitlines(), new_text.splitlines()
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    funcs = original_functions(old_text)
    changes = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        added = b[j1:j2]
        if tag in ("insert", "replace") and len(added) > 40:
            if tag == "replace" and i2 > i1:
                changes.append({"topic": "module", "kind": "edit", "name": None, "desc": "원본 스크립트 끝(</script>)을 닫고 개선 코드 블록을 이어 붙였습니다.", "before": "\n".join(a[i1:i2]), "before_line": i1 + 1,
                                "after": "(아래 덧붙인 코드 블록으로 바뀜)", "after_line": j1 + 1, "added": 0, "removed": i2 - i1})
            # 덧붙인 큰 블록: 정의 단위로 나눠, 원본에 같은 이름이 있으면 '덮어씀'
            for seg in top_level_segments(added, j1):
                name = seg["name"]
                base = name.split(".")[-1] if name else None
                orig = funcs.get(base) if base else None
                text = "\n".join(seg["lines"])
                kind = "override" if orig else "add"
                changes.append({"topic": classify(base or "", text), "kind": kind, "name": name, "desc": leading_comment(seg["lines"]),
                                "before": orig[1] if orig else "", "before_line": orig[0] if orig else None,
                                "after": text, "after_line": seg["start"]})
        else:
            ctx_a0, ctx_b0 = max(0, i1 - 2), max(0, j1 - 2)
            before = "\n".join(a[ctx_a0:i2 + 2]) if tag != "insert" else "\n".join(a[ctx_a0:i1 + 2])
            after = "\n".join(b[ctx_b0:j2 + 2])
            text = "\n".join(added) + "\n" + "\n".join(a[i1:i2])
            name = None
            for ln in added:
                m = re.search(r"function\s+([\w$]+)", ln)
                if m:
                    name = m.group(1); break
            if not name:
                for ln in a[i1:i2] or a[max(0, i1 - 30):i1][::-1]:
                    m = re.search(r"function\s+([\w$]+)", ln)
                    if m:
                        name = m.group(1); break
            topic, note = edit_note("\n".join(added) + "\n" + "\n".join(a[i1:i2]))
            changes.append({"topic": topic or classify(name or "", text), "kind": "edit", "name": name, "desc": note or "",
                            "before": before, "before_line": ctx_a0 + 1, "after": after, "after_line": ctx_b0 + 1,
                            "added": len(added), "removed": i2 - i1})
    for c in changes:
        for key in ("before", "after"):
            if len(c[key]) > 60000:
                c[key] = c[key][:60000] + "\n… (이하 생략)"
    return changes


def module_sections(text):
    """새 파일 audit-matching.js: 정의 단위로 나눠 주제를 붙인다(전은 없음)."""
    lines = text.splitlines()
    out = []
    # 모듈은 즉시 실행 함수 안에 정의가 있으므로 한 단계 안쪽을 기준으로 자른다
    for seg in top_level_segments(lines, 0, level=1):
        body = "\n".join(seg["lines"])
        out.append({"topic": classify(seg["name"] or "", body), "kind": "add", "name": seg["name"], "desc": leading_comment(seg["lines"]), "before": "", "before_line": None,
                    "after": body, "after_line": seg["start"]})
    return out


MODULE_NOTE = {
    "module": "공통 모듈 본체: 두 시장 화면이 함께 쓰는 계정 매칭 규칙입니다. 화면 쪽 코드는 이 모듈의 resolve를 호출합니다.",
}


def build():
    z = zipfile.ZipFile(ZIP)
    orig = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    cur = {}
    for p in NEW.rglob("*"):
        if p.is_file():
            cur[p.relative_to(NEW).as_posix()] = p
    files = []
    for path in sorted(set(orig) | set(cur)):
        if path.startswith("guide/"):
            continue
        entry = {"path": path}
        if path in orig and path not in cur:
            entry["status"] = "removed"
        elif path not in orig:
            data = cur[path].read_bytes()
            twin = path[:-3] + ".txt" if path.endswith(".js") else None
            if twin and twin in orig and orig[twin] == data:
                entry["status"] = "restored"
                entry["note"] = f"원본 ZIP의 {twin.split('/')[-1]}와 내용이 같습니다. 원본 HTML이 .js로 불러오므로 확장자만 되돌렸습니다."
            elif path == "audit-matching.js":
                entry["status"] = "new"
                entry["note"] = "새 공통 모듈. 두 시장 화면이 같은 계정 매칭 규칙(이름·위치·검산·합산·자본변동표·과거 공시 대조)을 쓰도록 분리했습니다."
                entry["changes"] = module_sections(data.decode("utf-8"))
            elif path.startswith("disclosure-history/disclosure-values"):
                entry["status"] = "data"
                entry["note"] = "새 데이터. 2021~2026년 '감사보고서 제출' 공시의 서식 값(과거 사업연도 대조용). 화면은 window.YOO_DISCLOSURE_VALUES로 읽습니다." + (" (.txt는 같은 내용의 배포용 사본)" if path.endswith(".txt") else "")
            else:
                entry["status"] = "new"
        else:
            data = cur[path].read_bytes()
            if data == orig[path]:
                entry["status"] = "same"
            else:
                entry["status"] = "modified"
                try:
                    entry["changes"] = file_changes(path, orig[path].decode("utf-8"), data.decode("utf-8"))
                except UnicodeDecodeError:
                    entry["note"] = "바이너리 파일"
        files.append(entry)
    guide_count = sum(1 for p in cur if p.startswith("guide/"))
    files.append({"path": "guide/", "status": "doc", "folder": True,
                  "note": f"새 안내서 폴더(파일 {guide_count}개). 검증로직, 로직이 잡지 못하는 유형, 엑셀 로직 보완 사항, (참고) 과거 공시오타 사례, 이 변경 내역 페이지입니다. 검증 동작과는 무관합니다."})
    # 주제 요약
    summary = {}
    for f in files:
        for c in f.get("changes", []):
            s = summary.setdefault(c["topic"], {"files": set(), "count": 0, "lines": 0})
            s["files"].add(f["path"]); s["count"] += 1; s["lines"] += c["after"].count("\n") + 1
    topics = [{"key": k, "name": TOPIC_META[k][0], "desc": TOPIC_META[k][1], "files": sorted(summary[k]["files"]),
               "count": summary[k]["count"], "lines": summary[k]["lines"]} for k in TOPIC_ORDER if k in summary]
    data = {"files": files, "topics": topics, "zip": ZIP.name}
    (GUIDE / "assets").mkdir(parents=True, exist_ok=True)
    (GUIDE / "assets" / "changes-data.js").write_text("window.YooChanges=" + json.dumps(data, ensure_ascii=False) + ";\n", encoding="utf-8")
    counts = {}
    for f in files:
        counts[f["status"]] = counts.get(f["status"], 0) + 1
    print("files", counts, "topics", [(t["name"], t["count"]) for t in topics])
    return data, counts


if __name__ == "__main__":
    build()


def write_page(data):
    """changes.html: 두괄식 요약 → 덮어쓴 원본 함수 → 주제별 요약 → 폴더 트리·상세"""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from guide_pages import shell, ASSET_VERSION
    files = {f["path"]: f for f in data["files"]}
    n = lambda path, kind=None: sum(1 for c in files.get(path, {}).get("changes", []) if kind is None or c["kind"] == kind)
    restored = [f["path"] for f in data["files"] if f["status"] == "restored"]
    overrides = [(f["path"], c) for f in data["files"] for c in f.get("changes", []) if c["kind"] == "override"]
    topic_name = {t["key"]: t["name"] for t in data["topics"]}
    rows = "".join(
        f"<tr><td>{h.escape(p)}</td><td><code>{h.escape(c['name'])}</code></td><td class='num'>{c['before_line']}</td><td class='num'>{c['after_line']}</td>"
        f"<td>{h.escape(topic_name.get(c['topic'], c['topic']))}</td><td>{h.escape(c.get('desc') or '')[:140]}</td>"
        f"<td><a href='#change-detail' data-open='{h.escape(p)}' data-fn='{h.escape(c['name'])}'>전/후 보기</a></td></tr>"
        for p, c in overrides)
    topics = "".join(
        f"<tr><td><b>{h.escape(t['name'])}</b></td><td>{h.escape(t['desc'])}</td><td>{', '.join(h.escape(x) for x in t['files'])}</td><td class='num'>{t['count']}</td></tr>"
        for t in data["topics"])
    content = f"""<div class="intro"><h1>원본 코드 변경 내역</h1></div>
<section class="guide-section" id="overview"><h2>요약</h2>
<p>원본은 <code>{h.escape(data['zip'])}</code>(Version 26.11 · 베타 버전), 개선판은 <code>yoo_html/2026-12-matching</code>(Version 26.12 · 계정 매칭 개선판)입니다.</p>
<ul class="change-summary">
<li><b>고친 원본 파일은 3개뿐입니다.</b> <code>kosdaq.html</code>, <code>kospi.html</code>, <code>main.html</code>. 원본 코드 중간을 직접 고친 곳은 작습니다(코스닥 {n('kosdaq.html','edit')}곳, 유가 {n('kospi.html','edit')}곳, 시작 화면 {n('main.html','edit')}곳).
대부분은 각 파일 끝에 <b>개선 코드 블록을 덧붙이고, 원본 함수를 같은 이름으로 다시 정의(덮어쓰기)</b>하는 방식입니다. 원래 함수는 <code>KQ_BASE</code>·<code>KP_BASE</code>에 보관해 필요하면 불러 씁니다.</li>
<li><b>계정 매칭 규칙은 새 파일 하나로 모았습니다.</b> <code>audit-matching.js</code>(전역 이름 <code>YooMatching</code>, 화면에서는 <code>YM</code>)를 두 시장 화면이 함께 씁니다. 핵심 진입점은 <code>resolve(항목, 행 목록, 기본 별칭, 사용자 별칭, 숫자 해석, 문맥)</code>입니다.</li>
<li><b>새 데이터 1개:</b> <code>disclosure-history/disclosure-values.js</code> — 2021~2026년 '감사보고서 제출' 공시의 서식 값(과거 사업연도 대조용).</li>
<li><b>확장자 복원 {len(restored)}개:</b> 원본 ZIP에는 .txt로만 들어 있던 파일을 원본 HTML이 부르는 .js 이름으로 되돌렸습니다(내용은 .txt와 바이트 단위로 같음).</li>
<li><b>설정 파일은 그대로입니다.</b> DataPoint 매핑, 시장조치 규칙, 분기 매출 데이터, 관리자 화면은 바꾸지 않았습니다.</li>
<li><code>guide/</code>는 새 안내서(설명 페이지)이고 검증 동작과는 무관합니다.</li>
</ul>
<p class="small">읽는 순서 추천: ① 아래 '덮어쓴 원본 함수' 표 → ② <code>audit-matching.js</code>의 <code>resolve</code> → ③ 주제별 변경.</p></section>
<section class="guide-section" id="tree"><h2>폴더와 파일</h2>
<p class="body-copy">폴더에서 파일을 고르면 아래에 그 파일의 변경이 주제별로 나오고, 항목을 펼치면 <b>전(원본)</b>과 <b>후(개선판)</b> 코드가 나란히 보입니다. 회색 파일은 원본과 같습니다.</p>
<div class="change-layout"><nav id="change-tree" class="change-tree" aria-label="폴더 트리"></nav><div id="change-detail" class="change-detail"></div></div></section>

<section class="guide-section" id="overrides"><h2>덮어쓴 원본 함수 ({len(overrides)}개)</h2>
<p class="body-copy">원본에 있던 함수 중 개선 코드 블록에서 같은 이름으로 다시 정의한 것입니다. 실행 시에는 개선판 함수가 쓰입니다. '전/후 보기'를 누르면 원본 함수와 새 함수를 나란히 보여 줍니다.</p>
<div class="table-wrap"><table class="change-table"><thead><tr><th>파일</th><th>함수</th><th>원본 행</th><th>개선판 행</th><th>주제</th><th>설명</th><th></th></tr></thead><tbody>{rows}</tbody></table></div></section>
<section class="guide-section" id="topics"><h2>주제별 변경</h2>
<div class="table-wrap"><table class="change-table"><thead><tr><th>주제</th><th>무엇을 바꿨나</th><th>파일</th><th>변경 수</th></tr></thead><tbody>{topics}</tbody></table></div></section>
<script src="assets/changes-data.js?v={ASSET_VERSION}"></script><script src="assets/changes.js?v={ASSET_VERSION}" defer></script>"""
    nav = [("overview", "요약"), ("tree", "폴더와 파일"), ("overrides", "덮어쓴 원본 함수"), ("topics", "주제별 변경")]
    page = shell("감시자 원본코드 변경내역", "감시자 원본코드 변경내역", nav, content).replace('class="guide"', 'class="guide guide-wide"', 1)
    (GUIDE / "changes.html").write_text(page, encoding="utf-8")
    print("page", GUIDE / "changes.html", "overrides", len(overrides))


if __name__ == "__main__":
    write_page(json.loads((GUIDE / "assets" / "changes-data.js").read_text(encoding="utf-8").split("=", 1)[1].rstrip().rstrip(";")))
