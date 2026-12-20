#!/bin/sh
# ./dbg.sh <접수번호> <con|sep> <계정> [행 필터 정규식]
K=$(python -c "
import json;d={x['id']:x for x in json.load(open('filings.json',encoding='utf-8'))};print(d['$1']['docs']['$2']['key'])")
M=$(python -c "
import json;d={x['id']:x for x in json.load(open('filings.json',encoding='utf-8'))};print(d['$1']['market'])")
if [ "$M" = K ]; then node debug.js K $K "$3" | grep -E "^$3 |${4:-.}" | head -${5:-25}; else node debugy.js $K $( [ "$3" = BS ] && echo BS || echo IS ) | grep -E "${4:-.}" | head -${5:-25}; fi
