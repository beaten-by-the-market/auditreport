// kosdaq.html 에서 매칭 관련 코드만 원문 그대로 잘라 와 실행한다.
const fs=require('fs');
const html=fs.readFileSync(process.argv[2],'utf8');
function slice(startPat,endPat){const a=html.indexOf(startPat);if(a<0)throw new Error('not found '+startPat);const b=html.indexOf(endPat,a);return html.slice(a,b);}
let code='';
code+=slice('const AUDIT_ITEM_ALIASES','function auditProfitLossText');
code+=slice('const EQUITY_ALIASES','const S={');
code+=slice('function stripItemPrefix','function fieldKey');
code+=slice('function stripNoteRef','// colspan이 있는 TBODY');
code+='\nmodule.exports={AUDIT_ITEM_ALIASES,ALIASES,EQUITY_ALIASES,NCI_ALIASES,auditLabel,auditMatchScore,auditAttributionContext,auditAttributionScore,normLabel,stripNoteRef};';
const m={exports:{}};new Function('module','exports',code)(m,m.exports);
const L=m.exports;
function aliasesFor(label){return [...(L.AUDIT_ITEM_ALIASES[label]||[]),...(L.ALIASES[label]||[label])].map(x=>L.normLabel(L.stripNoteRef(x))).filter(Boolean);}
// findDrtField 의 행 루프와 동일한 점수·문맥·동점 처리 (표/열 처리는 제외)
function findLabel(rows,label,extraAliases){
  const aliases=extraAliases?extraAliases.map(x=>L.normLabel(L.stripNoteRef(x))):aliasesFor(label);
  const cand=[];let ctx=null;
  rows.forEach((raw,ri)=>{const clean=L.stripNoteRef(raw);ctx=L.auditAttributionContext(ctx,clean);
    const cs=L.auditAttributionScore(label,ctx);const ns=L.auditMatchScore(L.normLabel(clean),aliases,[]);
    const sc=ns&&cs>=0?ns+cs:0;if(sc)cand.push({ri,label:raw,score:sc});});
  if(!cand.length)return null;cand.sort((a,b)=>b.score-a.score||a.ri-b.ri);
  const top=cand.filter(x=>x.score===cand[0].score);return {...top[0],ambiguous:top.length>1,count:top.length};
}
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const out={};
if(input.variants){out.variants=input.variants.map(([acc,lab])=>({acc,lab,score:L.auditMatchScore(L.normLabel(L.stripNoteRef(lab)),
   acc==='비지배지분'?L.NCI_ALIASES.map(x=>L.normLabel(x)):aliasesFor(acc),[])}));}
if(input.statements){out.statements=input.statements.map(st=>{const r={};for(const [acc,stmt] of st.fields){
   const rows=st[stmt];const f=acc==='비지배지분'?findLabel(rows,acc,L.NCI_ALIASES):findLabel(rows,acc);
   r[acc]=f?{line:st.offset[stmt]+f.ri+1,label:f.label,ambiguous:f.ambiguous,count:f.count}:null;}return r;});}
process.stdout.write(JSON.stringify(out));
