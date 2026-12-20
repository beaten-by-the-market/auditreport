"""s08 정답 위치 라벨 — 공시 본문 값(정답)이 첨부 감사보고서 원문의 어느 표·행·열에 있는지 → lb_*  (네트워크 없음)

    python scripts/s08_label.py [--limit N] [--rcept 접수번호] [--market K|Y] [--workers 8] [--all]
    python scripts/s08_label.py --report            # 결과 집계만 찍는다
    python scripts/s08_label.py --rcept … --show    # 한 건을 화면에 찍고 저장하지 않는다

대상: au_filing(is_final=1, subject='self', corp_cls K·Y) 의 본문(rcept_no_new) 금액 필드 × 기간 T·T-1.
첨부: au_attach(sep 감사보고서 · con 연결감사보고서, status='ok') → au_attach_doc.html_gz.
재실행: lb_filing.label_ver < LABEL_VER 인 공시만 다시 만든다(--all 이면 모두). 문서 표(lb_doc·lb_stmt_*)도 같은 버전 규칙.

━━ 1. 문서를 블록 순서로 읽기 ━━
  첨부 HTML 은 DRT(contents.xml)의 표를 같은 순서·같은 행·같은 병합으로 옮긴 것이다(포인트모바일 2026-03 연결 DRT 로 확인:
  목차 표 하나만 빠지고 188표 모두 행 수·칸 수·colspan/rowspan·글자 일치). 그래서 body 를 앞에서부터 걷되 표 안으로는 들어가지 않고
  '글 블록(p·h1~h6)'과 '표'를 차례로 본다.
  · 재무제표 제목: 글 블록이나 표의 앞 3행에서 공백을 뗀 글이 `(첨부)?(연결|별도)?(요약)?(재무상태표|대차대조표|손익계산서|포괄손익계산서|
    자본변동표|현금흐름표|이익잉여금처분계산서|결손금처리계산서)` 로 시작하고 뒤가 짧은(40자 이하, 또는 140자 이하로 '제N기·연도·단위·
    현재·까지'가 든 머리 글, 목차 '----' 없음) 것. 제목이 없는 숫자 표는 행 이름으로 짐작한다(content: 영업활동+투자/재무활동 → CF,
    열 머리 자본금+이익잉여금 → CE, 자산총계+부채총계 → BS, 영업이익류+순이익류 → IS).
  · 맨 앞 정정신고(정정사항·재작성 표)는 CORR. '(첨부)재무제표'·'독립된 감사인의 감사보고서' 에서 PRE 로 돌아간다.
    종류 BS · IS(손익계산서·포괄손익계산서) · CI(IS 다음에 따로 나온 포괄손익계산서) · CE · CF · RE.
  · 주석 시작: '주석'·'(연결)재무제표에 대한 주석' 제목, 또는 재무제표 숫자 표를 하나 본 뒤 나오는 50자 넘는 글(주석 본문). 한 번 주석이면
    끝까지 주석(NOTE)이다 — 주석 안의 '요약재무상태표' 같은 제목이 재무제표로 잡히지 않게.
  · '외부감사 실시내용'·'내부회계관리제도' 제목 뒤는 EXT. 첫 재무제표 제목 앞은 PRE(감사의견 등).
  · 숫자 칸이 3개 이상인 표가 '숫자 표'. 재무제표 제목 뒤 숫자 표는 그 재무제표(제목 없는 다음 쪽 표는 이어지는 부분 part_no).
  · 단위: 표 앞 3행 → 표 바로 앞 글 → 같은 재무제표의 앞 표 순서로 '(단위 : 원/천원/백만원/…)' 를 찾는다. 외화(USD·위안…)면 ccy=FX.

━━ 2. 표 읽기 ━━
  rowspan·colspan 을 펼친 격자. 첫 숫자 행 위(최대 5행)가 열 머리. 열마다 덮는 머리 글로 기간을 정한다:
  '당기·(당)·당기말·당해' → T, '전기·(전)·전기말·전년' → T-1, '전전기' → T-2, 그 밖에는 '제 N 기'(큰 N = T)·연도(큰 해 = T).
  재무제표 표에 머리가 없으면 같은 재무제표 앞 표의 열 기간을 물려받고(inherit), 그래도 없으면 숫자 열 위치로 왼쪽 T·오른쪽 T-1(fallback).
  행 이름 = 행에서 숫자가 아닌 첫 칸. 들여쓰기 = 앞 공백 수, 번호 = Ⅰ./1./(1)/①/가./- 종류, 정규화 이름 = 번호·공백·주석표기((주21)·<주석5>) 뗀 것.
  숫자 칸: `1,234` `(1,234)` `△1,234` `-1,234` `1234` (끝 '=='·'__' 허용). '-' 는 0 이지만 후보로 쓰지 않는다.
  손익 표 문맥(ctx): 앞 행을 거슬러 '귀속/배분' 머리줄(attr_ni = 당기순이익의 귀속, attr_ci = 총포괄이익의 귀속)이나 합계 행
  (after_ni = 당기순이익 행 뒤, after_ci = 총포괄이익 행 뒤)을 찾는다. 주당이익 행에서 끊는다.

━━ 3. 정답 칸 찾기 ━━
  필드×기간마다 두 문서(sep·con)의 모든 표에서 |칸 값|×배율 이 |본문 값| 과 같은 칸을 모은다.
  · 배율 s 는 1·천·백만(본문이 더 정밀: |v·s − t| < s) 과 1/천·1/백만(본문이 더 거침: 본문을 천원 단위로 적은 경우). 표 단위와 s 가 같으면
    unit_ok, 표 단위를 모르면 unit_unknown, 다르면 unit_mismatch(단위 착오 의심).
  · 부호: 칸 부호(괄호·△·-). 행 이름에 '손실'이 있고 '이익·손익'이 없으면 손실 행 → 값은 −|칸|. op_loss·pretax_loss 는 본문이 손실 크기(양수)라 −본문 값과 비교.
  · 본문 값 0·없음('-')은 찾지 않는다(status zero / no_value).
  점수: 기준 문서(main→sep, con→con, 자본잠식·법차손 표→연결 있으면 con) +3 · 기대 재무제표(BS 또는 IS/CI) +4 · 열 기간 일치 +2(다르면 −3)
        · 같은 행 다른 기간도 본문 값과 맞음(pair) +2 · 부호 맞음 +1 · 단위 착오 −5.
  최고점 칸들의 행이
    하나 → unique
    여럿 → 필드별 구조 규칙(아래)으로 하나면 struct, 아니면 행들의 T·T-1 값이 모두 같으면 multi_same(값 같음 = 어느 행이든 같은 답,
           '구분 불필요' 또는 지배주주처럼 '구분 불가(값 같음)'), 다르면 multi_diff. multi 의 대표 위치는 문서 순서 첫 행.
  구조 규칙(사용자 지시 2026-12-19):
    · 지배주주 순이익: 후보 중 '당기순이익의 귀속' 블록 안(attr_ni) 또는 이름에 순이익·순손익·순손실이 있고 '포괄'이 없는 '지배' 행이
      하나면 그 행(struct_attr_ni). 손익 표에 '지배' 행이 아예 없으면(귀속 구분 없음) 당기순이익 행(struct_no_attr_ni_row, attr_none=1).
      당기순이익 귀속과 총포괄이익 귀속에 같은 값이 반복되고 근거가 없으면 억지로 고르지 않는다(multi_same).
    · 비지배지분 제외 자본(con.비지배지분제외자본총계 · 자본잠식 표 자기자본/자본총계[비지배 제외] · 연결 기준): '지배' 행이 하나면 그 행
      (struct_parent_row). 재무상태표에 '비지배' 행이 없으면 자본총계 행(struct_no_split_total, attr_none=1).
  same_as: 본문에서 값이 같은 짝(지배주주 순이익=당기순이익, 비지배 제외 자본=자본총계, 자본잠식 자기자본=연결·별도 자본총계, 법차손 표
  자기자본=비지배 제외 자기자본)을 기간마다 적는다. 규칙을 배울 때는 same_as 가 빈 사례만 증거로 쓰고, 같은 사례는 검증에만 쓴다.
  부호만 다른 칸만 있으면 nf_sign(위치는 남김), 단위 착오 칸만 있으면 nf_unit.

━━ 4. 못 찾음 분류 ━━
  no_doc(해당 기준 첨부 없음·외국 법인 PDF) · fx(외화 표시 문서) · parse_fail(재무제표 표를 못 찾음) · nf_unit · nf_sign ·
  nf_typo(기대 재무제표 같은 기간 열에 숫자 한 자리 바뀜·인접 자리 뒤바뀜·한 자리 더/덜인 값이 있음) ·
  nf_form_diff(DeepSearch 값 ds_fin_value 가 문서 칸과 맞고 본문과 다름 = 본문 오타·다른 값 의심) · nf_restate(T-1, 문서에 '재작성') · nf_other.

테이블: lb_filing(공시 처리 기록) · lb_label(공시×필드×기간 결과) · lb_cand(후보 칸, 점수 순 30개까지) ·
        lb_doc(문서 요약) · lb_stmt_table(재무제표 표) · lb_stmt_row(BS·IS·CI 표의 모든 행, 규칙 평가용).
"""
from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
import time
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from multiprocessing import Pool
from pathlib import Path

from lxml import html as lh

sys.path.insert(0, str(Path(__file__).parent))
from _common import connect, log, now, ungz  # noqa: E402

LABEL_VER = 3   # 3: 제목 없는 재무제표를 행 이름으로 짐작 · 기간·단위가 붙은 긴 제목 글 · 2: 행 이름 앞 줄바꿈 때문에 번호(Ⅰ. 1.)를 못 떼던 것 고침 · 1: 처음
MAX_CANDS = 30          # lb_cand 에 남기는 후보 수 (점수 순). 전체 수는 lb_label.n_cand

# ── 필드 ─────────────────────────────────────────────────────────────────────
# field_key → (기준 문서, 기대 재무제표, DeepSearch account_key, 본문이 손실 크기인가, 구조 규칙)
#   기준: sep · con · conpref(연결 첨부가 있으면 con, 없으면 sep) · seppref
F_EQ_PARENT = "eq_parent"
F_NI_PARENT = "ni_parent"
F_EQ_TOTAL = "eq_total"      # 비지배 포함 자본총계: 값이 같으면 '지배' 이름이 없는 행
F_NI_TOTAL = "ni_total"      # 연결 당기순이익: 값이 같으면 당기순이익 합계 행(total_ni)
F_PRETAX = "pretax"          # 법인세차감전: 값이 같으면(법인세 0) 이름에 '법인세'가 있는 행
F_ASSETS = "assets"          # 자산총계: 값이 같으면 '부채'가 없는 행 (부채와자본총계와 구분)
_CI = "cap_impair."
_PL = "pretax_loss."
FIELDS: dict[str, tuple] = {}
for _p, _b in (("main.", "sep"), ("con.", "con")):
    for _n, _s, _ds in (("자산총계", "BS", "assets"), ("부채총계", "BS", "liabilities"), ("자본총계", "BS", "equity"),
                        ("자본금", "BS", "capital"), ("매출액", "IS", "revenue"), ("영업이익", "IS", "op_income"),
                        ("법인세비용차감전계속사업이익", "IS", "pretax"), ("당기순이익", "IS", "net_income"),
                        ("매출액(재화의판매및용역의제공에따른수익액에한함)", "IS", "revenue")):
        FIELDS[_p + _n] = (_b, _s, _ds, False, {"자산총계": F_ASSETS, "자본총계": F_EQ_TOTAL,
                                                "법인세비용차감전계속사업이익": F_PRETAX}.get(_n))
