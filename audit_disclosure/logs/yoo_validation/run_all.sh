#!/bin/sh
# 전체 배치: 버전(orig/new) × 시장(K/Y) 을 샤드로 나눠 병렬 실행 후 합친다.
cd "$(dirname "$0")"
mkdir -p out/shards
N=${N:-4}
for v in ${VERSIONS:-orig new}; do for m in K Y; do
  i=0; while [ $i -lt $N ]; do
    node run_batch.js $v $m out/shards/${v}_${m}_$i.jsonl $i/$N 2>>out/shards/${v}_${m}.log &
    i=$((i+1)); done
done; done
wait
for v in ${VERSIONS:-orig new}; do cat out/shards/${v}_K_*.jsonl out/shards/${v}_Y_*.jsonl > out/results_${v}.jsonl; done
wc -l out/results_*.jsonl
