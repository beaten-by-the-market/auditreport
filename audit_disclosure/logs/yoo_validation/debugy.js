// node debugy.js <report key> [stmt] : 개선판 유가 화면의 시트 변환·구간·행 목록 출력
const fs=require('fs'),path=require('path'),zlib=require('zlib');const {JSDOM,VirtualConsole}=require('jsdom');
const [, , KEY, STMT='BS']=process.argv;const APP=path.resolve(__dirname,'../../../yoo_html/2026-12-matching');
let html=fs.readFileSync(path.join(APP,'kospi.html'),'utf8').replace(/<script src="\.\/([^"]+\.js)"><\/script>/g,(m,rel)=>'<script>'+fs.readFileSync(path.join(APP,rel),'utf8')+'\n</script>');
const w=new JSDOM(html,{runScripts:'dangerously',virtualConsole:new VirtualConsole()}).window;
const src=fs.readFileSync(path.join(__dirname,'run_batch.js'),'utf8');const fn=src.slice(src.indexOf('function sheetCells'),src.indexOf('/* ── 실행'));
const sheetCells=eval('('+fn.replace('function sheetCells','function')+')');
const data=JSON.parse(zlib.gunzipSync(fs.readFileSync([path.join(__dirname,'out/corpus-audit/reports_section',KEY+'.json.gz'),path.join(__dirname,'reports_section',KEY+'.json.gz')].find(f=>fs.existsSync(f)))));
const cells=sheetCells(w,data.xml);const book=w.eval('book');book.sep=cells;
const rows=w.sheetRows(cells);console.log('ranges',JSON.stringify(w.findStatementRanges(rows)),'dates',w.kpReportDates(cells));
const {rows:list}=w.kpStatementRows(rows,STMT);console.log(list.slice(0,80).map(r=>r.row+' '+r.label+' | '+r.current+' | '+r.prior+' | '+r.unit).join('\n'));
if(process.argv[4]){const r=w.kpResolve('con','sep',process.argv[4],process.argv[5]||[],STMT);console.log(JSON.stringify(r.resolved));}
