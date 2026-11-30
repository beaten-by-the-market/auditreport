"""웹앱(kosdaq.html)의 계정 매칭과 엑셀 2026 규칙을 같은 입력으로 비교한다.

사용법 (저장소 루트에서, Node.js 필요):
    python account_detection/tools/webapp_compare/compare_webapp.py <kosdaq.html 경로> [2026 통합문서.xlsx]

- appmatch.js 가 kosdaq.html 에서 매칭 함수(auditLabel/auditMatchScore/문맥 점수/별칭표)를 원문 그대로 잘라 실행한다.
  웹앱 코드를 고친 뒤 다시 돌리면 개선 여부를 바로 확인할 수 있다.
- 비교 입력: ① 계정명 표기 변형 69종(정답 표시) ② 시나리오 S1·S4·S5 ③ 통합문서의 '복붙용'·'(값복)drt연결' 실제 재무제표.
- 표/열 구조(DRT 표 묶음, 금액 열 선택)는 비교하지 않는다. 계정 '줄' 판정만 비교한다.
"""
import sys, json, subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
for sub in ('reference','tests','tools'): sys.path.insert(0,str(ROOT/sub))
from account_finder import load_rules, line_matches, find_accounts
from scenarios import S1_ROWS,S4_ROWS,S5_ROWS
from xlsx_reader import Workbook
APP_HTML=sys.argv[1]; XLSX=sys.argv[2] if len(sys.argv)>2 else str(ROOT.parent/'legacy_excel'/'_260223_25사업연도_감사보고서검증.xlsx'); R=load_rules()
# 계정별 2026 엑셀 후보 패턴 (구간 무시, 줄 단위 판정)
def xl_match(acc,label):
    pats=[p for p in R['statements']['연결']['patterns'] if p.get('candidate',True) and (p['account']==acc or (acc=='자본금' and p['account']=='납입자본'))]
    return any(line_matches(label,p['required'],p['excluded']) for p in pats)
# (계정, 줄, 이 줄이 그 계정이어야 하는가)
V=[('자산총계','자산총계',1),('자산총계','자 산 총 계',1),('자산총계','Ⅳ. 자산총계(주석 5)',1),('자산총계','자산 합계',1),('자산총계','자산총계 합계',1),('자산총계','총자산',1),('자산총계','유동자산 합계',0),('자산총계','유동자산총계',0),
 ('부채총계','부채총계',1),('부채총계','부채 합계',1),('부채총계','총부채',1),('부채총계','부채와자본총계',0),('부채총계','유동부채 합계',0),
 ('자본총계','자본총계',1),('자본총계','자본 합계',1),('자본총계','총자본',1),('자본총계','부채와자본총계',0),('자본총계','지배기업 소유주지분 자본총계',0),
 ('자본금','자본금',1),('자본금','1. 자본금(주석 17)',1),('자본금','자 본 금',1),('자본금','납입자본',1),('자본금','보통주자본금',1),('자본금','자본잉여금',0),
 ('비지배지분','비지배지분',1),('비지배지분','Ⅱ. 비지배지분',1),('비지배지분','비지배주주지분',1),('비지배지분','비지배지분순이익',0),
 ('매출액','매출액',1),('매출액','Ⅰ. 매출액(주석 6)',1),('매출액','매출',1),('매출액','수익(매출액)',1),('매출액','영업수익',1),('매출액','영업수익(매출액)',1),('매출액','수익',1),('매출액','매출원가',0),('매출액','매출총이익',0),('매출액','영업외수익',0),('매출액','제품매출',0),
 ('영업이익','영업이익',1),('영업이익','영업이익(손실)',1),('영업이익','Ⅴ. 영업손실',1),('영업이익','영업손익',1),('영업이익','영업외손익',0),('영업이익','중단영업이익',0),
 ('법인세차감전계속사업이익','법인세비용차감전순이익',1),('법인세차감전계속사업이익','법인세비용차감전순이익(손실)',1),('법인세차감전계속사업이익','법인세비용차감전계속영업이익',1),('법인세차감전계속사업이익','계속영업법인세비용차감전순이익',1),('법인세차감전계속사업이익','법인세비용차감전 순손실',1),('법인세차감전계속사업이익','법인세차감전순이익',1),('법인세차감전계속사업이익','법인세비용',0),
 ('당기순이익','당기순이익',1),('당기순이익','당기순이익(손실)',1),('당기순이익','당기순손실',1),('당기순이익','연결당기순이익',1),('당기순이익','당기순손익',1),('당기순이익','계속영업당기순이익',0),('당기순이익','기본주당순이익',0),('당기순이익','비지배지분순이익',0),('당기순이익','총포괄이익',0),
 ('지배기업 소유주지분 순이익','지배기업소유주지분',1),('지배기업 소유주지분 순이익','지배기업 소유주지분',1),('지배기업 소유주지분 순이익','지배기업의 소유주에게 귀속되는 당기순이익',1),('지배기업 소유주지분 순이익','지배기업소유주지분순이익(손실)',1),('지배기업 소유주지분 순이익','지배기업의 소유주',1),('지배기업 소유주지분 순이익','지배주주지분',1),('지배기업 소유주지분 순이익','지배기업 소유주지분 순손실',1),('지배기업 소유주지분 순이익','비지배지분',0)]
