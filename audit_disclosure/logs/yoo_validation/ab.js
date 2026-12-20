// node ab.js <문서키> : 주당이익 구간 규칙이 있는 공용 모듈과 뺀 공용 모듈로 같은 코스닥 문서의 당기순이익 선택을 비교
const fs=require('fs'),path=require('path'),zlib=require('zlib');const {JSDOM,VirtualConsole}=require('jsdom');
const APP=path.resolve(__dirname,'../../../yoo_html/2026-12-matching');const KEY=process.argv[2];
const am=fs.readFileSync(path.join(APP,'audit-matching.js'),'utf8');
const off=am.replace("if (inPerShare && name === NET && !perShare.test(n)) return;","");
for(const [tag,src] of [['규칙 있음',am],['규칙 없음',off]]){
  const html=fs.readFileSync(path.join(APP,'kosdaq.html'),'utf8').replace(/<script src="\.\/([^"]+\.js)"><\/script>/g,(m,rel)=>'<script>'+(rel==='audit-matching.js'?src:fs.readFileSync(path.join(APP,rel),'utf8'))+'\n</script>');
  const w=new JSDOM(html,{runScripts:'dangerously',virtualConsole:new VirtualConsole()}).window;
  const f=[path.join(__dirname,'out/corpus-audit/reports_section',KEY+'.json.gz'),path.join(__dirname,'reports_section',KEY+'.json.gz')].find(x=>fs.existsSync(x));
  const xml=new w.DOMParser().parseFromString(JSON.parse(zlib.gunzipSync(fs.readFileSync(f))).xml,'text/xml');w.eval('S').stmts.con=w.extractStmts(xml);
  const r=w.resolveDrtField('con',{sec:'con',stmt:'IS',label:'당기순이익'});console.log(tag,JSON.stringify(r&&{label:r.label,ti:r.ti,ri:r.ri,cur:r.current,amb:r.ambiguous,count:r.count}));
}
