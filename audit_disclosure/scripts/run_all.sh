#!/usr/bin/env bash
# 전체 순서대로: 목록 → 화면 → 본문 → 첨부 → 기타공시첨부서류(외국 법인 PDF) → (실패분 재시도) → 파싱.
# 단계마다 로그는 logs/run_<단계>.log. 대상 시장은 _common.MARKETS (기본 코스닥 K·유가 Y, 환경변수 AUDIT_MARKETS).
# 모든 단계는 DB 에 받은 것을 건너뛴다 → 중간에 끊겨도 이 스크립트를 다시 돌리면 이어서 받는다.
# 같은 PC 에서 다른 OpenDART·DART 웹 수집과 동시에 돌리지 않는다 (IP 단위 차단).
set -eo pipefail
cd "$(dirname "$0")/.."
run() { echo "=== $* $(date '+%F %T')"; python -I "scripts/$1.py" "${@:2}" 2>&1 | tee -a "logs/run_$1.log"; }
run s01_list
run s02_main
run s03_body
run s05_attach
run s06_etc_attach
# 실패(error)로 남은 것만 한 번 더 — 회선이 아주 길게 끊겼거나 DART 가 일시적으로 거절한 경우
run s02_main --retry
run s03_body --retry
run s05_attach --retry
run s06_etc_attach --retry
run s04_parse
echo "=== 끝 $(date '+%F %T')"
