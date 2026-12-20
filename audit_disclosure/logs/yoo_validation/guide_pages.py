"""Render the staff guide and reusable inline source comparisons."""
import html as h
import json
import re
from pathlib import Path

from guide_inventory import REFERENCE_TOPICS, label_evidence
from guide_render import PALETTE, srcdoc

WORK = Path(__file__).resolve().parent
NAV = {
    "common": "보고서와 열", "totals": "재무상태표 총계", "equity_parent": "비지배지분 제외 자본", "capital": "자본금",
    "revenue": "매출액", "operating": "영업손익", "pretax": "세전 계속사업손익", "net": "당기순이익",
    "parent": "지배주주 순이익", "prior": "직전·과거 연도", "unit": "하단 검증표",
}
LEADS = {
    "common": "공시가 연결인지 별도인지 확인한 뒤, 같은 범위의 보고서에서 결산일과 금액 단위를 확인합니다.",
    "totals": "재무상태표에서 자산·부채·자본의 총계를 찾고, 자산총계가 부채총계와 자본총계의 합과 맞는지 확인합니다.",
    "capital": "자본금 행을 먼저 찾습니다. 그 행이 없으면 보통주자본금이나 납입자본을 확인합니다. 납입자본과 금액이 다르면 주석에서 실제 자본금을 확인합니다.",
    "revenue": "손익계산서 상단의 매출액·매출·영업수익 행을 확인합니다. 금융업 공시가 여러 수익의 합계라면 회사가 밝힌 산식을 확인합니다.",
    "operating": "손익계산서의 영업이익·영업손실·영업손익을 같은 항목으로 봅니다. 하단 영업손실 표는 해당 범위의 영업손익에서 손실의 크기를 가져옵니다.",
    "pretax": "법인세를 빼기 전의 계속사업손익을 확인합니다. 손익계산서에 전체와 계속사업 금액이 모두 있으면 계속사업 행을 씁니다.",
    "net": "해당 사업연도의 당기순이익 합계를 찾습니다. 당기순이익 합계가 귀속 구간의 머리줄에 표시되는 서식도 있습니다.",
    "parent": "당기순이익 아래에서 지배기업에 돌아가는 몫을 확인합니다. 같은 이름이 총포괄이익 아래에도 나올 수 있으므로 두 행이 속한 구간을 봅니다.",
    "equity_parent": "연결 재무상태표의 지배기업 귀속 자본을 우선 사용합니다. 그 행이 없으면 확인한 자본총계에서 비지배지분만 찾아 뺍니다.",
    "prior": "공시 본문의 직전 사업연도 값은 올해 첨부 감사보고서의 전기 비교수치와 대조합니다. 하단 검증표의 과거 값은 그 해에 낸 '감사보고서 제출' 공시의 당기 값과 대조합니다.",
    "unit": "하단 표는 위에서 확인한 계정을 다시 씁니다. 비율은 금액을 검증한 뒤 공시의 분자와 분모로 계산합니다.",
}
DIAGRAMS = {
    "totals": (
        ("자산총계", "=", "부채총계", "+", "자본총계"),
        "유동자산 합계처럼 재무상태표 중간에 나오는 소계는 총계 검산에 쓰지 않습니다.",
    ),
    "parent": (
        ("당기순이익 합계", "→", "당기순이익의 귀속", "→", "지배기업 몫"),
        "계속영업·중단영업 두 줄로 표시되면 지배기업 몫을 계산하고, 비지배기업 몫까지 더해 당기순이익 합계를 검산합니다.",
    ),
    "equity_parent": (
        ("비지배지분 제외 자기자본", "=", "자본총계", "−", "비지배지분"),
        "공시가 비지배지분 포함을 요구하면 자본총계를 그대로 씁니다.",
    ),
}


def case_evidence(case):
    topic = case["group"] if case["back"] == "separate.html" else None
    state, label = label_evidence(case["new"], topic)
    tag = f'<strong class="matched-label">{h.escape(label)}</strong>' if label else ""
    return f'<div class="label-summary"><span>{h.escape(state)}</span>{tag}</div>'