# 전체 재무제표: 구간을 나눠 앱(BS/IS 표 묶음)과 같은 입력으로
def split(rows):
    lines=[str(r[0]) if r and r[0] is not None else '' for r in rows]
    res=find_accounts(lines,R,'연결'); st=res.section_states
    n=len(st['재무상태표']); bs=[i for i in range(n) if st['재무상태표'][i]>=1]; is_=[i for i in range(n) if st['손익계산서'][i]>=1]
    return lines,res,{'BS':[lines[i] for i in bs],'IS':[lines[i] for i in is_]},{'BS':bs[0] if bs else 0,'IS':is_[0] if is_ else 0}
wb=Workbook(XLSX)
def sheet_rows(name):
    c=wb.read_sheet(name); n=max(r for r,_ in c); g=[[None]*8 for _ in range(n)]
    for (r,col),cell in c.items():
        if col<=8: g[r-1][col-1]=cell.value
    return g
STMTS={'S1':S1_ROWS,'S4':S4_ROWS,'S5':S5_ROWS,'복붙용(실제)':sheet_rows('복붙용'),'drt연결(실제,한국기업평가)':sheet_rows('(값복)drt연결')}
FIELDS=[('자산총계','BS'),('부채총계','BS'),('자본총계','BS'),('자본금','BS'),('비지배지분','BS'),('매출액','IS'),('영업이익','IS'),('법인세차감전계속사업이익','IS'),('당기순이익','IS'),('지배기업 소유주지분 순이익','IS')]
payload={'variants':[[a,l] for a,l,_ in V],'statements':[]}
xlres={}
for nm,rows in STMTS.items():
    lines,res,parts,off=split(rows); xlres[nm]=(lines,res)
    payload['statements'].append({'fields':FIELDS,'BS':parts['BS'],'IS':parts['IS'],'offset':off})
APPNAME={'법인세차감전계속사업이익':'법인세비용차감전계속사업이익'}
for s in payload['statements']:
    s['fields']=[[APPNAME.get(a,a),st] for a,st in s['fields']]
for v in payload['variants']: v[0]=APPNAME.get(v[0],v[0])
out=json.loads(subprocess.run(['node',str(Path(__file__).with_name('appmatch.js')),APP_HTML],input=json.dumps(payload,ensure_ascii=False),capture_output=True,text=True,encoding='utf-8').stdout)
print('### 1) 표기 변형 배터리  (O=그 계정으로 인식, -=인식 안 함, ✓=정답과 같음, ✗=틀림)')
print(f"{'계정':<16}{'줄':<34}{'정답':<4}{'엑셀2026':<9}{'앱':<9}")
stats={'xl':[0,0],'app':[0,0]}
for (a,l,truth),o in zip(V,out['variants']):
    xm=xl_match(a,l); am=o['score']>0
    xs='O' if xm else '-'; as_='O' if am else '-'
    xok=xm==bool(truth); aok=am==bool(truth)
    stats['xl'][xok]+=1; stats['app'][aok]+=1
    flag='' if xok and aok else '  <==' 
    print(f"{a:<16}{l:<34}{'O' if truth else '-':<4}{xs+(' ✓' if xok else ' ✗'):<9}{as_+(' ✓' if aok else ' ✗')+(f"({o['score']})" if am else ''):<9}{flag}")
print('맞은 수: 엑셀', stats['xl'][1],'/',len(V),'  앱', stats['app'][1],'/',len(V))
print('\n### 2) 전체 재무제표 (줄 번호와 그 줄 텍스트)')
for (nm,(lines,res)),o in zip(xlres.items(),out['statements']):
    print('--',nm)
    for (acc,_),(appacc,_) in zip(FIELDS,[(APPNAME.get(a,a),s) for a,s in FIELDS]):
        x=res.accounts.get(acc); xl=x.line if x else None
        ap=o.get(appacc)
        apl=ap['line'] if ap else None
        same='  <== 다름' if xl!=apl else ('  <== 앱은 확인필요' if ap and ap['ambiguous'] else '')
        amb=' (후보 %d개→확인필요)'%ap['count'] if ap and ap['ambiguous'] else ''
        print(f"   {acc:<16} 엑셀 {str(xl):>4} {repr(lines[xl-1][:20]) if xl else '':<24} 앱 {str(apl):>4} {repr(lines[apl-1][:20]) if apl else '':<24}{amb}{same}")
