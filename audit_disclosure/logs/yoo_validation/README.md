# Yoo HTML 원본·개선판 3년치 전체 검증

대상: 2023~2026년 접수 코스닥·유가 감사보고서 제출 공시 9,925건(`filings.json` = `out/corpus-audit/filings.json`). 처음에는 2024~2026년 7,632건이었고(그때 입력은 `out/backup-2024-2026-inputs/`), 2023년분은 보관 공시를 더했다. 안내서도 2023~2026년 기준이다. MySQL은 읽기만 하고 DART는 다시 수집하지 않는다.

## 실행 순서 (저장소 루트, `$env:PYTHONIOENCODING='utf-8'`)

| 단계 | 명령 | 결과 |
|---|---|---|
| 1 | `python audit_disclosure/logs/yoo_validation/prepare.py` | `filings.json`, `documents.json`(결산일), `cached_prior.json`(상장 전 캐시 16건), `reports/` |
| 2 | `python audit_disclosure/logs/yoo_validation/prepare_section.py` | `reports_section/`: DRT '재무제표' 섹션 모양의 XML(첫 재무제표 표 ~ 주석 제목 직전, 중첩 표 유지) |
| 3 | `sh audit_disclosure/logs/yoo_validation/run_all.sh` | `out/results_orig.jsonl`, `out/results_new.jsonl` (원본·개선판 HTML을 jsdom으로 띄워 실제 함수 호출, 약 2분) |
| 4 | `python audit_disclosure/logs/yoo_validation/analyze.py` | `out/summary.md`·`summary.json`, `out/diff_ok_to_issue.csv`, `out/changes.csv`, `out/ledger_regression.csv` |
| 5 | `python audit_disclosure/logs/yoo_validation/classify_special.py` | `out/special_cases.csv`, `out/special_summary.json` (로직으로 잡지 않는 건) |
| 6 | `python audit_disclosure/logs/yoo_validation/build_guide.py` | `yoo_html/2026-12-matching/guide/` (비IT 직원용 설명 자료) |

- `run_batch.js`: 코스닥은 XML을 `DOMParser`로 읽어 `extractStmts`→`verifyAll`, 유가는 같은 XML을 '엑셀에 붙여넣은 셀'(문단·표 행 순서)로 펼쳐 `comparisonResult`·`unitValidation`을 호출한다. 개선판에는 같은 회사·같은 범위로 공시 접수일까지 받은 과거 첨부(결산일별 최신본)를 '과거 감사보고서'로 함께 올린다. 그 해 연결 첨부가 없고 연결 금액도 없는 공시의 별도 보고서는 '연결 미제출 확인'으로 넘긴다.
- 원본 HTML은 `original/`(ZIP과 동일), 개선판은 `yoo_html/2026-12-matching/`.
- 디버그: `./dbg.sh <접수번호> <con|sep> <계정> [행 필터]`, `node debug.js K <문서키>`, `node debugy.js <문서키> [BS|IS]`.

## 결과 파일

| 파일 | 내용 |
|---|---|
| `out/summary.md` | 연도·시장별 공시 수, 비교 결과, 계정 미확정, 예외, 과거 보고서 검증 미반영, 직전 결산기간 없음 (원본/개선판) |
| `out/diff_ok_to_issue.csv` | 기존 일치 → 개선판 불일치·확인 필요. 유형(과거 보고서 검증 미반영/재작성/다른 행 선택/…), 접수번호·계정·기간·근거 행·위치·금액 |
| `out/changes.csv` | 새로 잡힌 계정(미확정→일치·불일치), 잘못된 행 교정(불일치→일치, 행 변경) |
| `out/ledger_regression.csv` | 재검토 원장 102건 회귀검증 |
| `out/special_cases.csv` | 로직으로 판정하지 않고 따로 보는 건(유형·반복 연도 수 포함) |

준비 데이터 한계: `lb_stmt_table` 색인이 재무제표 본문 표를 빠뜨린 문서(에코프로·벽산 등)는 2단계 섹션 변환으로 보완했다. 골프존홀딩스·한국컴퓨터처럼 재무제표가 바깥 표 안에 있는 경우, 원문의 `(첨부) 재무제표`와 `주석` 사이에서 내부 표의 제목을 읽어 섹션을 복원한다. 이 범위를 확인한 경우 주석에서 잘못 잡힌 색인은 사용하지 않는다.

과거 보고서 검증 미반영은 배치 입력에 해당 결산기 원문이 포함되지 않은 경우다. 공시에서 직전 결산기간의 시작일과 종료일을 모두 `-`로 표시하고 직전 재무수치가 공란·`-`·`0`인 경우에는 비교 대상에서 제외한다.

## 보관 첨부 전수 확인

`snapshot_audit.py <출력 폴더>`는 읽기 전용 MySQL 스냅샷에서 검증 대상 공시, 보관 첨부, PDF 목록을 내보낸다. 기존 배치의 2024~2026년 공시와 보관 중인 2023년 공시를 함께 읽는다. 2023년 공시 본문은 저장된 HTML에서 파싱하며 과거 보고서 후보에도 포함한다.

