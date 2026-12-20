# account_detection — 재무제표 계정 발견 로직 (엑셀 → 프로그램 이식용)

감사보고서 검증 엑셀의 계산용시트(`연결재무제표`, `개별재무제표`)가 엑셀 함수로 구현한
**"DART 재무제표에서 필요한 계정 줄 찾기"** 로직을 문서, 규칙 데이터, 레퍼런스 코드로 옮겨 둔 폴더다.

- **기준(최신)**: `legacy_excel/_260223_25사업연도_감사보고서검증.xlsx` (2026) → `rules/account_rules.json`
- 이전: `legacy_excel/200311_감사보고서검증v12.xlsx` (2020) → `rules/account_rules_v12.json`
- 두 버전의 차이: [02 §8](docs/02_계정발견_로직.md#8-v12--2026-변경점), [05 변경점 표](docs/05_규칙표_자동생성.md)

## 핵심 한 줄

> 계정명 셀이 **필수 글자를 모두 포함하고 제외 글자를 하나도 포함하지 않으면** 그 계정으로 본다(순서·띄어쓰기 무관).
> 이 판정을 재무상태표/손익계산서 구간 안에서 위에서부터 적용해 **처음 걸린 줄**을 쓰고, 같은 계정의 여러 표기
> (`자산총계`/`자산합계`, `영업이익`/`영업손실`/`영업손익` …)는 정해진 우선순위로 고른다.

## 폴더 구성

```
account_detection/
├── README.md                      ← 이 파일
├── docs/
│   ├── 01_전체구조와_데이터흐름.md   시트 구성, 입력→계산→검증 흐름, 계산용시트 레이아웃
│   ├── 02_계정발견_로직.md          ★ 핵심: 줄 판정 → 구간 → 패턴 → 계정 결정, 전체 규칙표, 의사코드
│   ├── 03_금액추출과_검증.md        찾은 줄에서 당기/전기 금액 꺼내기, 공시서식과 비교·색 표시
│   ├── 04_이식가이드와_한계.md      이식 순서, 재현 체크리스트, 알려진 한계(L1~L26, 버전별 상태), JSON 구조
│   ├── 05_규칙표_자동생성.md        전체 규칙표 + v12→2026 변경점 (rules/*.json 에서 생성)
│   └── 06_웹앱_비교와_반영제안.md    yoo_html 웹앱(26.11 베타)과 엑셀 로직 비교, 실제 감사보고서 180건 실증, 반영 제안 R1~R27
│                                     (제안은 26.12 개선판 yoo_html/2026-12-matching 에 반영됨)
├── rules/
│   ├── account_rules.json         기계가 읽는 규칙 — 2026 (엑셀에서 자동 추출)
│   └── account_rules_v12.json     같은 형식 — v12
├── reference/                     레퍼런스 구현 (Python 3.10+, 표준 라이브러리만)
│   ├── account_finder.py          계정 발견
│   └── value_extractor.py         금액 추출
├── tests/
│   ├── scenarios.py               가상 DART 재무제표 6종 + 2026 '복붙용' 시트 (엑셀 재계산으로 기대값 확인)
│   └── test_account_finder.py     단위 테스트
└── tools/
    ├── xlsx_reader.py             xlsx 스트리밍 리더 (공유수식 → R1C1 정규화)
    ├── extract_rules.py           엑셀 → rules/account_rules.json
    ├── validate_with_excel.py     엑셀 저장값과 셀 단위 대조
    ├── excel_differential_test.py 엑셀로 직접 재계산해서 대조 (Windows + Excel + pywin32)
    ├── render_rules_md.py         rules/*.json → docs/05 규칙표·변경점
    └── webapp_compare/            웹앱 kosdaq.html 을 그대로 실행해 엑셀 로직과 비교 (Node.js 필요)
                                   26.11 원본·26.12 개선판 둘 다 받는다(개선판은 같은 폴더의 audit-matching.js 를 함께 읽음)
        ├── compare_webapp.py      표기 변형 69종·시나리오로 계정 '줄' 판정 비교 (appmatch.js)
        ├── dump_audit_xml.py      MySQL dart_periodic.pr_filing_xml 에서 감사보고서 원문 XML 꺼내기 (읽기 전용)
        ├── prep_fs_xml.py         원문 XML 에서 재무제표 부분만 잘라 정상 XML 로 (DART XML 형식 오류 회피)
        ├── app_run_xml.js         jsdom 위에서 웹앱 실제 함수 실행 + 제안 반영 참고 구현(R1~R7·R15~R27, 원본에만 덧씌움)
        ├── compare_xml_batch.py   실제 감사보고서 전체 비교: 현재 웹앱 / 제안 반영 웹앱 / 엑셀 2026
        └── build_handoff.py       비교 결과로 웹앱 개발자 전달 자료 생성(예전 webapp_handoff/ — 개선판 반영 후 저장소에서 삭제, 필요하면 이 스크립트로 다시 생성)
```

## 읽는 순서

1. [01 전체 구조](docs/01_전체구조와_데이터흐름.md): 엑셀이 무엇을 하는지
2. [02 계정 발견 로직](docs/02_계정발견_로직.md): 이식할 로직 본체
3. [04 이식 가이드와 한계](docs/04_이식가이드와_한계.md): 옮길 때 지킬 것과 고칠 것
4. [03 금액 추출과 검증](docs/03_금액추출과_검증.md): 계정 위치 다음 단계
5. [05 규칙표](docs/05_규칙표_자동생성.md): 열 위치까지 포함한 전체 표(참조용)
6. [06 웹앱 비교와 반영 제안](docs/06_웹앱_비교와_반영제안.md): 26.11 베타 웹앱과의 비교와 반영 제안. 제안은 26.12 개선판에 반영되었고,
   개선판의 계정 찾는 규칙은 [검증 원리](../yoo_html/2026-12-matching/guide/index.html), 바뀐 코드는 [원본 코드 변경 내역](../yoo_html/2026-12-matching/guide/changes.html)에 있다

## 실행

저장소 루트에서:

```bash
# 단위 테스트 (엑셀 불필요)
python -m unittest discover -s account_detection/tests -v

X26=legacy_excel/_260223_25사업연도_감사보고서검증.xlsx
X12=legacy_excel/200311_감사보고서검증v12.xlsx

# 엑셀에서 규칙 다시 뽑기 + 규칙표 문서 재생성
python account_detection/tools/extract_rules.py $X26 account_detection/rules/account_rules.json
python account_detection/tools/extract_rules.py $X12 account_detection/rules/account_rules_v12.json
python account_detection/tools/render_rules_md.py

# 레퍼런스 구현 ↔ 엑셀 저장값 대조 (2026: 30,994건 / v12: 30,018건)
python account_detection/tools/validate_with_excel.py $X26
python account_detection/tools/validate_with_excel.py $X12 account_detection/rules/account_rules_v12.json

# 레퍼런스 구현 ↔ 엑셀 재계산 대조 (2026: 695건 / v12: 582건, Windows + Excel 필요. 임시 복사본만 사용)
python account_detection/tools/excel_differential_test.py $X26
python account_detection/tools/excel_differential_test.py $X12 account_detection/rules/account_rules_v12.json

# 웹앱 비교 ① 표기 변형·시나리오 (Node.js 필요)
python account_detection/tools/webapp_compare/compare_webapp.py <kosdaq.html>

# 웹앱 비교 ② 실제 감사보고서 전체 (Node.js + jsdom 필요: 임의 폴더에서 npm install jsdom@24.1.3)
python account_detection/tools/webapp_compare/dump_audit_xml.py <MYSQL_* 가 든 .env> <원문폴더>
python account_detection/tools/webapp_compare/prep_fs_xml.py <원문폴더> <재무제표폴더>
python account_detection/tools/webapp_compare/compare_xml_batch.py <kosdaq.html> <재무제표폴더> <node_modules/jsdom 경로> [결과.csv]
```

원문 XML·결과 CSV 는 저장소에 넣지 않는다(DB 에서 다시 꺼낼 수 있음).

Windows 콘솔에서 한글이 깨지면 `PYTHONIOENCODING=utf-8` 을 붙인다.

## 사용 예

```python
import sys; sys.path.insert(0, "account_detection/reference")
from account_finder import load_rules, find_accounts
from value_extractor import extract_group_values

rules = load_rules()                           # 2026. v12 는 load_rules("account_detection/rules/account_rules_v12.json")
grid = [...]                                   # DART 붙여넣기 표: 행마다 [A, B, C, D, E, F, G, H]
res = find_accounts([row[0] for row in grid], rules, "연결")
res.accounts["자산총계"].line                    # → 50 (1부터 시작하는 행 번호)
res.accounts["자본금"].via_fallback              # → "납입자본" 이면 대체계정으로 찾은 것
res.accounts["자산총계"].duplicate               # → True 면 후보가 2개 이상 (검토 필요)
```