FIELDS["con.당기순이익"] = ("con", "IS", "net_income", False, F_NI_TOTAL)
FIELDS["main.당기순이익"] = ("sep", "IS", "net_income", False, F_NI_TOTAL)
FIELDS["con.지배기업소유주지분순이익"] = ("con", "IS", "net_income_parent", False, F_NI_PARENT)
FIELDS["con.비지배지분제외자본총계"] = ("con", "BS", "equity_parent", False, F_EQ_PARENT)
FIELDS[_CI + "자본금"] = ("conpref", "BS", "capital", False, None)
FIELDS[_CI + "자기자본[지배회사또는지주회사인경우에는비지배지분제외]"] = ("conpref", "BS", "equity_parent", False, F_EQ_PARENT)
FIELDS[_CI + "자본총계[지배회사또는지주회사인경우에는비지배지분제외]"] = ("conpref", "BS", "equity_parent", False, F_EQ_PARENT)
FIELDS[_PL + "자기자본[지배회사또는지주회사인경우에는비지배지분포함]"] = ("conpref", "BS", "equity", False, F_EQ_TOTAL)
FIELDS[_PL + "법인세비용차감전계속사업손실"] = ("conpref", "IS", "pretax", True, F_PRETAX)
FIELDS["op_loss.영업손실(지배회사인경우에는별도재무제표,지주회사인경우에는연결재무제표)"] = ("seppref", "IS", "op_income", True, None)

# 값이 같아지면 헷갈리는 짝 (본문 값 기준, 기간마다 same_as 에 적는다)
SAME_PAIRS = {
    "con.지배기업소유주지분순이익": ["con.당기순이익"],
    "con.비지배지분제외자본총계": ["con.자본총계"],
    _CI + "자기자본[지배회사또는지주회사인경우에는비지배지분제외]": ["con.자본총계", "main.자본총계"],
    _CI + "자본총계[지배회사또는지주회사인경우에는비지배지분제외]": ["con.자본총계", "main.자본총계"],
    _PL + "자기자본[지배회사또는지주회사인경우에는비지배지분포함]": [
        _CI + "자기자본[지배회사또는지주회사인경우에는비지배지분제외]", "con.비지배지분제외자본총계"],
}
PERIODS = ("T", "T-1")
OTHER = {"T": "T-1", "T-1": "T"}

# ── 글자 규칙 ────────────────────────────────────────────────────────────────
WS = re.compile(r"[\s\xa0\u3000]+")
STMT_WORDS = [("재무상태표", "BS"), ("대차대조표", "BS"), ("포괄손익계산서", "IS"), ("손익계산서", "IS"),
              ("자본변동표", "CE"), ("현금흐름표", "CF"), ("이익잉여금처분계산서", "RE"), ("결손금처리계산서", "RE"),
              ("이익잉여금처분계산서(안)", "RE")]
_STMT_RE = re.compile(r"^(?:\(?첨부\)?|\d{1,2}[.)]|[ⅠⅡⅢⅣⅤⅥ]+\.?|\(\d\))?(?:요약)?(연결|별도|개별|분리)?(요약)?("
                      + "|".join(re.escape(w) for w, _ in STMT_WORDS) + r")(.*)$")
_STMT_KIND = dict(STMT_WORDS)
_NOTES_RE = re.compile(r"^(?:\(?첨부\)?)?(?:\d{1,2}\.)?(?:연결|별도|개별)?(?:재무제표)?(?:에대한)?주석(.*)$")
_EXT_RE = re.compile(r"^(?:\d{1,2}\.)?(외부감사실시내용|내부회계관리제도(?:감사|검토)?(?:의견|보고서)|독립된감사인의내부회계관리제도)")
_UNIT_RE = re.compile(r"단위[:：]?(?:한국)?([^)\],;/]{0,12})")
_NUM_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_PREFIX_RES = [
    ("roman", re.compile(r"^[IVXLlⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫⅰⅱⅲⅳⅴⅵⅶⅷⅸⅹ]{1,6}\s*[.．]+\s*")),
    ("roman", re.compile(r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫⅰⅱⅲⅳⅴⅵⅶⅷⅸⅹ][IVXⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]{0,4}\s*")),
    ("roman", re.compile(r"^[IVXL]{1,6}\s+(?=[가-힣(])")),
    ("paren_num", re.compile(r"^[(（]\d{1,2}[)）]\s*")),
    ("num", re.compile(r"^\d{1,2}\s*[.)．]\s*(?!\d)")),
    ("circle", re.compile(r"^[①-⑳⑴-⒇]\s*")),
    ("paren_kor", re.compile(r"^[(（][가-하][)）]\s*")),
    ("kor", re.compile(r"^[가-하]\s*[.)]\s*")),
    ("dash", re.compile(r"^[-–—·ㆍ•*※]+\s*")),
]
_NOTE_REF = re.compile(r"[(<（\[]\s*주\s*석?\s*[:：]?\s*[\d,.\s및~\-ㆍ]+\s*[)>）\]]|\(\*\d*\)|\(주\d+(?:,\d+)*\)")


def nsp(s: str) -> str:
    return WS.sub("", s or "")


def parse_num(text: str):
    """칸 글 → (Decimal 부호 포함) 또는 None. '-' 는 None."""
    s = (text or "").replace("\xa0", " ").strip()
    if not s or len(s) > 40:
        return None
    s = re.sub(r"[=_]{2,}$", "", s)
    s = WS.sub("", s)
    neg = False
    if len(s) > 2 and s[0] in "(（" and s[-1] in ")）":
        neg, s = True, s[1:-1]
    if s[:1] in ("△", "▲", "-", "−", "–", "(") and len(s) > 1:
        neg, s = True, s[1:].rstrip(")")
    if not _NUM_RE.fullmatch(s):
        return None
    try:
        v = Decimal(s.replace(",", ""))
    except InvalidOperation:
        return None
    return -v if neg else v


def unit_of(text: str):
    """'(단위 : 천원)' → (배율, 통화, 원문). 없으면 None."""
    m = _UNIT_RE.search(nsp(text))
    if not m:
        return None
    u = m.group(1)
    if not u:
        return None
    fx = any(k in u for k in ("달러", "USD", "US$", "$", "위안", "RMB", "CNY", "엔", "JPY", "유로", "EUR", "HKD", "VND", "동"))
    if not fx and "원" not in u:
        return None
    scale = 1
    for k, v in (("십억", 10**9), ("백만", 10**6), ("억", 10**8), ("천", 1000), ("만", 10**4)):
        if u.startswith(k) or (fx and k in u):
            scale = v
            break
    return scale, ("FX" if fx else "KRW"), u[:20]


def stmt_title(text: str):
    """글이 재무제표 제목이면 (종류, 정규화 제목). 주석 제목이면 ('NOTE',…), 외부감사실시내용 등이면 ('EXT',…)."""
    s = nsp(text)
    if not s or len(s) > 160:
        return None
    m = _STMT_RE.match(s)
    if m:
        rest = m.group(4)
        # 뒤는 짧거나, 길면 기간·단위·회사명 머리(제46기 2023년 12월 31일 현재 … (단위:원))여야 한다
        if (len(rest) <= 40 or (len(rest) <= 140 and re.search(r"제\d+|\d{4}년|단위|현재|까지", rest))) \
                and "--" not in rest and "…" not in rest and "··" not in rest and "...." not in rest \
                and not re.match(r"^(?:은|는|을|를|이|가|의|에|와|과|및|,)", rest):
            return _STMT_KIND[m.group(3)], s[:80]
        return None
    m = _NOTES_RE.match(s)
    if m and len(s) <= 40 and "--" not in s and (m.group(1) == "" or m.group(1)[0] in "(제-:：<"):
        return "NOTE", s[:80]
    if _EXT_RE.match(s):
        return "EXT", s[:80]
    return None


def label_parts(raw: str):
    """행 이름 원문 → (들여쓰기, 번호 종류, 정규화 이름)."""
    raw = re.sub(r"^[\r\n]+", "", (raw or "").replace("\u3000", " ").replace("\u200b", ""))
    indent = len(raw) - len(raw.lstrip(" \xa0\t"))
    s = raw.strip()
    kinds = []
    for _ in range(3):
        for name, rx in _PREFIX_RES:
            m = rx.match(s)
            if m and m.end() > 0 and m.end() < len(s):
                kinds.append(name)
                s = s[m.end():]
                break
        else:
            break
    s = _NOTE_REF.sub("", s)
    s = nsp(s).rstrip(":：")
    return indent, ",".join(kinds), s[:200]


def period_tokens(text: str):
    """머리 글 → {'P': 'T'|'T-1'|'T-2', 'N': 기수, 'Y': 연도} (있는 것만)."""
    s = nsp(text)
    out = {}
    if not s:
        return out
    if re.search(r"전전기|전전년|전전반기|전전분기|\(전전\)|전기초|전년초|전기기초|\(전\)기?기초", s):
        out["P"] = "T-2"                            # 전기초 = 전전기말
    elif re.search(r"당기|\(당\)|당분기|당반기|당해|당년|금기|당\)", s):
        out["P"] = "T"
    elif re.search(r"전기|\(전\)|전년|전반기|전\)", s):
        out["P"] = "T-1"
    m = re.search(r"제(\d{1,3})(?:\([^)]*\))?(?:당|전)?기", s)
    if m:
        out["N"] = int(m.group(1))
    m = re.search(r"((?:19|20)\d{2})(?:년|\.|-|/)", s)
    if m:
        out["Y"] = int(m.group(1))
    return out


# ── 문서 모형 ────────────────────────────────────────────────────────────────
def walk_blocks(el):
    """body 를 문서 순서로: ('text', 글) · ('table', 요소). 표 안으로는 들어가지 않는다."""
    for ch in el:
        tag = ch.tag
        if not isinstance(tag, str):
            continue
        tag = tag.lower()
        if tag == "table":
            yield "table", ch
        elif tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "title"):
            t = ch.text_content()
            if t and t.strip():
                yield "text", t
            for sub in ch.iter("table"):           # 잘못 중첩된 p 안 표
                yield "table", sub
        elif tag in ("script", "style", "head"):
            continue
        else:
            yield from walk_blocks(ch)


def document_blocks(root):
    # Stored DART viewer responses can contain several consecutive HTML documents.
    for body in root.xpath('/html/body') or [root]:
        yield from walk_blocks(body)