# 안내서를 다시 만들 때마다 서식·스크립트를 새로 받도록 주소에 버전을 붙인다(브라우저 캐시 때문에 옛 파일을 쓰지 않게)
ASSET_VERSION = __import__("time").strftime("%Y%m%d%H%M")


def links(prefix):
    return (f'<link rel="stylesheet" href="{prefix}assets/vendor/modern-normalize.css">'
            f'<link rel="stylesheet" href="{prefix}assets/guide.css?v={ASSET_VERSION}">'
            f'<script src="{prefix}assets/guide.js?v={ASSET_VERSION}" defer></script>')


def page_header(prefix):
    return f"""<a class="skip-link" href="#content">본문으로 이동</a>
<header class="site-header"><div class="header-inner">
<a class="site-title" href="{prefix}index.html">감사보고서 검증 안내서</a>
<nav class="header-links"><a class="header-link" href="{prefix}changes.html">감시자 원본코드 변경내역</a>
<a class="header-link" href="{prefix}../main.html">검증 도구 열기 ↗</a></nav>
</div></header>"""


def shell(title, active, nav, content, market_filter=False):
    primary = []
    for url, name in (("index.html", "검증로직"), ("separate.html", "로직이 잡지 못하는 유형"),
                      ("excel.html", "엑셀 로직 보완 사항"), ("typos.html", "(참고) 과거 공시오타 사례")):
        current = ' aria-current="page"' if name == active else ""
        primary.append(f'<a href="{url}"{current}>{name}</a>')
    # 세 번째 값이 있으면 회사 수를 '(n사)'로 붙인다(시장 필터에 따라 화면 스크립트가 고쳐 씀)
    anchors = "".join(f'<a href="#{item[0]}">{h.escape(item[1])}'
                      + (f' <span class="nav-count" data-nav-count="{item[0]}">({item[2]}사)</span>' if len(item) > 2 and item[2] is not None else "")
                      + '</a>' for item in nav)
    market = """<label class="market-filter" for="case-market">시장
<select id="case-market" data-case-market-filter>
<option value="">전체</option><option value="Y">유가</option><option value="K" selected>코스닥</option>
</select></label>""" if market_filter else ""
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{h.escape(title)} · 감사보고서 검증 안내서</title>{links("")}</head><body>
{page_header("")}
<div class="shell"><aside class="sidebar"><div class="sidebar-inner">
{market}
<nav class="page-nav" aria-label="안내서 메뉴">{"".join(primary)}</nav>
<nav class="section-nav" aria-label="이 페이지 목차">{anchors}</nav>
</div></aside><main id="content" class="guide">{content}
<footer class="small">디자인 참고 <a href="https://github.com/just-the-docs/just-the-docs/blob/main/docs/layout/layout.md">Just the Docs</a> ·
<a href="https://design-system.service.gov.uk/components/details/">GOV.UK Design System</a> ·
<a href="assets/vendor/modern-normalize.LICENSE.txt">modern-normalize 라이선스</a></footer></main></div></body></html>"""


def comparison(case):
    left_markup, left_css = case["left"]
    reports = case["reports"]
    marks = set(case["found_left"]) | set(case["found_right"])
    buttons = "".join(
        f'<button type="button" data-mark="{n}" style="--badge:{PALETTE[(n - 1) % len(PALETTE)]}">{h.escape(text)}</button>'
        for n, text in case["legend"] if n in marks
    )
    report_tabs = ""
    if len(reports) > 1:
        report_tabs = '<div class="report-tabs" role="group" aria-label="첨부 문서 선택">' + "".join(
            f'<button type="button" data-tab aria-pressed="{str(i == 0).lower()}">{h.escape(title)}</button>'
            for i, (title, _, _, _) in enumerate(reports)
        ) + "</div>"
    frames = "".join(
        f'<iframe data-report data-labels="{" ".join(map(str, found))}" data-focus="{min(found) if found else ""}" title="{h.escape(title)}" '
        f'loading="lazy" sandbox="allow-same-origin" {"hidden" if i else ""} srcdoc="{srcdoc(markup, css)}"></iframe>'
        for i, (title, markup, css, found) in enumerate(reports)
    )
    if not reports:
        frames = '<p class="frame-note">이 사례의 첨부 재무제표를 보관본에서 표시할 수 없습니다.</p>'
    context = f'<span class="pane-context">{h.escape(reports[0][0])}</span>' if len(reports) == 1 else ""
    controls = f'<div class="comparison-bar" role="group" aria-label="근거 행으로 이동">{buttons}</div>' if buttons else ""
    return f"""<div class="comparison">{controls}<div class="panes">