`YOO_VALIDATION_INPUT`을 스냅샷 폴더로 지정한 뒤 `run_batch.js`로 공시 항목을 검증한다. `audit_attachments.js new <K|Y> <출력.jsonl> [샤드/개수]`는 공시 금액을 전달하지 않고 실제 화면의 계정 식별 함수를 각 첨부에 적용한다. 결과는 `summarize_corpus.py <스냅샷 폴더> <샤드 출력 폴더>`에서 집계한다.

`snapshot_annual_attachments.py <스냅샷 폴더>`는 별도 사업보고서 수집 DB의 감사보고서 XML을 `annual/`에 내보낸다. `YOO_VALIDATION_INPUT`을 해당 폴더로 지정하면 같은 첨부 검사 도구로 확인할 수 있다. 거래소 공시 안내는 2023~2026년 접수분으로 표시하며, 사업보고서 첨부와 PDF 확인 결과는 전수 검사 자료에서 함께 볼 수 있다.

## 규칙을 고친 뒤 전수 재실행·게시하는 절차 (2026-12)

규칙(`yoo_html/2026-12-matching/audit-matching.js`, `kosdaq.html`, `kospi.html`)을 고칠 때마다 아래 순서로 **전체를 다시 돌려 퇴행이 없을 때만** 게시한다.

| 단계 | 명령(이 폴더에서) | 결과·용도 |
|---|---|---|
| 1 | `bash rerun.sh <이름>` | `out/corpus-audit/recheck-<이름>/` — 공시 9,925건 항목 검증 + 첨부 17,792개 계정 식별(시장 × 4샤드, 약 10분) |
| 2 | `python -X utf8 diffrun.py recheck-<이전> recheck-<이름> [all]` | 상태 변화 집계. `('ok','bad')`·`('ok','warn')`가 하나라도 있으면 원인을 보고 규칙을 고친다 |
| 3 | `python -X utf8 typo_candidates.py out/corpus-audit/recheck-<이름> out/typos.json` | 공시 오타 추정 목록(`out/typos.json`, `out/typos_meta.json`) |
| 4 | `python -X utf8 publish_corpus.py out/corpus-audit out/corpus-audit/recheck-<이름>` (저장소 루트 기준 경로) | 분석·분류·안내서(`guide/`) 재생성. 로컬 MySQL(읽기) 필요 |
| 5 | `python -X utf8 build_changes.py` | 원본 ZIP 대비 변경 내역 페이지(`guide/changes.html`) |

- 엑셀 로직 보완 사항(`guide/excel.html`, 코스닥 기준·유가 참고): `python -X utf8 excel_vs_app.py out/corpus-audit out/corpus-audit/recheck-<이름> out/excel-vs-app` → `python -X utf8 excel_vs_app_classify.py out/excel-vs-app` → `python -X utf8 guide_excel.py`(로컬 MySQL 읽기, 원문 재무제표를 그려 엑셀·웹앱이 읽은 줄을 칠함). 엑셀 쪽은 `account_detection/reference` 참고 구현(2026-02-23 엑셀)을 같은 첨부 XML에 돌린다. 준비 단계가 끼워 넣은 재무제표 이름·단위 문단은 엑셀 입력에서 뺀다(원문에 없는 줄이라 엑셀의 제목 탐색을 끊음). 원인 코드(X·W·S·C·P·B)는 `excel_vs_app_classify.py` 머리말 참고.
- 게시 전에 기존 펼침 화면(`guide/detail/`)은 지우지 말고 `out/corpus-audit/obsolete-guide-detail-*`로 옮긴다.
- 과거 공시 값 데이터: `python -X utf8 build_history.py`(저장소 루트) → `yoo_html/2026-12-matching/disclosure-history/disclosure-values.js`. 새 해 공시를 수집한 뒤 다시 만든다.
- 자본변동표 전수 조사: `node sce_survey.js <첨부 검사 결과 폴더> <out.jsonl> [샤드/개수]` → `python -X utf8 sce_analyze.py <결과 폴더> [details.csv]`.
- 안내서 내용은 생성된 HTML이 아니라 `guide_content.py`(설명·사례·로직 유형·쉬운 설명), `guide_pages.py`(페이지 구조), `guide_inventory.py`(확인 필요 목록), `guide_render.py`(원문 렌더)를 고친다.
- 조사용 한 줄 도구: `ab.js`(공용 모듈 두 버전 비교), `cand.js`(계정 후보 표), `spacprobe.js`(스팩 회사명 위치), `debug.js`·`debugy.js`·`dbg.sh`.
- `node_modules/`는 `npm install`(jsdom·jszip)로 다시 만든다. `out/`, `reports*/`, `filings.json` 등 데이터·결과물은 저장소에 올리지 않는다.