def expand(tbl):
    """격자: (행별 [셀번호…], 셀 목록 [{text, raw, r, c, rs, cs, th}])."""
    trs = tbl.xpath("./tr|./*/tr")
    occ, cells = {}, []
    for r, tr in enumerate(trs):
        c = 0
        for td in tr:
            tag = td.tag if isinstance(td.tag, str) else ""
            if tag.lower() not in ("td", "th"):
                continue
            while (r, c) in occ:
                c += 1
            try:
                rs = max(1, min(200, int(td.get("rowspan") or 1)))
                cs = max(1, min(50, int(td.get("colspan") or 1)))
            except ValueError:
                rs, cs = 1, 1
            raw = td.text_content()
            cid = len(cells)
            cells.append({"raw": raw, "text": " ".join(raw.split()), "r": r, "c": c, "rs": rs, "cs": cs})
            for i in range(rs):
                for j in range(cs):
                    occ[(r + i, c + j)] = cid
            c += cs
    if not occ:
        return [], cells
    nrow = len(trs)
    ncol = max(c for _, c in occ) + 1
    return [[occ.get((r, c)) for c in range(ncol)] for r in range(nrow)], cells


class Table:
    __slots__ = ("seq", "kind", "part", "title", "title_src", "unit", "ccy", "unit_raw", "unit_src", "G", "cells",
                 "nnum", "periods", "col_src", "header_rows", "rows", "ncol")


class Row:
    __slots__ = ("tseq", "r", "label_raw", "label_norm", "prefix", "indent", "nums", "ctx", "head_attr", "same_ord",
                 "same_n", "pvals", "is_head")


def build_table(el, seq):
    G, cells = expand(el)
    t = Table()
    t.seq, t.G, t.cells = seq, G, cells
    t.ncol = len(G[0]) if G else 0
    t.kind, t.part, t.title, t.title_src, t.unit, t.ccy, t.unit_raw, t.unit_src = None, 0, "", "", None, None, "", ""
    t.periods, t.col_src, t.header_rows, t.rows = {}, "", 0, []
    t.nnum = 0
    for cl in cells:
        cl["num"] = parse_num(cl["text"]) if cl["text"] and cl["text"][-1:] not in "%" else None
        if cl["num"] is not None and (cl["c"] > 0 or cl["cs"] < t.ncol):
            t.nnum += 1
    return t


def table_head_text(t, nrows=3):
    out = []
    for r in range(min(nrows, len(t.G))):
        seen = []
        for cid in t.G[r]:
            if cid is not None and cid not in seen:
                seen.append(cid)
        out.append(" ".join(t.cells[i]["text"] for i in seen))
    return out


def label_cid(t, r):
    """행 이름 칸: 숫자가 아닌 첫 칸(이 행에서 시작했거나 위에서 내려온 칸)."""
    seen = []
    for cid in t.G[r]:
        if cid is None or cid in seen:
            continue
        seen.append(cid)
        cl = t.cells[cid]
        if cl["num"] is None and re.search(r"[가-힣A-Za-z]", cl["text"]):
            return cid
        if cl["num"] is not None:
            return None
    return None


def set_periods(t):
    """열 머리 → 열별 기간. 반환: 머리 행 수."""
    first_num = None
    for r, row in enumerate(t.G):
        lc = label_cid(t, r)
        if any(cid is not None and cid != lc and t.cells[cid]["num"] is not None and t.cells[cid]["r"] == r
               and t.cells[cid]["c"] > 0 for cid in row):
            first_num = r
            break
    if first_num is None:
        return 0
    hdr = range(max(0, first_num - 5), first_num)
    toks, htxt = {}, {}
    for c in range(t.ncol):
        txt = []
        for r in hdr:
            cid = t.G[r][c]
            if cid is not None:
                tx = t.cells[cid]["text"]
                if tx and (not txt or txt[-1] != tx):
                    txt.append(tx)
        tok = period_tokens(" ".join(txt)) if txt else {}
        if tok:
            toks[c], htxt[c] = tok, " ".join(txt)
    if not toks:
        return first_num
    per = {}
    n_heads = len(set(htxt.values()))
    for kind in ("P", "N", "Y"):
        vals = {c: tk[kind] for c, tk in toks.items() if kind in tk}
        if not vals:
            continue
        if kind == "P":
            cand = vals
        else:
            mx = max(vals.values())
            cand = {c: ("T" if v == mx else f"T-{mx - v}") for c, v in vals.items() if mx - v <= 3}
        # 머리 글이 서로 다른데 기간이 하나로 모이면(예: '제16(당)기 | 제15(당)기' 오타) 다음 단서로
        heads_by_p = defaultdict(set)
        for c, p_ in cand.items():
            heads_by_p[p_].add(htxt[c])
        if n_heads >= 2 and len(set(cand.values())) < 2 and any(len(h) >= 2 for h in heads_by_p.values()):
            continue
        per = cand
        break
    t.periods = per
    t.col_src = "header" if per else ""
    return first_num


def content_kind(t):
    """제목 없는 숫자 표의 재무제표 종류를 행 이름(앞 두 열)과 열 머리로 짐작. 확실하지 않으면 None."""
    labs = []
    for row in t.G:
        for cid in row[:2]:
            if cid is not None:
                tx = nsp(t.cells[cid]["text"])
                if tx and not tx[0].isdigit():
                    labs.append(tx)
                    break
    j = " ".join(labs)
    head = nsp(" ".join(table_head_text(t, 2)))
    if "영업활동" in j and ("투자활동" in j or "재무활동" in j):
        return "CF"
    if "자본금" in head and re.search(r"이익잉여금|결손금|합계|총계", head) and re.search(r"기초|기말|\d{4}[.년]", j):
        return "CE"
    if re.search(r"자산총계|자산합계", j) and re.search(r"부채총계|부채합계|자본총계", j):
        return "BS"
    if re.search(r"영업이익|영업손실|영업손익|매출총이익|법인세비용", j) and re.search(r"순이익|순손실|순손익", j):
        return "IS"
    return None


class Doc:
    """첨부 원문 하나를 읽은 결과."""

    def __init__(self, html: str, key: tuple, doc_kind: str):
        self.key, self.doc_kind = key, doc_kind
        self.tables: list[Table] = []
        self.rows: dict[tuple, Row] = {}
        self.stmt_seen: list[str] = []
        self.notes_seq = None
        self.has_restate = "재작성" in html
        self.status = "ok"
        try:
            root = lh.document_fromstring(html)
        except Exception:  # noqa: BLE001
            self.status = "parse_fail"
            return
        self.read(root)
        self.index()

    # 블록 순서로 표 종류를 정한다
    def read(self, body):
        state, cur_kind, stmt_data_seen = "PRE", None, False
        pend_text, block_unit, part = [], None, 0
        seq = 0
        is_seen = False
        for typ, x in document_blocks(body):
            if typ == "text":
                sx = nsp(x)
                if len(sx) <= 30 and re.search(r"정정신고|정정사항|정정대상", sx) and not stmt_data_seen:
                    state, cur_kind = "CORR", None          # 앞에 붙은 정정신고(재작성 표 등)는 재무제표가 아니다
                elif state in ("CORR", "PRE") and (re.fullmatch(r"\(?첨부\)?(?:연결|별도)?재무제표", sx)
                                                   or sx == "독립된감사인의감사보고서"):
                    state, cur_kind = "PRE", None
                ti = stmt_title(x) if state != "CORR" else None
                if ti and state not in ("NOTE", "EXT"):
                    k, title = ti
                    if k == "NOTE":
                        if stmt_data_seen:
                            state, cur_kind = "NOTE", None
                    elif k == "EXT":
                        if stmt_data_seen:
                            state, cur_kind = "EXT", None
                    else:
                        if k == "IS" and is_seen and "포괄" in title:
                            k = "CI"
                        state, cur_kind, part, block_unit = "STMT", k, 0, None
                        self._title = (title, "p")
                elif ti and ti[0] == "EXT" and state == "NOTE":
                    state = "EXT"
                elif state == "STMT" and stmt_data_seen and len(nsp(x)) > 50 and "주석은" not in nsp(x) \
                        and "작성한것" not in nsp(x):
                    state, cur_kind = "NOTE", None
                u = unit_of(x)
                if u:
                    block_unit = u
                pend_text.append(x)
                pend_text = pend_text[-4:]
                continue
            t = build_table(x, seq)
            seq += 1
            head = table_head_text(t, 6)
            # 표 앞 3행에서 제목
            tt = None
            for h in (head[:3] if state != "CORR" else []):
                tt = stmt_title(h)
                if tt:
                    break
            if tt and state not in ("NOTE", "EXT"):
                k, title = tt
                if k in ("NOTE", "EXT"):
                    if stmt_data_seen:
                        state, cur_kind = k, None
                else:
                    if k == "IS" and is_seen and "포괄" in title:
                        k = "CI"
                    if not (cur_kind == k and t.nnum >= 3 and part > 0 and "계속" in title):
                        part = 0
                    state, cur_kind, block_unit = "STMT", k, None
                    self._title = (title, "table")
            elif tt and tt[0] == "EXT" and state == "NOTE":
                state = "EXT"
            # 제목이 없는 재무제표(제목이 그림이거나 빠진 문서): 행 이름으로 종류를 짐작한다
            if not tt and t.nnum >= 3 and state in ("PRE", "STMT"):
                ck = content_kind(t)
                if ck and ck != cur_kind and ck not in self.stmt_seen and not (ck == "IS" and cur_kind == "CI"):
                    state, cur_kind, part = "STMT", ck, 0
                    self._title = ("", "content")
            # 단위: 표 앞 6행 → 바로 앞 글 → 같은 재무제표 앞 표
            u, usrc = None, ""
            for h in head:
                u = unit_of(h)
                if u:
                    usrc = "table"
                    break
            if not u:
                for p_ in reversed(pend_text):
                    u = unit_of(p_)
                    if u:
                        usrc = "text"
                        break
            if not u and block_unit and state == "STMT":
                u, usrc = block_unit, "block"
            if u:
                t.unit, t.ccy, t.unit_raw = u
                t.unit_src = usrc
                if state == "STMT":
                    block_unit = u
            pend_text = []
            if state == "STMT":
                t.kind = cur_kind
                t.title, t.title_src = getattr(self, "_title", ("", ""))
                if t.nnum >= 3:
                    t.part = part
                    part += 1
                    stmt_data_seen = True
                    if cur_kind == "IS":
                        is_seen = True
                    if cur_kind not in self.stmt_seen:
                        self.stmt_seen.append(cur_kind)
            else:
                t.kind = state
                if state == "NOTE" and self.notes_seq is None:
                    self.notes_seq = t.seq
            self.tables.append(t)
        if not stmt_data_seen:
            self.status = "no_stmt"

    def index(self):
        prev_stmt = {}
        for t in self.tables:
            if t.nnum < 1:
                continue
            t.header_rows = set_periods(t)
            is_stmt = t.kind in ("BS", "IS", "CI", "CE", "CF", "RE")
            if is_stmt and not t.periods and t.kind != "CE":
                p = prev_stmt.get(t.kind)
                if p is not None and p.periods and p.ncol == t.ncol:
                    t.periods, t.col_src = dict(p.periods), "inherit"
                else:                               # 숫자 열 위치로: 왼쪽 T, 오른쪽 T-1
                    cols = sorted({cl["c"] for cl in t.cells if cl["num"] is not None and cl["c"] > 0})
                    if len(cols) in (2, 4):
                        h = len(cols) // 2
                        t.periods = {c: ("T" if i < h else "T-1") for i, c in enumerate(cols)}
                        t.col_src = "fallback"
            if is_stmt and t.nnum >= 3:
                prev_stmt[t.kind] = t
            self.rows_of(t)
        # 같은 재무제표 안에서 손익 문맥(ctx)
        ctx_state = {}
        for t in self.tables:
            if t.kind not in ("IS", "CI"):
                continue
            st = ctx_state.setdefault(t.kind, {"attr": None, "attr_label": "", "total": None})
            for row in t.rows:
                n = row.label_norm
                if "주당" in n:
                    st["attr"], st["attr_label"] = None, ""
                elif ("귀속" in n or "배분" in n) and not re.search(r"지배|소유주|주주|비지배", n):
                    st["attr"] = "ci" if "포괄" in n else ("ni" if re.search(r"순이익|순손익|순손실|당기", n) else "other")
                    st["attr_label"] = row.label_raw.strip()[:100]
                    row.ctx, row.head_attr = "attr_head", st["attr_label"]
                    continue
                elif "총포괄" in n or re.fullmatch(r"(?:연결)?(?:당기|분기|반기)?(?:총)?포괄(?:이익|손익|손실)(?:\(손실\))?(?:합계)?", n):
                    st["attr"], st["total"] = None, "ci"
                    row.ctx = "total_ci"
                    continue
                elif re.search(r"순이익|순손익|순손실", n) and not re.search(r"지배|주당|법인세|계속|중단|귀속|포괄|소유주", n):
                    st["attr"], st["total"] = None, "ni"
                    row.ctx = "total_ni"
                    continue
                if st["attr"]:
                    row.ctx, row.head_attr = "attr_" + st["attr"], st["attr_label"]
                elif st["total"]:
                    row.ctx = "after_" + st["total"]
                else:
                    row.ctx = "none"

    def rows_of(self, t):
        cnt = Counter()
        for r in range(t.header_rows, len(t.G)):
            lc = label_cid(t, r)
            nums = []
            seen = set()
            for c, cid in enumerate(t.G[r]):
                if cid is None or cid in seen or cid == lc:
                    continue
                seen.add(cid)
                cl = t.cells[cid]
                if cl["num"] is not None and cl["r"] == r:
                    nums.append((c, cl["num"], cl["text"], cl["cs"]))
            raw = t.cells[lc]["raw"] if lc is not None else ""
            if lc is None and not nums:
                continue
            row = Row()
            row.tseq, row.r = t.seq, r
            row.label_raw = " ".join(raw.split())[:300]
            row.indent, row.prefix, row.label_norm = label_parts(raw)
            row.nums, row.ctx, row.head_attr, row.is_head = nums, "", "", not nums
            cnt[row.label_norm] += 1
            row.same_ord = cnt[row.label_norm]
            row.pvals = {}
            for c, v, tx, cs in nums:                 # 기간별 값: 그 기간 열의 마지막(오른쪽) 숫자
                p = None
                for cc in range(c, c + cs):
                    if cc in t.periods:
                        p = t.periods[cc]
                if p:
                    row.pvals[p] = (v, tx)
            t.rows.append(row)
            self.rows[(t.seq, r)] = row
        for row in t.rows:
            row.same_n = cnt[row.label_norm]

    def build_index(self):
        """|값| 정렬 목록 (bisect 용)."""
        idx = []
        for t in self.tables:
            for row in t.rows:
                for c, v, tx, cs in row.nums:
                    if v != 0:
                        idx.append((abs(v), t.seq, row.r, c))
        idx.sort()
        self.idx = idx
        self.idx_keys = [x[0] for x in idx]
        self.tbl = {t.seq: t for t in self.tables}

    def col_period(self, t, c, cs=1):
        for cc in range(c, c + cs):
            if cc in t.periods:
                return t.periods[cc]
        return None

    def doc_unit(self):
        us = Counter((t.unit, t.ccy) for t in self.tables if t.kind in ("BS", "IS", "CI") and t.unit)
        return us.most_common(1)[0][0] if us else (None, None)