<section class="pane" aria-label="공시 본문"><div class="pane-head">공시 본문</div>
<iframe data-form data-focus="{min(case["found_left"]) if case["found_left"] else ""}" title="{h.escape(case["company"])} 공시 본문" loading="lazy" sandbox="allow-same-origin" srcdoc="{srcdoc(left_markup, left_css)}"></iframe>
</section><section class="pane" aria-label="첨부 감사보고서">
<div class="pane-head">첨부 감사보고서 {context}</div>{report_tabs}{frames}</section></div></div>"""


def example_body(case):
    return f"""<p class="example-short">{h.escape(case["explain"])}</p>
<div class="case-topline">{case_evidence(case)}<a class="source-link" href="{case["href"]}">전체 원문 비교 열기 ↗</a></div>
{comparison(case)}"""


def examples(built, group, skip=None, page="index.html", open_first=False):
    items = [case for case in built if case["back"] == page and case["group"] == group and case["slug"] != skip]
    content = "".join(
        f'<details class="example" data-case-market="{case["market"]}"{" open" if index == 0 and open_first else ""}><summary>{h.escape(case["title"])}</summary>'
        f'<div class="example-inner">{example_body(case)}</div></details>'
        for index, case in enumerate(items)
    )
    return f'<div class="examples">{content}</div>' if content else ""


def diagram(account):
    if account == "prior":
        return """<div class="table-scroll"><table class="reference-table">
<caption>예를 들어 2026년 접수 공시(2025년 결산)라면</caption>
<thead><tr><th scope="col">공시 칸</th><th scope="col">대조 대상</th><th scope="col">다를 때</th></tr></thead>
<tbody><tr><th scope="row">당해(2025년)</th><td>올해 첨부 감사보고서의 계정 행(당기 열)</td><td>불일치</td></tr>
<tr><th scope="row">공시 본문의 직전(2024년)</th><td>올해 첨부 감사보고서의 같은 계정 행(전기 열)</td><td>불일치. 2024년 결산 감사보고서와 2025년 접수 공시의 값은 참고로 함께 표시</td></tr>
<tr><th scope="row">하단 표의 과거 기간(직전 2024년 포함)</th><td>그 해 접수 '감사보고서 제출' 공시의 당기 값</td><td>그 해 감사보고서의 당기 값(직전 칸은 그 보고서가 없으면 올해 보고서의 전기 열)과 같으면 재작성·정정 반영(일치), 다르면 불일치. 대조할 감사보고서가 없으면 '과거 공시와 값이 다름'</td></tr></tbody></table></div>
<p class="small">공시 본문의 직전 칸에서 올해 보고서의 전기 금액을 읽지 못하면, 작년 감사보고서의 당기 열과 그 해 공시 순으로 대조합니다.</p>"""
    if account == "unit":
        return """<div class="table-scroll"><table class="reference-table">
