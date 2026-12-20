// node cand.js <K|Y> <문서키> <stmt> <행 필터 정규식> : 화면이 계정 후보를 찾는 표 묶음에 실제로 어떤 재무제표 표가 들어 있는지 출력
const fs=require('fs'),path=require('path'),zlib=require('zlib');const {JSDOM,VirtualConsole}=require('jsdom');
const [, , M, KEY, STMT, RE]=process.argv;const APP=path.resolve(__dirname,'../../../yoo_html/2026-12-matching');
let html=fs.readFileSync(path.join(APP,M==='K'?'kosdaq.html':'kospi.html'),'utf8').replace(/<script src="\.\/([^"]+\.js)"><\/script>/g,(m,rel)=>'<script>'+fs.readFileSync(path.join(APP,rel),'utf8')+'\n</script>');
const w=new JSDOM(html,{runScripts:'dangerously',virtualConsole:new VirtualConsole()}).window;
const data=JSON.parse(zlib.gunzipSync(fs.readFileSync([path.join(__dirname,'out/corpus-audit/reports_section',KEY+'.json.gz'),path.join(__dirname,'reports_section',KEY+'.json.gz')].find(f=>fs.existsSync(f)))));
const re=new RegExp(RE);
if(M==='K'){const xml=new w.DOMParser().parseFromString(data.xml,'text/xml');const st=w.extractStmts(xml);w.eval('S').stmts.sep=st;
  (st[STMT]||[]).forEach((t,ti)=>console.log('표',ti,'첫 행:',[...t.querySelectorAll('TR')].slice(0,2).map(tr=>w.gTxt(tr)).join(' / ').slice(0,90)));
  for(const r of w.drtRows('sep',STMT)) if(re.test(r.label)) console.log(' 후보행 표',r.ti,r.ri,r.label,r.current);}
else{const src=fs.readFileSync(path.join(__dirname,'run_batch.js'),'utf8');const fn=src.slice(src.indexOf('function sheetCells'),src.indexOf('/* ── 실행'));
  const sheetCells=eval('('+fn.replace('function sheetCells','function')+')');const cells=sheetCells(w,data.xml);w.eval('book').sep=cells;
  const rows=w.sheetRows(cells);console.log(JSON.stringify(w.findStatementRanges(rows)));
  for(const r of w.kpStatementRows(rows,STMT).rows) if(re.test(r.label)) console.log(' 후보행',r.row,r.statementKey,r.label,r.current);}