# ── 맞추기 ───────────────────────────────────────────────────────────────────
SCALES = (1, 1000, 10**6, Decimal("0.001"), Decimal("0.000001"))


def is_loss_label(n: str) -> bool:
    return "손실" in n and "이익" not in n and "손익" not in n


def find_cells(doc: Doc, target: Decimal):
    """|칸|·배율 ≈ |target| 인 칸들: [(tseq, r, c, scale, 반올림차)].
    배율 > 1 이면 |v·s − a| < 2s 까지 맞음으로 본다(천원·백만원 표는 합계를 반올림한 값끼리 더해 1단위 어긋나기도 한다)."""
    a = abs(target)
    out = []
    for s in SCALES:
        if s >= 1:
            lo, hi = (a - 2 * s + 1) / s, (a + 2 * s - 1) / s
        else:
            w = 1 / s
            lo, hi = a * w - 2 * w + 1, a * w + 2 * w - 1           # 본문이 더 거침
        i = bisect.bisect_left(doc.idx_keys, lo)
        while i < len(doc.idx) and doc.idx_keys[i] <= hi:
            v, ts, r, c = doc.idx[i]
            if s == 1:
                ok, rd = v == a, 0
            elif s > 1:
                dd = abs(v * s - a)
                ok, rd = dd < 2 * s, int(dd >= s)
            else:
                dd = abs(v - a / s)
                ok, rd = dd < 2 / s, int(dd >= 1 / s)
            if ok:
                out.append((ts, r, c, s, rd))
            i += 1
    # 같은 칸이 여러 배율로 맞으면 첫 배율만
    seen, res = set(), []
    for x in out:
        if x[:3] not in seen:
            seen.add(x[:3])
            res.append(x)
    return res


def eff_value(row: Row, v: Decimal) -> Decimal:
    """손실 행(이름에 '손실'만 있음, 또는 '당기순손실의 귀속' 머리줄 아래)이면 −|칸|."""
    if is_loss_label(row.label_norm):
        return -abs(v)
    if row.ctx and row.ctx.startswith("attr_") and row.head_attr and is_loss_label(nsp(row.head_attr)):
        return -abs(v)
    return v


def typo_or_round(target: Decimal, v: Decimal, sc: int):
    """본문 값과 문서 칸(단위 sc)이 오타로 보이면 'nf_typo', 단위 반올림 차이로 보이면 'nf_round', 아니면 None."""
    a = abs(target) / sc
    b = abs(v)
    if sc > 1 and abs(a - b) < 10:
        return "nf_round"
    if near_digit(str(int(a)) if sc > 1 else str(abs(int(target))), str(int(b))):
        return "nf_typo"
    return None


def near_digit(a: str, b: str) -> bool:
    """숫자 한 자리 바뀜 · 인접 두 자리 뒤바뀜 · 한 자리 더/덜."""
    if a == b:
        return False
    if len(a) == len(b):
        d = [i for i in range(len(a)) if a[i] != b[i]]
        if len(d) == 1:
            return True
        if len(d) == 2 and d[1] == d[0] + 1 and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]]:
            return True
        return False
    if abs(len(a) - len(b)) == 1:
        s, l_ = (a, b) if len(a) < len(b) else (b, a)
        return any(l_[:i] + l_[i + 1:] == s for i in range(len(l_)))
    return False


# ── 공시 하나 ────────────────────────────────────────────────────────────────
_conn = None


def get_conn():
    global _conn
    if _conn is None:
        _conn = connect()
    return _conn


def period_end_of(cur, f, body):
    """결산기 말일 (DeepSearch 대조용)."""
    e = body.get(("main.결산기간_종료일", "T"))
    if e and re.match(r"\d{4}-\d{2}-\d{2}", e[0] or ""):
        return e[0][:10]
    m = re.search(r"(20\d{2})\s*(?:사업)?(?:연도|년도)", f["report_nm"] or "")
    if m:
        return f"{m.group(1)}-12-31"
    return None


def load_ds(cur, f, body):
    """{(account_key, scope, 'T'|'T-1'): value}"""
    if not f["stock_code"]:
        return {}
    cur.execute("SELECT fs_scope, period_end, account_key, value FROM ds_fin_value WHERE stock_code=%s", (f["stock_code"],))
    rows = cur.fetchall()
    if not rows:
        return {}
    pe = period_end_of(cur, f, body)
    ends = sorted({r[1] for r in rows})
    from datetime import date, timedelta
    if pe:
        y, mth = int(pe[:4]), int(pe[5:7])
        t_end = max((e for e in ends if e.year == y and abs(e.month - mth) <= 1), default=None)
    else:
        rd = date(int(f["rcept_dt"][:4]), int(f["rcept_dt"][4:6]), int(f["rcept_dt"][6:]))
        t_end = max((e for e in ends if e < rd and (rd - e) < timedelta(days=200)), default=None)
    if not t_end:
        return {}
    t1_end = max((e for e in ends if e.year == t_end.year - 1 and abs(e.month - t_end.month) <= 1), default=None)
    out = {}
    for sc, e, k, v in rows:
        if v is None:
            continue
        if e == t_end:
            out[(k, sc, "T")] = Decimal(v)
        elif e == t1_end:
            out[(k, sc, "T-1")] = Decimal(v)
    return out


def ds_close(a, b) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) <= max(Decimal(1_000_000), abs(b) * Decimal("0.0005"))