<caption>하단 검증표가 가져오는 상단 계정</caption>
<thead><tr><th scope="col">하단 표</th><th scope="col">상단에서 가져오는 값</th><th scope="col">함께 확인할 것</th></tr></thead>
<tbody><tr><th scope="row">자본잠식률</th><td>자본금 · 자기자본</td><td>연결 자기자본은 서식의 비지배지분 제외 기준 적용</td></tr>
<tr><th scope="row">3개년 세전손실률</th><td>세전 계속사업손익 · 자기자본</td><td>같은 기간의 리픽싱 평가손실 제외 여부</td></tr>
<tr><th scope="row">5개년 영업손실</th><td>영업손익</td><td>현재 도구는 별도 기준으로 확인합니다. 지주회사라면 서식의 연결 기준을 확인합니다.</td></tr></tbody></table></div>"""
    if account not in DIAGRAMS:
        return ""
    steps, note = DIAGRAMS[account]
    return (f'<div class="rule-diagram"><p><b>{h.escape(" ".join(steps))}</b></p>'
            f'<p class="small">{h.escape(note)}</p></div>')


def label_examples(labels):
    """계정별 '표기 예'를 인정 / 대체 / 인정 안 함 세 줄로 나눠 보여 준다."""
    if not labels:
        return ""
    groups = {"ok": [], "alt": [], "not": []}
    for text in labels:
        if "아님" in text:
            m = re.match(r"\s*(.*?)\s*\(→?\s*([^)]*)\)\s*$", text)
            name, why = (m.group(1), m.group(2)) if m else (text, "")
            groups["not"].append(f'<span class="lx-term">{h.escape(name)}</span>' + (f'<span class="lx-why">{h.escape(why)}</span>' if why else ""))
        elif "(대체)" in text:
            groups["alt"].append(f'<span class="lx-term">{h.escape(text.replace("(대체)", "").strip())}</span>')
        else:
            groups["ok"].append(f'<span class="lx-term">{h.escape(text)}</span>')
    names = {"ok": "그대로 인정", "alt": "없을 때 대신 사용", "not": "인정하지 않음"}
    rows = "".join(f'<div class="lx-row lx-{k}"><dt>{names[k]}</dt><dd>{"".join(v)}</dd></div>' for k, v in groups.items() if v)
    return (f'<div class="label-examples"><p class="lx-cap"><b>표기 예</b>원문에 이렇게 적혀 있어도 같은 계정으로 읽습니다</p>'
            f'<dl>{rows}</dl></div>')


def logic_card(spec, key):
    """계정별 '쓰는 로직' — 매칭 규칙 맨 앞에 유형별로 강조한다('표기 예' 카드와 같은 틀)."""
    items = spec.get("logic", {}).get(key) or []
    if not items:
        return ""
    names = {k: (name, sub) for k, name, sub, _ in spec["logic_types"]}
    rows = "".join(f'<div class="lg-row"><dt><span class="lg-tag lg-{k}">{h.escape(names[k][0])}</span></dt><dd>{h.escape(text)}</dd></div>'
                   for k, text in items)
    return (f'<div class="logic-card"><p class="lx-cap"><b>쓰는 로직</b>이 계정은 아래 단서로 행을 찾고 확인합니다</p>'
            f'<dl>{rows}</dl></div>')


def logic_legend(spec):
    """검증로직 맨 앞: 로직 유형 설명"""
    rows = "".join(f'<div class="lg-row"><dt><span class="lg-tag lg-{k}">{h.escape(name)}</span><span class="lg-sub">{h.escape(sub)}</span></dt>'
                   f'<dd>{h.escape(text)}</dd></div>' for k, name, sub, text in spec["logic_types"])
    return (f'<div class="logic-card logic-legend" id="logic"><p class="lx-cap"><b>로직의 종류</b>계정마다 아래 유형을 조합해 씁니다. 계정별 매칭 규칙 첫머리에 어떤 유형을 쓰는지 표시했습니다</p>'
            f'<dl>{rows}</dl></div>')


def account_topic(account, built, feature, spec=None):
    key = account["id"]
    details = "".join(f"<li>{h.escape(line)}</li>" for line in account["how"])
    labels = label_examples(account["labels"])
    logic = logic_card(spec or {}, key)
    more = ""
    return f"""<section class="topic" id="{key}"><h3>{h.escape(NAV[key])}</h3>
<p class="body-copy">{h.escape(LEADS[key])}</p>{diagram(key)}
<details class="rule-details" open><summary>세부 계정 매칭 규칙</summary><div>{logic}<ul>{details}</ul>{labels}</div></details>
{more}{examples(built, key)}</section>"""


def write_case(out, case):
    dest = out / case["href"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    rno = case["filing"]
    dest.write_text(f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{h.escape(case["title"])}</title>{links("../")}</head><body>
{page_header("../")}<main id="content" class="case-main">
<div class="case-topline"><a href="../{case["back"]}#{case["group"]}">← 안내서로 돌아가기</a>
<a href="https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rno}" target="_blank" rel="noopener">DART 공시 {rno} ↗</a></div>
<h1>{h.escape(case["title"])}</h1><p class="example-short">{h.escape(case["explain"])}</p>
<div class="case-topline">{case_evidence(case)}</div>
{comparison(case)}</main></body></html>""", encoding="utf-8")


