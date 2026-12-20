// node spacprobe.js <key> : 재무상태표 앞쪽에서 회사명이 어디 있는지 본다
const fs=require('fs'),path=require('path'),zlib=require('zlib');const {JSDOM,VirtualConsole}=require('jsdom');
const APP=path.resolve(__dirname,'../../../yoo_html/2026-12-matching');
let html=fs.readFileSync(path.join(APP,'kosdaq.html'),'utf8').replace(/<script src="\.\/([^"]+\.js)"><\/script>/g,(m,rel)=>'<script>'+fs.readFileSync(path.join(APP,rel),'utf8')+'\n</script>');
const w=new JSDOM(html,{runScripts:'dangerously',virtualConsole:new VirtualConsole()}).window;
const key=process.argv[2];
const data=JSON.parse(zlib.gunzipSync(fs.readFileSync(path.join(__dirname,'out/corpus-audit/reports_section',key+'.json.gz'))));
const xml=new w.DOMParser().parseFromString(data.xml,'text/xml');const st=w.extractStmts(xml);
const t=st.BS[0];let p=t,out=[];for(let i=0;i<4&&p;i++){p=p.previousElementSibling;if(p)out.push(p.tagName+': '+p.textContent.replace(/\s+/g,' ').slice(0,160));}
console.log(out.join('\n'));console.log('TABLE0:',t.textContent.replace(/\s+/g,' ').slice(0,200));
