#!/usr/bin/env bash
# 전수 재실행: 공시 항목 검증(run_batch.js) → 첨부 계정 식별(audit_attachments.js)을 시장 × 4샤드로 병렬 실행한다.
# usage: bash rerun.sh <이름>   (이 폴더에서 실행)  →  out/corpus-audit/recheck-<이름>/
# 비교: python diffrun.py recheck-<이전> recheck-<이름> [all]
cd "$(dirname "$0")"
OUT=out/corpus-audit/recheck-$1; mkdir -p "$OUT"
export YOO_VALIDATION_INPUT="$(pwd -W 2>/dev/null || pwd)/out/corpus-audit"
for m in K Y; do for s in 0 1 2 3; do node run_batch.js new $m "$OUT/run_batch_${m}_$s.jsonl" $s/4 > "$OUT/run_batch_${m}_$s.log" 2>&1 & done; done; wait
for m in K Y; do for s in 0 1 2 3; do node audit_attachments.js new $m "$OUT/audit_attachments_${m}_$s.jsonl" $s/4 > "$OUT/audit_attachments_${m}_$s.log" 2>&1 & done; done; wait
echo DONE