def totals(summary):
    result = {}
    for version, counts in summary["summary"].items():
        total = {}
        for market_year in counts.values():
            for key, count in market_year.items():
                total[key] = total.get(key, 0) + count
        result[version] = total
    return result


def stats_html(original, improved, summary=None):
    metrics = (
        ("계정 미확정", "unresolved"), ("금융업 수익 구성 확인", "finance_exception"),
        ("과거 보고서 검증 미반영", "prior_input_missing"), ("올해 보고서 전기 열로 대체 비교", "prior_fallback"),
        ("직전 결산기간 없음", "no_prior_period"),
    )
    rows = "".join(
        f'<tr><th scope="row">{name}</th><td class="numeric">{original.get(key, 0):,}</td><td class="numeric">{improved.get(key, 0):,}</td></tr>'
        for name, key in metrics
    )
    groups = (summary or {}).get("summary", {}).get("new", {})
    years = sorted({key.split("|")[0] for key in groups})
    span = f"{years[0]}~{years[-1]}년" if len(years) > 1 else (f"{years[0]}년" if years else "")
    count = sum(group.get("공시", 0) for group in groups.values())
    return f"""<details class="stats" id="validation"><summary>{span} 검증 집계 보기</summary>
<table class="reference-table"><caption>코스닥·유가 감사보고서 제출 공시 {count:,}건 · 항목 단위</caption>
<thead><tr><th scope="col">구분</th><th class="numeric" scope="col">원본</th>
<th class="numeric" scope="col">개선판</th></tr></thead><tbody>{rows}</tbody></table>
<p class="small">대체 비교는 하단 검증표의 직전 칸에서 그 해 감사보고서가 검증 자료에 없을 때 올해 감사보고서의 전기 열로 가린 경우입니다. 공시 본문의 직전 칸은 원래 올해 감사보고서의 전기 열과 비교하므로 여기에 세지 않습니다.</p></details>"""


def case_inventory(anchor, count):
    if not count:
        return '<p class="small">이번 검증 집계에서 해당 사례가 없었습니다.</p>'
    return f"""<section class="case-inventory" data-inventory="{anchor}" aria-label="전체 사례 목록">
<header class="inventory-header"><h3 data-inventory-title>{count["companies"]:,}개 회사</h3>
<p class="small" data-inventory-totals>같은 회사의 반복 사례는 한 줄로 묶었습니다 · 전체 {count["items"]:,}개 항목 · 공시 {count["filings"]:,}건</p></header>
<div class="inventory-tools"><label>목록에서 검색
<input type="search" data-case-filter placeholder="회사명, 계정, 접수번호"></label>
<button type="button" data-case-download>CSV 받기</button></div>
<div class="table-scroll"><table class="reference-table inventory-table">
<thead><tr><th scope="col">회사 · 대표 공시</th><th scope="col">공시 항목 · 기간</th>
<th scope="col">감사보고서 라벨 · 확인 상태</th><th scope="col">원문</th></tr></thead>
<tbody data-case-rows><tr><td colspan="4">목록을 불러오는 중입니다.</td></tr></tbody></table></div>
<nav class="inventory-pages" aria-label="사례 목록 페이지"><button type="button" data-case-prev>이전</button>
<label>페이지 <input type="number" min="1" value="1" data-case-page></label>
<button type="button" data-case-next>다음</button><p class="small" data-case-position role="status"></p></nav>
</section>"""