def process(rcept_no: str, show: bool = False) -> dict:
    t0 = time.time()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""SELECT rcept_no, rcept_no_new, corp_cls, corp_code, stock_code, corp_name, report_nm, rcept_dt
                   FROM au_filing WHERE rcept_no=%s""", (rcept_no,))
    r = cur.fetchone()
    f = dict(zip(("rcept_no", "rcept_no_new", "corp_cls", "corp_code", "stock_code", "corp_name", "report_nm", "rcept_dt"), r))
    cur.execute("SELECT field_key, period, value_text, value_num FROM au_body_field WHERE rcept_no=%s",
                (f["rcept_no_new"],))
    body = {}
    for k, p, tx, vn in cur.fetchall():
        body.setdefault((k, p), (tx, vn))
    cur.execute("""SELECT a.att_kind, a.status, a.att_rcp_no, a.att_dcm_no, d.status, d.html_gz
                   FROM au_attach a LEFT JOIN au_attach_doc d ON d.att_rcp_no=a.att_rcp_no AND d.att_dcm_no=a.att_dcm_no
                   WHERE a.rcept_no=%s AND a.att_kind IN ('sep','con')""", (rcept_no,))
    docs: dict[str, Doc] = {}
    doc_keys = {}
    for kind, ast, arcp, adcm, dst, h in cur.fetchall():
        if ast == "ok" and dst == "ok" and h:
            d = Doc(ungz(h), (arcp, adcm), kind)
            d.build_index()
            docs[kind] = d
            doc_keys[kind] = (arcp, adcm)
    ds = load_ds(cur, f, body)

    labels, cands = [], []
    for fk, (basis, stmt, dskey, neg, rule) in FIELDS.items():
        for per in PERIODS:
            if (fk, per) not in body:
                continue
            tx, vn = body[(fk, per)]
            b = basis
            if b == "conpref":
                b = "con" if "con" in docs else "sep"
            elif b == "seppref":
                b = "sep" if "sep" in docs else "con"
            lab = {"rcept_no": rcept_no, "field_key": fk, "period": per, "corp_cls": f["corp_cls"], "basis": b,
                   "stmt_expect": stmt, "form_text": (tx or "")[:100], "form_value": vn, "status": None, "reason": "",
                   "n_cand": 0, "n_cand_rows": 0, "n_top_rows": 0, "pick_rule": "", "attr_none": None,
                   "same_as": "", "ds_value": None, "ds_match": None, "pick": None}
            # 같은 값 짝
            sa = []
            for other in SAME_PAIRS.get(fk, []):
                ov = body.get((other, per))
                if ov and ov[1] is not None and vn is not None and ov[1] == vn and vn != 0:
                    sa.append(other)
            lab["same_as"] = ",".join(sa)
            ds_scope = "con" if b == "con" else "sep"
            dsk = dskey if not (dskey == "equity_parent" and ds_scope == "sep") else "equity"
            dv = ds.get((dsk, ds_scope, per))
            if dv is not None and neg:
                dv = -dv
            lab["ds_value"] = dv
            if vn is None:
                lab["status"] = "no_value"
                labels.append(lab)
                continue
            target = -vn if neg else vn
            if dv is not None:
                lab["ds_match"] = int(ds_close(dv, target))
            if target == 0:
                lab["status"] = "zero"
                labels.append(lab)
                continue
            if not docs:
                lab["status"] = "no_doc"
                labels.append(lab)
                continue
            match_field(lab, docs, fk, per, b, stmt, target, body, neg, rule, cands, dv)
            labels.append(lab)
    out = {"rcept_no": rcept_no, "f": f, "labels": labels, "cands": cands, "sec": time.time() - t0,
           "docs": {k: doc_rows(d) for k, d in docs.items()}, "doc_keys": doc_keys}
    if show:
        show_result(out, docs)
    return out


def other_target(body, fk, per, neg):
    o = body.get((fk, OTHER[per]))
    if not o or o[1] is None or o[1] == 0:
        return None
    return -o[1] if neg else o[1]


def match_field(lab, docs, fk, per, b, stmt, target, body, neg, rule, cands, dv):
    stmts = ("BS",) if stmt == "BS" else ("IS", "CI")
    ot = other_target(body, fk, per, neg)
    found = []
    for dk, d in docs.items():
        for ts, r, c, s, rd in find_cells(d, target):
            t = d.tbl[ts]
            row = d.rows[(ts, r)]
            cell = next(x for x in row.nums if x[0] == c)
            cs = cell[3]
            v = cell[1]
            cp = d.col_period(t, c, cs)
            if t.ccy == "FX":
                uflag = "fx"
            elif t.unit is None:
                uflag = "unit_ok" if s == 1 else "unit_unknown"
            else:
                uflag = "unit_ok" if Decimal(t.unit) == Decimal(s) else "unit_mismatch"
            ev = eff_value(row, v)
            sign_ok = int((ev > 0) == (target > 0))
            pair = None
            if ot is not None and cp in ("T", "T-1"):
                op = OTHER[cp]
                pv = row.pvals.get(op)
                if pv is not None:
                    pe = eff_value(row, pv[0])
                    pair = int(abs(abs(pe) * s - abs(ot)) < (1 if s == 1 else 2 * s) if s >= 1
                               else abs(abs(pe) - abs(ot) / s) < 2 / s)
                    if pair and (pe > 0) != (ot > 0):
                        pair = 0
                else:
                    pair = 0
            score = 0.0
            score += 3 if dk == b else 0
            score += 4 if t.kind in stmts else 0
            score += (2 if cp == per else (-3 if cp in ("T", "T-1", "T-2") else 0))
            score += 2 if pair else 0
            score += 1 if sign_ok else 0
            score += {"unit_ok": 0, "unit_unknown": -0.5, "unit_mismatch": -5, "fx": -5}[uflag]
            score -= 0.5 * rd
            found.append({"doc_kind": dk, "doc": d, "t": t, "row": row, "c": c, "col_period": cp, "scale": s,
                          "unit_flag": uflag, "sign_ok": sign_ok, "pair_ok": pair, "score": score, "cell_text": cell[2],
                          "cell_v": v})
    lab["n_cand"] = len(found)
    lab["n_cand_rows"] = len({(x["doc_kind"], x["t"].seq, x["row"].r) for x in found})
    good = [x for x in found if x["unit_flag"] in ("unit_ok", "unit_unknown")]
    if not good:
        if found:
            lab["status"] = "nf_unit"
            top = max(found, key=lambda x: x["score"])
            lab["reason"] = f"표 단위 {top['t'].unit_raw or '?'} · 배율 {top['scale']}"
            lab["pick"] = top
        else:
            nf_classify(lab, docs, b, stmts, per, target, dv, rule)
        store_cands(lab, found, cands, None)
        return
    best = max(x["score"] for x in good)
    top = [x for x in good if x["score"] == best]
    order = {b: 0, "sep": 1, "con": 2}
    top.sort(key=lambda x: (order.get(x["doc_kind"], 3), x["t"].seq, x["row"].r, x["c"]))
    trows, seen = [], set()
    for x in top:
        k = (x["doc_kind"], x["t"].seq, x["row"].r)
        if k not in seen:
            seen.add(k)
            trows.append(x)
    lab["n_top_rows"] = len(trows)
    pick, prule = trows[0], "single"
    if len(trows) == 1:
        status = "unique"
    else:
        sp = struct_pick(rule, trows, docs)
        if sp:
            pick, prule = sp
            status = "struct"
        else:
            vals = set()
            for x in trows:
                rv = tuple(sorted((p, abs(eff_value(x["row"], v[0])) * Decimal(x["scale"]))
                                  for p, v in x["row"].pvals.items() if p in ("T", "T-1")))
                vals.add(rv)
            status = "multi_same" if len(vals) == 1 else "multi_diff"
            pick, prule = representative(rule, trows)
    # 귀속 구분 없음 표시
    if rule == F_NI_PARENT and pick["t"].kind in ("IS", "CI"):
        d = pick["doc"]
        has_parent = any(("지배" in rw.label_norm or "소유주" in rw.label_norm) and "비지배" not in rw.label_norm
                         for tt in d.tables if tt.kind in ("IS", "CI") for rw in tt.rows)
        lab["attr_none"] = int(not has_parent)
        if not has_parent and prule != "struct_no_attr_ni_row" and status in ("unique",):
            prule = "no_attr_ni_row"
    if rule == F_EQ_PARENT and pick["t"].kind == "BS":
        d = pick["doc"]
        has_nci = any("비지배" in rw.label_norm for tt in d.tables if tt.kind == "BS" for rw in tt.rows)
        lab["attr_none"] = int(not has_nci)
    if not pick["sign_ok"] and not any(x["sign_ok"] for x in trows):
        status = "nf_sign"
        lab["reason"] = f"칸 {pick['cell_text']} · 행 {pick['row'].label_norm[:30]}"
    elif rule == F_NI_PARENT and pick["t"].kind in ("IS", "CI") and all(
            x["row"].ctx in ("attr_ci", "after_ci", "total_ci") or "포괄" in x["row"].label_norm for x in trows):
        status = "nf_ci_value"               # 본문에 총포괄이익(의 지배 귀속) 값을 적은 것으로 보인다
        lab["reason"] = f"총포괄 쪽 '{pick['row'].label_norm[:30]}'"
    elif pick["col_period"] in ("T", "T-1", "T-2") and pick["col_period"] != per:
        status = "nf_period"                 # 값이 다른 기간 열에만 있다 (본문 기간 착오 또는 열 머리 판정 실패)
        lab["reason"] = f"{pick['col_period']} 열 '{pick['row'].label_norm[:30]}'"
    lab["status"], lab["pick_rule"], lab["pick"] = status, prule, pick
    store_cands(lab, found, cands, {(x["doc_kind"], x["t"].seq, x["row"].r) for x in trows})


def representative(rule, trows):
    """multi 의 대표 위치(상태는 그대로): 재무제표 본문 표 → 손익계산서(IS) → 합계 행(total_ni·'총계/합계') → 문서 순서."""
    def key(x):
        n = x["row"].label_norm
        return (x["t"].kind not in ("BS", "IS", "CI"), x["t"].kind == "CI",
                not (x["row"].ctx == "total_ni" or re.search(r"총계|합계", n)) if rule in (F_NI_TOTAL, F_ASSETS, F_EQ_TOTAL, None) else 0)
    best = min(trows, key=key)
    return best, ("first" if best is trows[0] else "first_pref")


def struct_pick(rule, trows, docs):
    """값이 같은 후보 행 여럿 → 구조로 하나 고르기 (사용자 지시 2026-12-19)."""
    if rule == F_NI_PARENT:
        ni = []
        for x in trows:
            if x["t"].kind not in ("IS", "CI"):
                continue
            n = x["row"].label_norm
            parent = ("지배" in n or "소유주" in n) and "비지배" not in n
            if parent and (x["row"].ctx == "attr_ni" or (re.search(r"순이익|순손익|순손실", n) and "포괄" not in n)):
                ni.append(x)
        if len(ni) == 1:
            return ni[0], "struct_attr_ni"
        # 귀속 머리줄은 없지만 당기순이익 행 뒤 · 총포괄이익 행 앞에 있는 '지배' 행 (엑셀 2026 위치 범위와 같은 뜻)
        an = [x for x in trows if x["t"].kind in ("IS", "CI") and x["row"].ctx == "after_ni"
              and ("지배" in x["row"].label_norm or "소유주" in x["row"].label_norm)
              and "비지배" not in x["row"].label_norm]
        if len(an) == 1:
            return an[0], "struct_after_ni"
        d = trows[0]["doc"]
        has_parent = any(("지배" in rw.label_norm or "소유주" in rw.label_norm) and "비지배" not in rw.label_norm
                         for tt in d.tables if tt.kind in ("IS", "CI") for rw in tt.rows)
        if not has_parent:
            tot = [x for x in trows if x["t"].kind in ("IS", "CI") and x["row"].ctx == "total_ni"]
            if len(tot) >= 1:
                return tot[0], "struct_no_attr_ni_row"
        return None
    def parent_like(n):
        return ("지배" in n or "소유주" in n) and "비지배" not in n
    if rule == F_EQ_TOTAL:
        tot = [x for x in trows if x["t"].kind == "BS" and not parent_like(x["row"].label_norm)
               and "비지배" not in x["row"].label_norm and "부채" not in x["row"].label_norm]
        return (tot[0], "struct_total_row") if len(tot) == 1 else None
    if rule == F_PRETAX:
        tot = [x for x in trows if x["t"].kind in ("IS", "CI") and "법인세" in x["row"].label_norm]
        if len(tot) > 1:
            tot = [x for x in tot if x["t"].kind == "IS"] or tot
        return (tot[0], "struct_pretax_row") if len(tot) == 1 else None
    if rule == F_ASSETS:
        tot = [x for x in trows if x["t"].kind == "BS" and "부채" not in x["row"].label_norm]
        return (tot[0], "struct_assets_row") if len(tot) == 1 else None
    if rule == F_NI_TOTAL:
        tot = [x for x in trows if x["t"].kind in ("IS", "CI") and x["row"].ctx == "total_ni"]
        if len(tot) == 1:
            return tot[0], "struct_ni_total"
        is_ = [x for x in tot if x["t"].kind == "IS"]
        if len(tot) > 1 and len(is_) == 1:          # 손익계산서와 포괄손익계산서가 따로: 손익계산서 쪽
            return is_[0], "struct_ni_total_is"
        return None
    if rule == F_EQ_PARENT:
        bs = [x for x in trows if x["t"].kind == "BS"]
        par = [x for x in bs if ("지배" in x["row"].label_norm or "소유주" in x["row"].label_norm)
               and "비지배" not in x["row"].label_norm]
        if len(par) == 1:
            return par[0], "struct_parent_row"
        if bs:
            d = bs[0]["doc"]
            has_nci = any("비지배" in rw.label_norm for tt in d.tables if tt.kind == "BS" for rw in tt.rows)
            if not has_nci:
                tot = [x for x in bs if "자본총계" in x["row"].label_norm or "자본합계" in x["row"].label_norm]
                if len(tot) == 1:
                    return tot[0], "struct_no_split_total"
        return None
    return None


def nf_classify(lab, docs, b, stmts, per, target, dv, rule=None):
    d = docs.get(b) or next(iter(docs.values()))
    if d.status == "parse_fail" or not d.tables:
        lab["status"] = "parse_fail"
        return
    u, ccy = d.doc_unit()
    if ccy == "FX":
        lab["status"] = "fx"
        return
    if b not in docs:
        lab["status"] = "no_doc"
        lab["reason"] = f"{b} 첨부 없음"
        return
    if d.status == "no_stmt":
        lab["status"] = "parse_fail"
        lab["reason"] = "재무제표 표를 못 찾음"
        return
    # 기대 재무제표 같은 기간 열의 값들
    vals = []
    for t in d.tables:
        if t.kind not in stmts:
            continue
        for row in t.rows:
            pv = row.pvals.get(per)
            if pv:
                vals.append((row, pv, t))
    # 비지배 제외 값을 표에 따로 적지 않고 '합계 − 비지배' 로 계산해 넣은 경우
    if rule in (F_EQ_PARENT, F_NI_PARENT):
        tots = [(row, v, t) for row, (v, tx), t in vals
                if (rule == F_EQ_PARENT and re.search(r"자본총계|자본합계|총자본", row.label_norm))
                or (rule == F_NI_PARENT and row.ctx == "total_ni")]
        ncis = [(row, v, t) for row, (v, tx), t in vals if "비지배" in row.label_norm]
        for trow, tv, tt in tots:
            for nrow, nv, nt in ncis:
                if nt.seq != tt.seq and rule == F_EQ_PARENT:
                    continue
                sc = tt.unit or 1
                calc = (eff_value(trow, tv) - eff_value(nrow, nv)) * sc
                if abs(calc - target) < max(1, sc):
                    lab["status"] = "calc"
                    lab["reason"] = f"'{trow.label_norm[:20]}' − '{nrow.label_norm[:20]}'"
                    return
    # DeepSearch 값이 문서 칸과 맞는가
    if dv is not None:
        for row, (v, tx), t in vals:
            sc = t.unit or 1
            if ds_close(abs(eff_value(row, v)) * sc, abs(dv)):
                lab["status"] = typo_or_round(target, v, sc) or "nf_form_diff"
                lab["reason"] = f"문서 '{row.label_norm[:30]}' {tx} ≈ DS {dv}"
                return
    for row, (v, tx), t in vals:
        st = typo_or_round(target, v, t.unit or 1)
        if st:
            lab["status"] = st
            lab["reason"] = f"문서 '{row.label_norm[:30]}' {tx}"
            return
    if per == "T-1" and d.has_restate:
        lab["status"] = "nf_restate"
        return
    lab["status"] = "nf_other"


def store_cands(lab, found, cands, top_keys):
    found = sorted(found, key=lambda x: -x["score"])[:MAX_CANDS]
    pick = lab.get("pick")
    for i, x in enumerate(found):
        row, t = x["row"], x["t"]
        k = (x["doc_kind"], t.seq, row.r)
        cands.append((lab["rcept_no"], lab["field_key"], lab["period"], i, x["doc_kind"], x["doc"].key[0], x["doc"].key[1],
                      t.seq, t.kind, t.part, row.r, x["c"], x["col_period"], row.label_raw[:300], row.label_norm[:200],
                      row.prefix, row.indent, row.head_attr[:100], row.ctx, row.same_ord, row.same_n,
                      x["cell_text"][:60], t.unit, str(x["scale"]), x["unit_flag"], x["sign_ok"], x["pair_ok"],
                      x["score"], int(bool(top_keys and k in top_keys)), int(pick is x)))


def doc_rows(d: Doc):
    """lb_doc · lb_stmt_table · lb_stmt_row 행."""
    u, ccy = d.doc_unit()
    kinds = Counter(t.kind for t in d.tables)
    doc = (d.key[0], d.key[1], d.status, len(d.tables), sum(1 for t in d.tables if t.nnum >= 3), ",".join(d.stmt_seen),
           d.notes_seq, u, ccy, kinds.get("NOTE", 0), int(d.has_restate))
    tabs, rows = [], []
    for t in d.tables:
        if t.kind not in ("BS", "IS", "CI", "CE", "CF", "RE"):
            continue
        tabs.append((d.key[0], d.key[1], t.seq, t.kind, t.part, t.title[:200], t.title_src, t.unit, t.ccy, t.unit_raw,
                     t.unit_src, len(t.G), t.ncol, t.nnum, json.dumps({str(k): v for k, v in t.periods.items()}),
                     t.col_src, t.header_rows))
        if t.kind in ("BS", "IS", "CI"):
            for row in t.rows:
                vt, vt1 = row.pvals.get("T"), row.pvals.get("T-1")
                sc = t.unit or 1
                rows.append((d.key[0], d.key[1], t.seq, row.r, t.kind, row.label_raw[:300], row.label_norm[:200],
                             row.prefix, row.indent, row.ctx, row.head_attr[:100], row.same_ord, row.same_n,
                             None if vt is None else vt[0] * sc, None if vt1 is None else vt1[0] * sc,
                             None if vt is None else vt[1][:60], None if vt1 is None else vt1[1][:60]))
    return {"doc": doc, "tabs": tabs, "rows": rows}


def show_result(out, docs):
    for k, d in docs.items():
        print(f"== {k} {d.key} status={d.status} stmts={d.stmt_seen} notes_seq={d.notes_seq} unit={d.doc_unit()}")
        for t in d.tables:
            if t.kind in ("BS", "IS", "CI", "CE", "CF", "RE"):
                print(f"   t{t.seq} {t.kind} part{t.part} nnum={t.nnum} unit={t.unit_raw}({t.unit_src}) per={t.periods} "
                      f"{t.col_src} title={t.title[:30]}({t.title_src})")
    for lab in out["labels"]:
        p = lab["pick"]
        ps = ""
        if p:
            ps = (f"{p['doc_kind']} t{p['t'].seq}{p['t'].kind} r{p['row'].r} c{p['c']}{p['col_period']} "
                  f"'{p['row'].label_raw[:40]}' ctx={p['row'].ctx} {p['cell_text']} pair={p['pair_ok']}")
        print(f"{lab['field_key'][:40]:<40} {lab['period']:<4} {lab['status']:<10} n={lab['n_cand']:<3} "
              f"top={lab['n_top_rows']} {lab['pick_rule']:<22} same={lab['same_as'][:20]} {ps} {lab['reason']}")


# ── 저장 ─────────────────────────────────────────────────────────────────────
def save(cur, res, docs_done: set):
    rno = res["rcept_no"]
    cur.execute("DELETE FROM lb_label WHERE rcept_no=%s", (rno,))
    cur.execute("DELETE FROM lb_cand WHERE rcept_no=%s", (rno,))
    lrows = []
    for lab in res["labels"]:
        p = lab["pick"]
        pk = (None,) * 15
        if p:
            pk = (p["doc_kind"], p["doc"].key[0] if hasattr(p["doc"], "key") else None,
                  p["doc"].key[1] if hasattr(p["doc"], "key") else None, p["t"].seq, p["t"].kind, p["row"].r, p["c"],
                  p["col_period"], p["row"].label_raw[:300], p["row"].label_norm[:200], p["row"].ctx,
                  p["row"].head_attr[:100], p["cell_text"][:60], p["t"].unit, p["pair_ok"])
        lrows.append((rno, lab["field_key"], lab["period"], lab["corp_cls"], lab["basis"], lab["stmt_expect"],
                      lab["form_text"], lab["form_value"], lab["status"], lab["reason"][:300], lab["n_cand"],
                      lab["n_cand_rows"], lab["n_top_rows"], lab["pick_rule"], lab["attr_none"], lab["same_as"][:200],
                      lab["ds_value"], lab["ds_match"], *pk, p["sign_ok"] if p else None, p["score"] if p else None,
                      LABEL_VER))
    cur.executemany("""INSERT INTO lb_label (rcept_no,field_key,period,corp_cls,basis,stmt_expect,form_text,form_value,status,
                        reason,n_cand,n_cand_rows,n_top_rows,pick_rule,attr_none,same_as,ds_value,ds_match,
                        pick_doc,pick_rcp_no,pick_dcm_no,pick_tbl,pick_stmt,pick_row,pick_col,pick_col_period,pick_label_raw,
                        pick_label_norm,pick_ctx,pick_head,pick_cell_text,pick_unit,pair_ok,sign_ok,pick_score,label_ver)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                               %s,%s,%s,%s,%s)""", lrows)
    if res["cands"]:
        cur.executemany("""INSERT INTO lb_cand (rcept_no,field_key,period,cand_seq,doc_kind,att_rcp_no,att_dcm_no,tbl_seq,
                            stmt_kind,part_no,row_seq,col_seq,col_period,label_raw,label_norm,prefix,indent,head_attr,ctx,
                            same_ord,same_n,cell_text,unit_scale,scale_used,unit_flag,sign_ok,pair_ok,score,is_top,is_pick)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        res["cands"])
    for k, dr in res["docs"].items():
        key = dr["doc"][:2]
        if key in docs_done:
            continue
        docs_done.add(key)
        cur.execute("DELETE FROM lb_doc WHERE att_rcp_no=%s AND att_dcm_no=%s", key)
        cur.execute("DELETE FROM lb_stmt_table WHERE att_rcp_no=%s AND att_dcm_no=%s", key)
        cur.execute("DELETE FROM lb_stmt_row WHERE att_rcp_no=%s AND att_dcm_no=%s", key)
        cur.execute("""INSERT INTO lb_doc (att_rcp_no,att_dcm_no,parse_status,n_tables,n_data_tables,stmt_kinds,notes_tbl_seq,
                       unit_scale,ccy,n_note_tables,has_restate,label_ver,labeled_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", (*dr["doc"], LABEL_VER, now()))
        if dr["tabs"]:
            cur.executemany("""INSERT INTO lb_stmt_table (att_rcp_no,att_dcm_no,tbl_seq,stmt_kind,part_no,title,title_src,
                               unit_scale,ccy,unit_raw,unit_src,n_rows,n_cols,n_nums,period_cols,col_src,header_rows)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", dr["tabs"])
        if dr["rows"]:
            cur.executemany("""INSERT INTO lb_stmt_row (att_rcp_no,att_dcm_no,tbl_seq,row_seq,stmt_kind,label_raw,label_norm,
                               prefix,indent,ctx,head_attr,same_ord,same_n,val_t,val_t1,text_t,text_t1)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", dr["rows"])
    f = res["f"]
    dk = res["doc_keys"]
    st = Counter(lab["status"] for lab in res["labels"])
    cur.execute("""REPLACE INTO lb_filing (rcept_no,rcept_no_new,corp_cls,corp_code,stock_code,corp_name,sep_rcp_no,sep_dcm_no,
                   con_rcp_no,con_dcm_no,n_labels,n_found,status_json,sec,label_ver,labeled_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (rno, f["rcept_no_new"], f["corp_cls"], f["corp_code"], f["stock_code"], f["corp_name"],
                 *(dk.get("sep") or (None, None)), *(dk.get("con") or (None, None)), len(res["labels"]),
                 sum(n for s, n in st.items() if s in ("unique", "struct", "multi_same", "multi_diff")),
                 json.dumps(st, ensure_ascii=False), round(res["sec"], 2), LABEL_VER, now()))


def worker(rno):
    try:
        res = process(rno)
        # pickle 가능한 형태로
        for lab in res["labels"]:
            p = lab["pick"]
            if p:
                lab["pick"] = {
                    "doc_kind": p["doc_kind"], "doc": {"key": p["doc"].key}, "t": {"seq": p["t"].seq, "kind": p["t"].kind,
                                                                              "unit": p["t"].unit},
                    "row": {"r": p["row"].r, "label_raw": p["row"].label_raw, "label_norm": p["row"].label_norm,
                            "ctx": p["row"].ctx, "head_attr": p["row"].head_attr},
                    "c": p["c"], "col_period": p["col_period"], "cell_text": p["cell_text"], "pair_ok": p["pair_ok"],
                    "sign_ok": p["sign_ok"], "score": p["score"]}
        return res, None
    except Exception as e:  # noqa: BLE001
        import traceback
        return {"rcept_no": rno}, f"{e!r} {traceback.format_exc()[-600:]}"


class NS:
    def __init__(self, d):
        for k, v in d.items():
            setattr(self, k, NS(v) if isinstance(v, dict) else v)


def revive(res):
    for lab in res["labels"]:
        p = lab["pick"]
        if p:
            p["doc"], p["t"], p["row"] = NS(p["doc"]), NS(p["t"]), NS(p["row"])
    return res


# ── 집계 ─────────────────────────────────────────────────────────────────────
FOUND = ("unique", "struct", "multi_same", "multi_diff")
NOT_FOUND = ("nf_unit", "nf_sign", "nf_typo", "nf_round", "nf_form_diff", "nf_restate", "nf_period", "nf_ci_value", "nf_other",
             "calc", "no_doc", "fx", "parse_fail")


def short_key(fk: str) -> str:
    return (fk.replace("[지배회사또는지주회사인경우에는비지배지분제외]", "[비지배제외]")
              .replace("[지배회사또는지주회사인경우에는비지배지분포함]", "[비지배포함]")
              .replace("(지배회사인경우에는별도재무제표,지주회사인경우에는연결재무제표)", "")
              .replace("(재화의판매및용역의제공에따른수익액에한함)", "(재화·용역)"))


def parent_like(n: str) -> bool:
    return ("지배" in n or "소유주" in n) and "비지배" not in n


def ni_parent_rules(rows: list[tuple]) -> dict:
    """연결 손익 표 행들(문서 순서: tbl_seq, row_seq, label_norm, ctx, val_t, val_t1) → 규칙별로 고른 행 번호(목록 index) 또는 None.
    A 첫 '지배' 행(어디든) · B 엑셀 2026(당기순이익 행 뒤 ~ '포괄'+'귀속' 행 앞의 첫 '지배' 행) ·
    C 귀속 머리줄(attr_ni) → 당기순이익 뒤·총포괄 앞(after_ni) → '지배' 행이 아예 없으면 당기순이익 행 ·
    D = C 에서 값이 없는 행(소제목)·이름에 '포괄' 있는 행 제외 · E = D 에서 '계속영업(중단영업)당기순이익의 귀속' 블록 제외.
    rows 의 7번째 값이 있으면 귀속 머리줄 원문."""
    out = {}
    par = [i for i, r in enumerate(rows) if parent_like(r[2]) and not re.search(r"계속|중단|주당", r[2])]
    out["A_first_parent"] = par[0] if par else None
    ni = next((i for i, r in enumerate(rows) if r[3] == "total_ni"), None)
    b = None
    if ni is not None:
        for i in range(ni + 1, len(rows)):
            n = rows[i][2]
            if "포괄" in n and ("귀속" in n or "배분" in n):
                break
            if parent_like(n) and not re.search(r"계속|중단|법인세|포괄", n):
                b = i
                break
    out["B_excel2026"] = b
    for name, strict in (("C_attr_then_pos", 0), ("D_C_valued", 1), ("E_D_no_계속중단_head", 2)):
        def ok(i, strict=strict):
            if strict >= 1 and ("포괄" in rows[i][2] or (rows[i][4] is None and rows[i][5] is None)):
                return False
            if strict >= 2 and len(rows[i]) > 6 and re.search(r"계속|중단", rows[i][6] or ""):
                return False
            return True
        pick = next((i for i in par if rows[i][3] == "attr_ni" and ok(i)), None)
        if pick is None:
            pick = next((i for i in par if rows[i][3] == "after_ni" and ok(i)), None)
        if pick is None and not par and ni is not None:
            pick = ni
        out[name] = pick
    return out


def run_report(cur):
    from collections import defaultdict as dd
    lines = []

    def P(*a):
        s_ = " ".join(str(x) for x in a)
        print(s_)
        lines.append(s_)

    cur.execute("SELECT COUNT(*), SUM(sec), MIN(labeled_at), MAX(labeled_at) FROM lb_filing WHERE label_ver=%s", (LABEL_VER,))
    n, sec, t0, t1 = cur.fetchone()
    cur.execute("SELECT COUNT(*), SUM(parse_status='ok'), SUM(parse_status='no_stmt') FROM lb_doc")
    nd, ndok, ndno = cur.fetchone()
    P(f"## s08 라벨 집계 (LABEL_VER={LABEL_VER})")
    P(f"공시 {n:,}건 · 문서 {nd:,}개(재무제표 찾음 {ndok:,}, 못 찾음 {ndno:,}) · 공시당 {float(sec or 0) / max(n, 1):.2f}초(작업자 합) · {t0} ~ {t1}")

    # 1. 필드 × 시장 × 기준 결과
    cur.execute("SELECT field_key, corp_cls, basis, status, COUNT(*) FROM lb_label GROUP BY 1,2,3,4")
    agg = dd(Counter)
    for fk, cls, b, st, c in cur.fetchall():
        agg[(short_key(fk), cls, b)][st] += c
    P("\n### 필드×시장×기준 (T·T-1 합) — 확정=unique+struct · 값같음=multi_same · 값다름=multi_diff · 못찾음=nf_*·calc·no_doc… · 제외=zero·no_value")
    P("| 필드 | 시장 | 기준 | 대상 | 확정 | (구조로) | 여러개 값같음 | 여러개 값다름 | 못찾음 | 첨부없음·외화 | 제외 |")
    P("|---|---|---|---|---|---|---|---|---|---|---|")
    for k in sorted(agg):
        c = agg[k]
        tot = sum(c.values())
        ex = c["zero"] + c["no_value"]
        base = tot - ex
        if base <= 0:
            continue
        fnd = c["unique"] + c["struct"]
        nodoc = c["no_doc"] + c["fx"]
        nf = sum(c[s_] for s_ in NOT_FOUND) - nodoc
        pc = lambda x: f"{x:,} ({100 * x / base:.1f}%)"  # noqa: E731
        P(f"| {k[0]} | {k[1]} | {k[2]} | {base:,} | {pc(fnd)} | {c['struct']:,} | {pc(c['multi_same'])} | "
          f"{pc(c['multi_diff'])} | {pc(nf)} | {nodoc:,} | {ex:,} |")

    # 2. 못 찾음 원인
    P("\n### 못 찾음 원인 (T·T-1, 모든 필드)")
    cur.execute(f"""SELECT status, COUNT(*) FROM lb_label WHERE status IN ({",".join(["%s"] * len(NOT_FOUND))})
                    GROUP BY 1 ORDER BY 2 DESC""", NOT_FOUND)
    for st, c in cur.fetchall():
        cur.execute("""SELECT f.corp_name, l.rcept_no, l.field_key, l.period, l.form_text, l.reason FROM lb_label l
                       JOIN au_filing f USING(rcept_no) WHERE l.status=%s ORDER BY RAND(1) LIMIT 3""", (st,))
        ex = "; ".join(f"{a} {b} {short_key(fk)} {p} 본문 {ft} {('— ' + r) if r else ''}" for a, b, fk, p, ft, r in cur.fetchall())
        P(f"- {st} {c:,}: {ex}")

    # 3. 행 이름 상위
    P("\n### 필드별 행 이름 상위 (확정·값같음 대표 위치, T)")
    cur.execute("""SELECT field_key, corp_cls, pick_label_norm, COUNT(*) FROM lb_label
                   WHERE period='T' AND status IN ('unique','struct','multi_same') AND pick_stmt IN ('BS','IS','CI')
                   GROUP BY 1,2,3""")
    lab = dd(Counter)
    for fk, cls, ln, c in cur.fetchall():
        lab[short_key(fk)][ln] += c
    for fk in sorted(lab):
        tot = sum(lab[fk].values())
        top = ", ".join(f"{k}({v})" for k, v in lab[fk].most_common(10))
        P(f"- {fk} [{tot:,}종 {len(lab[fk])}]: {top}")

    # 4. 지배주주 순이익
    P("\n### 지배주주 순이익 (con.지배기업소유주지분순이익)")
    fk = "con.지배기업소유주지분순이익"
    cur.execute("""SELECT IF(same_as='', 'diff', 'same') grp, status, COUNT(*) FROM lb_label WHERE field_key=%s
                   AND status NOT IN ('zero','no_value') GROUP BY 1,2""", (fk,))
    g = dd(Counter)
    for grp, st, c in cur.fetchall():
        g[grp][st] += c
    for grp in ("diff", "same"):
        P(f"- {'학습용(당기순이익과 값이 다름)' if grp == 'diff' else '검증용(당기순이익과 값이 같음)'} {sum(g[grp].values()):,}: "
          + ", ".join(f"{k} {v:,}" for k, v in g[grp].most_common()))
    cur.execute("""SELECT IF(same_as='', 'diff', 'same'), pick_rule, COUNT(*) FROM lb_label WHERE field_key=%s
                   AND status IN ('unique','struct','multi_same','multi_diff') GROUP BY 1,2""", (fk,))
    P("- 고른 방식: " + ", ".join(f"{a}/{b or '-'} {c:,}" for a, b, c in cur.fetchall()))
    cur.execute("""SELECT COUNT(DISTINCT l.rcept_no), COUNT(DISTINCT f.corp_code) FROM lb_label l JOIN au_filing f USING(rcept_no)
                   WHERE l.field_key=%s AND l.period='T' AND l.attr_none=1""", (fk,))
    a1, a2 = cur.fetchone()
    P(f"- 귀속 구분 없음(손익 표에 '지배' 행 없음 → 당기순이익 행): 공시 {a1:,}건 · 회사 {a2:,}곳")
    cur.execute("""SELECT IF(same_as='', 'diff', 'same'), pick_ctx, COUNT(*) FROM lb_label WHERE field_key=%s AND period='T'
                   AND status IN ('unique','struct') AND pick_stmt IN ('IS','CI') GROUP BY 1,2 ORDER BY 1,3 DESC""", (fk,))
    P("- 확정 위치의 문맥(T): " + ", ".join(f"{a}/{b} {c:,}" for a, b, c in cur.fetchall()))
    cur.execute("""SELECT pick_head, COUNT(*) FROM lb_label WHERE field_key=%s AND period='T' AND same_as=''
                   AND status IN ('unique','struct') AND pick_ctx='attr_ni' GROUP BY 1 ORDER BY 2 DESC LIMIT 12""", (fk,))
    P("- 귀속 머리줄 원문 상위(학습용): " + ", ".join(f"{a}({c})" for a, c in cur.fetchall()))
    cur.execute("""SELECT pick_label_norm, COUNT(*) FROM lb_label WHERE field_key=%s AND period='T' AND same_as=''
                   AND status IN ('unique','struct') GROUP BY 1 ORDER BY 2 DESC LIMIT 15""", (fk,))
    P("- 행 이름 상위(학습용): " + ", ".join(f"{a}({c})" for a, c in cur.fetchall()))

    # 연결 손익 표 단위: 두 귀속 블록, 규칙 평가
    cur.execute("""SELECT l.rcept_no, l.period, l.form_value, l.same_as, l.status, l.pick_rcp_no, l.pick_dcm_no, l.pick_tbl,
                          l.pick_row, f.corp_cls
                   FROM lb_label l JOIN au_filing f USING(rcept_no)
                   WHERE l.field_key=%s AND l.status IN ('unique','struct','multi_same','multi_diff')
                     AND l.pick_stmt IN ('IS','CI') AND l.pick_doc='con'""", (fk,))
    labs = cur.fetchall()
    docs = {(x[5], x[6]) for x in labs}
    rows_by_doc = dd(list)
    for i in range(0, len(docs), 500):
        chunk = list(docs)[i:i + 500]
        cur.execute(f"""SELECT att_rcp_no, att_dcm_no, tbl_seq, row_seq, label_norm, ctx, val_t, val_t1, head_attr FROM lb_stmt_row
                        WHERE (att_rcp_no, att_dcm_no) IN ({",".join(["(%s,%s)"] * len(chunk))}) AND stmt_kind IN ('IS','CI')
                        ORDER BY att_rcp_no, att_dcm_no, tbl_seq, row_seq""", [v for k in chunk for v in k])
        for a, b, ts, rs, ln, ctx, vt, vt1, ha in cur.fetchall():
            rows_by_doc[(a, b)].append((ts, rs, ln or "", ctx or "", vt, vt1, ha or ""))
    both, both_diff, both_diff_t, ndoc = 0, 0, 0, 0
    seen = set()
    for d_, rows in rows_by_doc.items():
        if d_ in seen:
            continue
        seen.add(d_)
        ndoc += 1
        ni_rows = [r for r in rows if parent_like(r[2]) and r[3] in ("attr_ni", "after_ni")]
        ci_rows = [r for r in rows if parent_like(r[2]) and (r[3] in ("attr_ci", "after_ci") or "포괄" in r[2])]
        if ni_rows and ci_rows:
            both += 1
            a = next((r for r in ni_rows if r[4] is not None), ni_rows[0])
            b = next((r for r in ci_rows if r[4] is not None), ci_rows[0])
            if a[4] != b[4] or a[5] != b[5]:
                both_diff += 1
            if a[4] != b[4]:
                both_diff_t += 1
    cur.execute("""SELECT COUNT(DISTINCT pick_rcp_no, pick_dcm_no) FROM lb_label WHERE field_key=%s AND pick_doc='con'
                   AND pick_ctx IN ('attr_ni','attr_ci')""", (fk,))
    P(f"- 연결 손익 표 {ndoc:,}개 중 당기순이익 귀속·총포괄이익 귀속 '지배' 행이 둘 다 있음 {both:,} "
      f"({100 * both / max(ndoc, 1):.1f}%), 그중 T 또는 T-1 값이 다름 {both_diff:,} ({100 * both_diff / max(both, 1):.1f}%), "
      f"T 값이 다름 {both_diff_t:,} ({100 * both_diff_t / max(both, 1):.1f}%)")
    # 규칙 평가
    res = dd(Counter)
    for rno, per, fv, sa, st, rcp, dcm, tbl, rw, cls in labs:
        rows = rows_by_doc.get((rcp, dcm))
        if not rows:
            continue
        grp = "diff" if not sa else "same"
        picks = ni_parent_rules(rows)
        for name, i in picks.items():
            if i is None:
                res[(name, grp)]["none"] += 1
                continue
            r = rows[i]
            v = r[4] if per == "T" else r[5]
            okv = v is not None and fv is not None and abs(abs(Decimal(v)) - abs(Decimal(fv))) < 2000
            okp = (r[0], r[1]) == (tbl, rw)
            res[(name, grp)]["pos" if okp else ("val" if okv else "wrong")] += 1
    P("- 판정 규칙 후보 (라벨 대비, T·T-1; pos=라벨 위치와 같은 행, val=다른 행이지만 값은 맞음, wrong=값 틀림, none=못 고름)")
    P("| 규칙 | 집합 | 대상 | 위치 일치 | 값만 일치 | 틀림 | 못 고름 |")
    P("|---|---|---|---|---|---|---|")
    for (name, grp), c in sorted(res.items()):
        tot = sum(c.values())
        P(f"| {name} | {'학습(값 다름)' if grp == 'diff' else '검증(값 같음)'} | {tot:,} | {c['pos']:,} ({100 * c['pos'] / tot:.1f}%) | "
          f"{c['val']:,} | {c['wrong']:,} ({100 * c['wrong'] / tot:.1f}%) | {c['none']:,} |")

    # 5. 같은 짝 (값이 같아지는 필드)
    P("\n### 값이 같아지는 짝 (same_as) — 학습용(다름)/검증용(같음) 건수와 확정률")
    cur.execute("""SELECT field_key, IF(same_as='', 'diff', 'same'), COUNT(*),
                          SUM(status IN ('unique','struct')), SUM(status='multi_same'), SUM(status='struct')
                   FROM lb_label WHERE field_key IN (%s) AND status NOT IN ('zero','no_value') GROUP BY 1,2"""
                % ",".join(["%s"] * len(SAME_PAIRS)), list(SAME_PAIRS))
    for fk_, grp, c, fnd, ms, stc in cur.fetchall():
        P(f"- {short_key(fk_)} {grp}: {c:,} · 확정 {fnd:,} (구조 {stc:,}) · 값같음 남김 {ms:,}")

    # 6. 회사별 기억
    P("\n### 회사별 기억 — 같은 회사·필드의 다음 공시(다음 해)가 같은 행 이름을 쓰는 비율 (T, 확정)")
    cur.execute("""SELECT f.corp_code, l.field_key, f.rcept_dt, l.pick_label_norm, l.pick_ctx FROM lb_label l
                   JOIN au_filing f USING(rcept_no)
                   WHERE l.period='T' AND l.status IN ('unique','struct') AND l.pick_stmt IN ('BS','IS','CI')
                     AND f.rev_kind='original' ORDER BY f.corp_code, l.field_key, f.rcept_dt""")
    seq = dd(list)
    for cc, fk_, dt, ln, ctx in cur.fetchall():
        seq[(cc, fk_)].append((dt, ln, ctx))
    mem = dd(Counter)
    for (cc, fk_), xs in seq.items():
        for a, b in zip(xs, xs[1:]):
            if b[0][:4] == a[0][:4]:
                continue
            mem[short_key(fk_)]["pairs"] += 1
            mem[short_key(fk_)]["same"] += int(a[1] == b[1])
            mem[short_key(fk_)]["same_ctx"] += int(a[1] == b[1] and a[2] == b[2])
            pl = lambda x: re.sub(r"이익|손실|손익", "~", re.sub(r"\((?:순|영업)?(?:이익|손실|손익)\)", "", x or ""))  # noqa: E731 — 이익·손실 바뀜 무시
            mem[short_key(fk_)]["same_pl"] += int(pl(a[1]) == pl(b[1]))
    tp, ts_, tpl = 0, 0, 0
    for k in sorted(mem):
        c = mem[k]
        tp += c["pairs"]
        ts_ += c["same"]
        tpl += c["same_pl"]
        P(f"- {k}: {c['same']:,}/{c['pairs']:,} ({100 * c['same'] / max(c['pairs'], 1):.1f}%) · "
          f"이익/손실 바뀜 무시 {100 * c['same_pl'] / max(c['pairs'], 1):.1f}%")
    P(f"- 전체: {ts_:,}/{tp:,} ({100 * ts_ / max(tp, 1):.1f}%) · 이익/손실 바뀜 무시 {100 * tpl / max(tp, 1):.1f}%")
    out = Path(__file__).resolve().parents[1] / "logs" / "s08_report.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    log(f"집계 저장: {out}")


def report(cur):
    run_report(cur)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--rcept")
    ap.add_argument("--market", choices=["K", "Y"])
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--all", action="store_true", help="이미 만든 라벨도 다시")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--sample", type=int, help="무작위 N건 (시드 7)")
    a = ap.parse_args()

    if a.rcept and a.show:
        process(a.rcept, show=True)
        return
    conn = connect()
    cur = conn.cursor()
    if a.rcept:
        todo = [a.rcept]
    else:
        mk = f"AND f.corp_cls='{a.market}'" if a.market else "AND f.corp_cls IN ('K','Y')"
        cur.execute(f"""SELECT f.rcept_no FROM au_filing f LEFT JOIN lb_filing l ON l.rcept_no=f.rcept_no
                        WHERE f.is_final=1 AND f.subject='self' {mk}
                        {"" if a.all else "AND (l.label_ver IS NULL OR l.label_ver<%s)"}
                        ORDER BY {"RAND(7)" if a.sample else "f.rcept_no"}""", () if a.all else (LABEL_VER,))
        todo = [r[0] for r in cur.fetchall()]
        if a.sample:
            todo = todo[:a.sample]
        if a.limit:
            todo = todo[:a.limit]
    log(f"라벨 대상 {len(todo):,}건 (LABEL_VER={LABEL_VER}, workers={a.workers})")
    t0 = time.time()
    docs_done, n_err = set(), 0
    if a.workers <= 1 or len(todo) < 4:
        it = (worker(r) for r in todo)
        pool = None
    else:
        pool = Pool(a.workers)
        it = pool.imap_unordered(worker, todo, chunksize=2)
    for i, (res, err) in enumerate(it, 1):
        if err:
            n_err += 1
            log(f"  오류 {res['rcept_no']}: {err}")
            continue
        save(cur, revive(res), docs_done)
        if i % 50 == 0:
            conn.commit()
        if i % 200 == 0:
            el = time.time() - t0
            log(f"  {i:,}/{len(todo):,}  {el:.0f}s  (남은 약 {el / i * (len(todo) - i) / 60:.1f}분)")
    conn.commit()
    if pool:
        pool.close()
        pool.join()
    log(f"끝: {len(todo):,}건 {time.time() - t0:.0f}s, 오류 {n_err}")


if __name__ == "__main__":
    if "--report" in sys.argv:
        conn = connect()
        report(conn.cursor())
    else:
        main()
