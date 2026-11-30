"""DART 감사보고서 원문 XML 에서 '재무제표' 부분만 잘라 정상(well-formed) XML 로 만든다.

    python prep_fs_xml.py <원문 xml 폴더> <출력 폴더>

왜 필요한가
- DART 가 공개하는 원문 XML 은 주석 본문에 '<당기>' 처럼 이스케이프되지 않은 '<' 가 있거나
  태그 짝이 맞지 않는 곳이 있어, 브라우저/jsdom 의 엄격한 XML 파서가 문서 전체를 거부한다(180건 중 91건).
- 웹앱(kosdaq.html extractStmts)과 엑셀 입력시트가 쓰는 것은 '재무제표' SECTION-1 의 표들(주석 앞)뿐이다.

무엇을 하는가 (두 엔진에 같은 입력을 주기 위한 최소 정리)
1. TITLE 에 '재무제표' 가 든 첫 SECTION-1 을 찾고, 그 안의 첫 SECTION-2(주석) 직전까지만 남긴다.
2. 태그가 아닌 '<'(뒤에 영문/!/?// 가 아닌 것)를 &lt; 로, 정의되지 않은 '&'(예: &cr;)를 &amp; 로 바꾼다.
3. <DOCUMENT><BODY> ... </SECTION-1></BODY></DOCUMENT> 로 감싼다.
"""
import json, re, sys
from pathlib import Path

SEC_RE = re.compile(r'<SECTION-1\b[^>]*>\s*<TITLE\b[^>]*>(.*?)</TITLE>', re.S)
BAD_LT = re.compile(r'<(?![A-Za-z/!?])')
BAD_AMP = re.compile(r'&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9A-Fa-f]+);)')


def fs_part(text: str) -> str | None:
    for m in SEC_RE.finditer(text):
        if '재무제표' in re.sub(r'\s+', '', m.group(1)):
            start = m.start()
            end_sec = text.find('</SECTION-1>', m.end())
            end_note = text.find('<SECTION-2', m.end())
            ends = [e for e in (end_sec, end_note) if e >= 0]
            body = text[start:min(ends)] if ends else text[start:]
            body = BAD_AMP.sub('&amp;', BAD_LT.sub('&lt;', body))
            return ('<?xml version="1.0" encoding="utf-8"?>\n<DOCUMENT><BODY>\n'
                    + body + '\n</SECTION-1></BODY></DOCUMENT>\n')
    return None


def header_info(text: str) -> dict:
    """문서 머리의 회사명과 DART 요약값(SUMMARY/EXTRACTION). TOT_ASSETS·TOT_DEBTS·TOT_SALES 는 백만원 단위."""
    cn = re.search(r'<COMPANY-NAME[^>]*>(.*?)</COMPANY-NAME>', text)
    return {'company': cn.group(1).strip() if cn else '',
            'summary': dict(re.findall(r'<EXTRACTION ACODE="([^"]+)"[^>]*>([^<]*)</EXTRACTION>', text))}


def main(src: str, dst: str) -> None:
    out = Path(dst); out.mkdir(parents=True, exist_ok=True)
    n = miss = 0; info = {}
    for p in sorted(Path(src).glob('*_*.xml')):
        text = p.read_text(encoding='utf-8')
        info[p.name] = header_info(text)
        part = fs_part(text)
        if part is None:
            miss += 1; print('재무제표 SECTION 없음:', p.name); continue
        (out / p.name).write_text(part, encoding='utf-8'); n += 1
    (out / '_header.json').write_text(json.dumps(info, ensure_ascii=False, indent=0), encoding='utf-8')
    print(f'{n}건 생성, {miss}건 재무제표 SECTION 없음')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