def exception_html(spec, built, counts):
    topics = []
    reused = {"refixing_note": "refixing"}
    # 목록 행을 펼쳐 원문을 볼 수 있으므로 대표 예시 없이 전체 사례 목록만 둔다(항목이 있는 유형만)
    active_topics = [topic for topic in spec["separate"] if topic["id"] not in REFERENCE_TOPICS
                     and counts.get(topic["id"], {}).get("items")]
    for topic in active_topics:
        anchor = topic["id"]
        count = counts.get(anchor, {})
        count_data = h.escape(json.dumps(count, separators=(",", ":")))
        detail = ""
        if topic["lose"] != "—" and anchor != "fallback":
            detail = (f'<details class="rule-details"><summary>계정을 고를 때 주의할 점</summary><div>'
                      f'<p>{h.escape(topic["lose"])}</p></div></details>')
        talk = "".join(f"<p>{h.escape(x)}</p>" for x in spec.get("talk", {}).get(anchor, []))
        talk = (f'<div class="talk"><p class="talk-q">얘네는 우리 로직을 아무리 돌려도 잡아낼 수가 없어요. 왜인지 아세요?</p>{talk}</div>' if talk else "")
        topics.append(f"""<section class="topic" id="{anchor}" data-market-totals="{count_data}"><h2>{h.escape(topic["title"])}</h2>
{talk}<p class="body-copy">{h.escape(topic["what"])}</p>
<dl class="reason"><dt>근거</dt><dd>{h.escape(topic["why"])}</dd>
<dt>담당자가 볼 곳</dt><dd>{h.escape(topic["instead"])}</dd></dl>{detail}
{case_inventory(anchor, count)}</section>""")
    content = f"""<div class="intro" id="overview"><h1>도구가 자동으로 걸러 내지 못하는 경우</h1>
<p>이 도구는 공시 서식의 항목마다 감사보고서의 같은 계정을 찾아 숫자를 자동으로 대조합니다. 대부분의 공시는 사람이 원문을 다시 볼 필요 없이 '일치·불일치'까지 나옵니다.</p>
<p><b>하지만 아래 유형은 로직을 아무리 돌려도 자동으로 걸러지지 않습니다.</b> 판단에 필요한 근거가 재무제표 본문이 아니라 주석·공시 문장·PDF에 있거나,
회사마다 적는 방식이 달라서 규칙으로 정하면 다른 회사의 판정까지 틀어지기 때문입니다. 이런 항목은 도구가 '확인 필요'로 표시하니, 원문을 직접 확인해 주세요.</p>
<p class="small">유형마다 '왜 자동으로 못 잡는지'를 먼저 설명하고, 그 아래에 실제 공시 목록을 붙였습니다. 목록의 행을 누르면 공시 본문과 첨부 감사보고서를 나란히 볼 수 있습니다.</p></div>
<div class="guide-section">{"".join(topics)}</div>
<script src="assets/case-inventory.js?v={ASSET_VERSION}" defer></script>"""
    return content, [(topic["id"], topic["title"], counts.get(topic["id"], {}).get("companies")) for topic in active_topics]


TYPO_ORDER = ["숫자 한 자리 다름", "이웃한 두 숫자 뒤바뀜", "숫자 한 자리 빠짐", "숫자 한 자리 더 들어감", "부호 반대", "단위 착오(천 배·백만 배)", "단위 착오(천 배)", "당기·전기 칸 뒤바뀜"]
TYPO_NOTE = {
    "숫자 한 자리 다름": "숫자 하나만 다르게 적었습니다.",
    "이웃한 두 숫자 뒤바뀜": "붙어 있는 두 숫자의 순서가 바뀌었습니다.",
    "숫자 한 자리 빠짐": "숫자 하나가 빠졌습니다.",
    "숫자 한 자리 더 들어감": "숫자 하나가 더 들어갔습니다.",
    "부호 반대": "손실(−)과 이익(+)을 반대로 적었습니다.",
    "단위 착오(천 배·백만 배)": "원 단위 칸에 천원·백만원 단위 숫자를 그대로 적은 것으로 보입니다.",
    "단위 착오(천 배)": "원 단위와 천원 단위를 섞어 적은 것으로 보입니다.",
    "당기·전기 칸 뒤바뀜": "올해 칸과 작년 칸의 숫자를 서로 바꿔 적었습니다.",
}
PERIOD_NAME = {"T": "당기", "T-1": "직전 사업연도", "T-2": "2년 전", "T-3": "3년 전", "T-4": "4년 전"}


