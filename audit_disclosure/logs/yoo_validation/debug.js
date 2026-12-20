// node debug.js <K|Y> <report key> : 개선판 화면에서 재무제표 묶기·결산일·주요 계정 결과를 출력
const fs=require('fs'),path=require('path'),zlib=require('zlib');const {JSDOM,VirtualConsole}=require('jsdom');
const [, , MARKET, KEY, FIELD]=process.argv;const APP=path.resolve(__dirname,'../../../yoo_html/2026-12-matching');
let html=fs.readFileSync(path.join(APP,MARKET==='K'?'kosdaq.html':'kospi.html'),'utf8').replace(/<script src="\.\/([^"]+\.js)"><\/script>/g,(m,rel)=>'<script>'+fs.readFileSync(path.join(APP,rel),'utf8')+'\n</script>');
const w=new JSDOM(html,{runScripts:'dangerously',virtualConsole:new VirtualConsole()}).window;
const data=JSON.parse(zlib.gunzipSync(fs.readFileSync(path.join(__dirname,'reports_section',KEY+'.json.gz'))));
if(MARKET==='K'){
  const xml=new w.DOMParser().parseFromString(data.xml,'text/xml');const st=w.extractStmts(xml);const S=w.eval('S');S.stmts.sep=st;
  console.log('stmts',Object.fromEntries(Object.entries(st).map(([k,v])=>[k,v.length])),'texts',JSON.stringify(st.BS?.texts||[]).slice(0,300));
  console.log('dates',w.reportDates('sep'),'unit',JSON.stringify(w.detectStatementUnit('sep','BS')));
  for(const label of (FIELD?[FIELD]:['자산총계','부채총계','자본총계','자본금','매출액','영업이익','법인세비용차감전계속사업이익','당기순이익','지배기업 소유주지분 순이익'])){
    const stmt=['자산총계','부채총계','자본총계','자본금'].includes(label)?'BS':'IS';
    const r=w.resolveDrtField('sep',{sec:'sep',stmt,label});console.log(label,JSON.stringify(r&&{label:r.label,current:r.current,prior:r.prior,amb:r.ambiguous,count:r.count,reason:r.reason,ti:r.ti,ri:r.ri,exc:r.exception}));
  }
  if(FIELD)console.log(w.drtRows('sep',['자산총계','부채총계','자본총계','자본금'].includes(FIELD)?'BS':'IS').map(r=>r.label+' | '+r.current+' | '+r.prior).join('\n'));
}
