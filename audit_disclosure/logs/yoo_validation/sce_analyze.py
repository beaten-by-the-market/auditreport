"""자본변동표 전수 조사(sce_survey.js 결과) 분석: 가설 1(자본금), 가설 2(지배주주 순이익)의 성립률과 예외 유형.
Usage: python -X utf8 sce_analyze.py out/sce-survey [details.csv]"""
import csv, glob, json, re, sys
from collections import Counter, defaultdict

DIR = sys.argv[1]
FILINGS = {x['id']: x for x in json.load(open('out/corpus-audit/filings.json', encoding='utf-8'))}


def num(t):
    s = re.sub(r'\s+', '', str(t or ''))
    if s in ('', '-', '–', '—'):
        return 0 if s else None
    neg = s.startswith('(') or s.startswith('-') or s.startswith('△') or s.startswith('▲')
    d = re.sub(r'[^\d.]', '', s)
    if not d or d == '.':
        return None
    try:
        v = float(d)
    except ValueError:
        return None
    return -v if neg else v


def date_key(label):
    m = re.search(r'(\d{4})\s*[.\-년]\s*(\d{1,2})\s*[.\-월]\s*(\d{1,2})', label or '')
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def current_balance(balance):
    """당기말 줄: '당기말' 표기 우선, 없으면 날짜가 가장 늦은 줄, 그것도 없으면 마지막 줄."""
    tagged = [b for b in balance if re.search(r'당기\s*말|당\s*기\s*말', b['label'])]
    if tagged:
        return tagged[-1], 'tag'
    dated = [(date_key(b['label']), b) for b in balance if date_key(b['label'])]
    if dated:
        return max(dated, key=lambda x: x[0])[1], 'date'
    return (balance[-1], 'last') if balance else (None, None)


def disclosed(filing, scope, field):
    f = FILINGS.get(filing) or {}
    v = (f.get('fields') or {}).get(f'{scope}.{field}', {})
    return num(v.get('T')) if v.get('T') not in (None, '') else None


rows = []
for f in sorted(glob.glob(f'{DIR}/s*.jsonl')):
    for line in open(f, encoding='utf-8'):
        if line.strip():
            rows.append(json.loads(line))

status = Counter(r['sce']['status'] for r in rows)
print('문서', len(rows), dict(status))

# ── 가설 1: 자본금 ──────────────────────────────────────────
cap = Counter(); cap_examples = defaultdict(list); details = []
for r in rows:
    s = r['sce']
    if s['status'] != 'ok':
        continue
    bs = r.get('bsCapital') or {}
    cols = s['role']['capital']
    if not cols:
        k = 'SCE에 자본금 열 없음'
        cap[k] += 1; cap_examples[k].append((r['company'], r['document'], [c for c in s['cols']][:9], bs.get('label')))
        continue
    b, how = current_balance(s['balance'])
    if not b:
        cap['기말 줄 없음'] += 1; cap_examples['기말 줄 없음'].append((r['company'], r['document'])); continue
    vals = [num(v) for v in b['cap']]
    sce_val = sum(v for v in vals if v is not None) if any(v is not None for v in vals) else None
    bsv = num(bs.get('current'))
    disc = disclosed(r['filing'], r['scope'], '자본금')
    st = bs.get('status')
    if sce_val is None:
        k = f'기말 자본금 값 없음({st})'
    elif bsv is not None and abs(sce_val - bsv) <= 2:
        k = f'일치({st})'
    elif bsv is not None and len(cols) == 1 and abs(sce_val * 1000 - bsv) <= 2000:
        k = f'단위차(천원)({st})'
    else:
        k = f'불일치({st})'
    cap[k] += 1
    cap_examples[k].append((r['company'], r['document'], bs.get('label'), bs.get('current'), b['label'], b['cap'], how, disc))
    details.append({'kind': 'capital', 'document': r['document'], 'filing': r['filing'], 'company': r['company'], 'market': r['market'], 'scope': r['scope'],
                    'result': k, 'bs_status': st, 'bs_label': bs.get('label'), 'bs_value': bs.get('current'), 'sce_row': b['label'],
                    'sce_cols': '|'.join(s['cols'][c] for c in cols), 'sce_value': sce_val, 'disclosed': disc})