def digit_marks(shown, other):
    """공시에 적힌 값에서 맞는 값과 다른 숫자 자리를 <mark>로 표시한다."""
    a, b = f"{abs(shown):,}", f"{abs(other):,}"
    sign = "−" if shown < 0 else ""
    if len(a) != len(b):
        return sign + h.escape(a)
    return sign + "".join(f"<mark>{h.escape(x)}</mark>" if x != y else h.escape(x) for x, y in zip(a, b))


def typos_html(typos, scanned):
    groups = {}
    for o in typos:
        groups.setdefault(o["kind"], []).append(o)
    kinds = [k for k in TYPO_ORDER if k in groups] + [k for k in groups if k not in TYPO_ORDER]
    companies = len({o["company"] for o in typos})
    sections, nav = [], [("overview", "어떻게 찾았나")]
    for n, kind in enumerate(kinds, 1):
        rows = sorted(groups[kind], key=lambda o: (o.get("suspect") or o["id"]))
        body = []
        for o in rows:
            sid = o.get("suspect") or o["id"]
            scope, account = o["item"].split(".", 1)
            item = ("연결 " if scope == "con" else "별도 ") + account
            period = PERIOD_NAME.get(o["period"], o["period"]) if sid == o["id"] else "당기(그 해 공시)"
            shown, other = o["disclosed"], o["evidence"]
            if o.get("unit_factor", 1) > 1:
                shown_txt, other_txt = f"{shown:,}원", f"{other:,} ({'천원' if o['unit_factor'] == 1000 else '백만원'})"
            else:
                shown_txt, other_txt = digit_marks(shown, other) + "원", f"{other:,}원".replace("-", "−")
            year = sid[:4]
            body.append(f"<tr data-case-market='{o['market']}'><td>{h.escape(o['company'])}<span class='typo-market'>{'유가' if o['market'] == 'Y' else '코스닥'}</span></td>"
                        f"<td><a href='https://dart.fss.or.kr/dsaf001/main.do?rcpNo={sid}' target='_blank' rel='noopener'>{sid}</a><span class='typo-year'>{year}년 접수</span></td>"
                        f"<td>{h.escape(item)}<span class='typo-period'>{h.escape(period)}</span></td>"
                        f"<td class='num typo-shown'>{shown_txt}</td><td class='num'>{other_txt}</td>"
                        f"<td class='typo-src'>{h.escape(o['evidence_source'])}</td></tr>")
        anchor = f"kind{n}"
        nav.append((anchor, kind, None))
        counts = {m: [o for o in rows if not m or o['market'] == m] for m in ("", "K", "Y")}
        count_text = h.escape(json.dumps({m: f"{len(v)}건 · {len({o['company'] for o in v})}개 회사" for m, v in counts.items()}, ensure_ascii=False))
        sections.append(f"""<section class="topic" id="{anchor}" data-market-section><h2>{h.escape(kind)} <span class="typo-count" data-market-text="{count_text}">{len(rows)}건 · {len({o['company'] for o in rows})}개 회사</span></h2>
<p class="body-copy">{h.escape(TYPO_NOTE.get(kind, ""))}</p>
<div class="table-wrap"><table class="typo-table"><thead><tr><th>회사</th><th>공시(접수번호)</th><th>항목·칸</th><th>공시에 적힌 값</th><th>맞는 값</th><th>근거</th></tr></thead>
<tbody>{"".join(body)}</tbody></table></div></section>""")
    content = f"""<div class="intro" id="overview"><h1>프로젝트에서 찾아낸 공시 오타</h1>
<p>이 도구를 만들면서 2021~2026년에 접수된 코스닥·유가 '감사보고서 제출' 공시 {scanned['history']:,}건의 서식 값을 모았고,
그중 2023~2026년 공시 {scanned['checked']:,}건은 첨부 감사보고서와 칸마다 대조했습니다.</p>
<p>그 과정에서 <b>계정은 정확히 찾았는데 공시에 적힌 숫자만</b> 다른 경우가 나왔습니다({h.escape(', '.join(k for a_, k, *_ in nav if a_.startswith('kind')))}).
금액 차이의 모양으로 보아 입력 오타로 추정되며, 같은 결산기의 정정 공시 없이 <b>지금도 이대로 공시되어 있습니다</b>.
<span data-market-text="{h.escape(json.dumps({m: f'모두 {len(v):,}건, {len({o["company"] for o in v}):,}개 회사입니다.' for m, v in {m: [o for o in typos if not m or o['market'] == m] for m in ('', 'K', 'Y')}.items()}, ensure_ascii=False))}">모두 {len(typos):,}건, {companies:,}개 회사입니다.</span></p>
<div class="talk"><p class="talk-q">어떻게 '오타'라고 판단했나요?</p>
<p>비교 기준은 두 가지예요. 올해 칸은 함께 첨부된 감사보고서의 당기 숫자와, 과거 연도 칸은 그 해에 낸 '감사보고서 제출' 공시의 같은 칸과 비교했어요.</p>
<p>금액이 크게 다르면 계정을 잘못 찾았거나 회사의 산식이 다를 수도 있어서 넣지 않았어요. 숫자 하나만 다르거나, 붙은 두 숫자가 뒤바뀌었거나, 부호만 반대인 것처럼 <b>손으로 옮겨 적다 생기는 모양</b>의 차이만 모았어요. 1~2원 차이는 반올림으로 보고 뺐어요.</p>
<p>그래도 '추정'이에요. 회사가 숫자를 고쳐 쓴(재작성) 경우도 있을 수 있으니, 최종 판단은 DART 원문으로 확인해 주세요.</p></div>
<p class="small">공시에 적힌 값에서 맞는 값과 다른 숫자는 <mark>노랗게</mark> 표시했습니다. '근거'는 맞는 값을 어디서 가져왔는지입니다.</p></div>
<div class="guide-section">{"".join(sections)}</div>"""
    return content, nav


