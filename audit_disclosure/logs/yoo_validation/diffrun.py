# python diffrun.py <기준 폴더> <새 폴더> : 공시 항목·첨부 검사 결과 차이 요약
import json,glob,sys
from collections import Counter
A,B=sys.argv[1:3]
def load(d,pat):
    out={}
    for p in sorted(glob.glob(f'out/corpus-audit/{d}/{pat}_*.jsonl')):
        for l in open(p,encoding='utf-8'):
            r=json.loads(l); out[r.get('id') or r.get('document')+r.get('market','')]=r
    return out
o=load(A,'run_batch'); n=load(B,'run_batch')
print('filings',len(o),len(n),'errors',sum(1 for r in n.values() if r.get('error')))
c=Counter(); ex=[]
for k,r in n.items():
    old={(i['item'],i['period']):i for i in o[k]['items']}
    for i in r['items']:
        p=old.get((i['item'],i['period']))
        if p and (p['status']!=i['status'] or p.get('label')!=i.get('label')):
            c[(p['status'],i['status'])]+=1; ex.append((r['name'],k,i['item'],i['period'],p['status'],i['status'],p.get('label'),i.get('label'),(i.get('reason') or '')[-70:]))
print(c)
for e in (ex if len(sys.argv)>3 else ex[:60]): print(e)
ao=load(A,'audit_attachments'); an=load(B,'audit_attachments')
ch=[k for k in an if k in ao and json.dumps(ao[k],sort_keys=True)!=json.dumps(an[k],sort_keys=True)]
print('attachments',len(ao),len(an),'changed',len(ch))
for k in ch[:15]:
    fo={f['field']:f for f in ao[k]['fields']}
    for f in an[k]['fields']:
        g=fo.get(f['field'])
        if g!=f: print(' ',an[k]['company'],k,f['field'],(g or {}).get('status'),'->',f['status'],(g or {}).get('label'),'->',f.get('label'))