print('\n[가설 1] 자본변동표 당기말 자본금 열 = 재무상태표 자본금')
for k, v in cap.most_common():
    print(f'  {v:6d}  {k}')
for k in cap:
    if not k.startswith('일치'):
        print('  예:', k)
        for e in cap_examples[k][:6]:
            print('     ', e)

# 대체 계정(납입자본 등)에서 자본변동표 자본금 열이 공시값과 맞는지
sub = [d for d in details if d['kind'] == 'capital' and d['bs_status'] in ('substitute', 'ambiguous')]
fit = Counter()
for d in sub:
    if d['disclosed'] is None or d['sce_value'] is None:
        fit['공시값 없음/SCE값 없음'] += 1
    elif abs(d['disclosed'] - d['sce_value']) <= 2:
        fit['SCE 자본금 = 공시값'] += 1
    elif d['bs_value'] and abs(d['disclosed'] - (num(d['bs_value']) or 0)) <= 2:
        fit['재무상태표 대체값 = 공시값'] += 1
    else:
        fit['둘 다 다름'] += 1
print('\n  대체 계정 문서', len(sub), dict(fit))

# ── 가설 2: 지배주주 순이익 ─────────────────────────────────
pn = Counter(); pn_examples = defaultdict(list)
for r in rows:
    s = r['sce']
    if r['scope'] != 'con' or s['status'] != 'ok':
        continue
    p = r.get('parentNet') or {}
    net = num((r.get('net') or {}).get('current'))
    ni = s['ni']
    if len(ni) != 2:
        k = f'당기순이익 줄 {len(ni)}개'
        pn[k] += 1; pn_examples[k].append((r['company'], r['document'], [x['label'] for x in ni][:4], s['cols'][:9])); continue
    cur = ni[1]
    total = num(cur['total'])
    nci = [num(v) for v in cur['nci']]
    sub_ = [num(v) for v in cur['parentSub']]
    if sub_ and sub_[0] is not None:
        val, how = sub_[0], '지배 소계 열'
    elif s['role']['nci'] and total is not None:
        val, how = total - sum(v or 0 for v in nci), '합계 − 비지배'
    elif total is not None:
        val, how = total, '비지배 열 없음(합계)'
    else:
        val, how = None, '값 없음'
    check = '' if total is None or net is None else ('합계=당기순이익' if abs(total - net) <= 2 else '합계≠당기순이익')
    pv = num(p.get('current'))
    st = p.get('status')
    disc = disclosed(r['filing'], 'con', '지배기업소유주지분순이익')
    if val is None:
        k = f'SCE 값 없음({st})'
    elif pv is not None and abs(val - pv) <= 2:
        k = f'일치({st}·{how})'
    else:
        k = f'불일치({st}·{how}·{check})'
    pn[k] += 1
    pn_examples[k].append((r['company'], r['document'], p.get('label'), p.get('current'), cur['label'], cur['parentSub'], cur['nci'], cur['total'], disc))
    details.append({'kind': 'parent_net', 'document': r['document'], 'filing': r['filing'], 'company': r['company'], 'market': r['market'], 'scope': 'con',
                    'result': k, 'bs_status': st, 'bs_label': p.get('label'), 'bs_value': p.get('current'), 'sce_row': cur['label'],
                    'sce_cols': how, 'sce_value': val, 'disclosed': disc})
print('\n[가설 2] 자본변동표 당기순이익 줄의 지배 몫 = 손익계산서 지배주주 순이익')
for k, v in pn.most_common():
    print(f'  {v:6d}  {k}')
for k in pn:
    if not k.startswith('일치'):
        print('  예:', k)
        for e in pn_examples[k][:6]:
            print('     ', e)

if len(sys.argv) > 2:
    with open(sys.argv[2], 'w', encoding='utf-8-sig', newline='') as fh:
        wr = csv.DictWriter(fh, fieldnames=list(details[0].keys()))
        wr.writeheader(); wr.writerows(details)
    print('details', sys.argv[2], len(details))