def write_pages(out, spec, built, counts):
    summary = json.loads((WORK / "out/summary.json").read_text(encoding="utf-8"))
    result = totals(summary)
    original, improved = result["orig"], result["new"]
    feature = next(case for case in built if case["slug"] == "pretax_wrong_value")
    topics = "".join(account_topic(account, built, feature, spec) for account in spec["accounts"])
    nav = [("overview", "검증 순서"), ("logic", "로직의 종류"), *NAV.items(), ("validation", "검증 집계")]
    intro = f"""<div class="intro" id="overview"><h1>공시 항목의 대응 계정을 찾는 법</h1>
<p>공시 항목과 뜻이 같은 감사보고서 계정을 찾습니다. 보고서 범위, 계정 이름, 표에서의 위치를 함께 확인합니다.</p></div>
<ol class="workflow" aria-label="검증 순서">
<li><strong>보고서 선택</strong><p>연결·별도 범위와 결산일을 확인합니다.</p></li>
<li><strong>계정 행 찾기</strong><p>항목 이름과 표에서의 위치로 대응 행을 정합니다.</p></li>
<li><strong>근거 행 확인</strong><p>선택한 행이 어느 사업연도와 귀속 범위에 해당하는지 확인합니다.</p></li>
</ol>
{logic_legend(spec)}
<section class="guide-section"><h2>계정별 확인 방법</h2>{topics}</section>
{stats_html(original, improved, summary)}"""
    (out / "index.html").write_text(shell("검증로직", "검증로직", nav, intro), encoding="utf-8")
    typo_file = WORK / "out/typos.json"
    if typo_file.exists():
        typos = [o for o in json.loads(typo_file.read_text(encoding="utf-8")) if o.get("corrected") is not True]
        scanned = {"history": 14326, "checked": 9925}
        meta = WORK / "out/typos_meta.json"
        if meta.exists():
            scanned.update(json.loads(meta.read_text(encoding="utf-8")))
        typo_content, typo_nav = typos_html(typos, scanned)
        (out / "typos.html").write_text(shell("(참고) 과거 공시오타 사례", "(참고) 과거 공시오타 사례", typo_nav, typo_content, market_filter=True), encoding="utf-8")
    separate, sep_nav = exception_html(spec, built, counts)
    (out / "separate.html").write_text(shell("로직이 잡지 못하는 유형", "로직이 잡지 못하는 유형", sep_nav, separate, market_filter=True), encoding="utf-8")
