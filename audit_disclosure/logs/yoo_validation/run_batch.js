// 원본·개선판 Yoo HTML 을 jsdom 으로 띄워 실제 계정 매칭·비교 함수를 호출한다.
//   node run_batch.js <orig|new> <K|Y> <out.jsonl> [shard/of] [접수번호,...]
// 입력: filings.json(공시 본문 값), documents.json(첨부 결산일), cached_prior.json(상장 전 캐시), reports/*.json.gz
const fs = require('fs'), path = require('path'), zlib = require('zlib');
const {JSDOM, VirtualConsole} = require('jsdom');
const [, , VERSION, MARKET, OUT, SHARD, ONLY] = process.argv;
const ROOT = path.resolve(__dirname, '../../..');
const APP = VERSION === 'new' ? path.join(ROOT, 'yoo_html/2026-12-matching') : path.join(__dirname, 'original');
const ASSETS = path.join(ROOT, 'yoo_html/2026-12-matching');
const HTML = path.join(APP, MARKET === 'K' ? 'kosdaq.html' : 'kospi.html');

function loadPage() {
  let html = fs.readFileSync(HTML, 'utf8');
  html = html.replace(/<script src="\.\/([^"]+\.js)"><\/script>/g, (m, rel) => {
    const file = fs.existsSync(path.join(APP, rel)) ? path.join(APP, rel) : path.join(ASSETS, rel);
    return '<script>' + fs.readFileSync(file, 'utf8').replace(/<\/script>/gi, '<\\/script>') + '\n</script>';
  });
  const vc = new VirtualConsole();
  vc.on('jsdomError', e => { if (!/Not implemented/.test(e.message)) process.stderr.write('jsdom: ' + e.message + '\n'); });
  const dom = new JSDOM(html, {runScripts: 'dangerously', virtualConsole: vc, pretendToBeVisual: false});
  const w = dom.window;
  w.alert = () => {};
  // 화면 그리기는 배치에서 생략 (판정 함수만 사용)
  for (const name of ['renderResults', 'renderSummary', 'renderViewerHeader', 'renderDraft', 'renderViewer', 'renderPriorList', 'kpRenderPriors'])
    if (typeof w[name] === 'function') w.eval(`${name}=function(){}`);
  return w;
}

const input = process.env.YOO_VALIDATION_INPUT || __dirname;
const filings = JSON.parse(fs.readFileSync(path.join(input, 'filings.json'), 'utf8'));
const documents = JSON.parse(fs.readFileSync(path.join(input, 'documents.json'), 'utf8'));
const cached = JSON.parse(fs.readFileSync(path.join(__dirname, 'cached_prior.json'), 'utf8'));
const report = key => {
  const f = [path.join(input, 'reports_section'), path.join(__dirname, 'reports_section'), path.join(__dirname, 'reports')]
    .map(dir => path.join(dir, key + '.json.gz')).find(file => fs.existsSync(file));
  return f ? JSON.parse(zlib.gunzipSync(fs.readFileSync(f))) : null;
};

/* ── 과거 감사보고서 후보: 같은 회사·같은 범위, 현재 공시 접수일까지 받은 첨부 (prior.py 와 같은 기준) ── */
const byCorp = new Map();
for (const f of filings) {
  for (const scope of ['con', 'sep']) {
    const d = f.docs[scope];
    if (!d || d.status !== 'ok' || !d.key || !documents[d.key]?.parsed) continue;
    const list = byCorp.get(f.corp) || []; byCorp.set(f.corp, list);
    const conNumbers = Object.keys(f.fields || {}).some(k => k.startsWith('con.') && !/종속회사수/.test(k));
    list.push({key: d.key, scope, received: f.date, filing: f.id, dates: documents[d.key].dates,
      separateOnly: scope === 'sep' && f.docs.con?.status === 'absent' && !conNumbers, source: 'exchange'});
  }
}
for (const c of cached) {
  if (!documents[c.key]?.parsed) continue;
  const list = byCorp.get(c.corp) || []; byCorp.set(c.corp, list);
  list.push({key: c.key, scope: c.scope, received: c.received, filing: null, dates: documents[c.key].dates,
    separateOnly: false, source: c.source || 'cache', asOf: c.as_of});
}
function priorCandidates(f, currentKeys) {
  const all = (byCorp.get(f.corp) || []).filter(x => !currentKeys.includes(x.key) && String(x.received) <= f.date && (x.source !== 'cache' || !x.asOf || x.asOf >= f.date || true));
  const best = new Map();
  for (const x of all) {
    const id = x.scope + '|' + x.dates[0];
    const prev = best.get(id);
    if (!prev || String(x.received) > String(prev.received) || (String(x.received) === String(prev.received) && x.key > prev.key)) best.set(id, x);
  }
  return [...best.values()];
}

/* ── 공시 본문 값 → 화면 입력 ── */
const KQ_FIELD = {'자산총계': 'ast', '부채총계': 'lib', '자본총계': 'eq', '자본금': 'cap', '매출액': 'rev', '영업이익': 'oi',
  '법인세비용차감전계속사업이익': 'pbt', '당기순이익': 'ni', '지배기업소유주지분순이익': 'pni'};
function fieldValue(f, key, period) {
  const v = f.fields[key]?.[period];
  if (v != null) return v;
  if (/\.매출액$/.test(key)) return f.fields[key + '(재화의판매및용역의제공에따른수익액에한함)']?.[period] ?? '';
  return '';
}
function conRequired(f) {
  const conNumbers = Object.keys(f.fields).some(k => k.startsWith('con.') && !/종속회사수/.test(k));
  return conNumbers || f.docs.con?.status === 'ok';
}
const PRETAX = 'pretax_loss.';
function unitForms(f) {
  const v = (k, p) => f.fields[k]?.[p] ?? '';
  const ci = Object.keys(f.fields).find(k => /^cap_impair\.자본잠식률/.test(k));
  const eq = 'cap_impair.자기자본[지배회사또는지주회사인경우에는비지배지분제외]';
  const forms = [];
  if (Object.keys(f.fields).some(k => k.startsWith('cap_impair.')))
    forms.push({key: 'capitalImpairment', rows: [['구분', '당해사업연도', '직전사업연도'],
      ['자본잠식률(%)', v(ci, 'T'), v(ci, 'T-1')], ['자기자본[비지배지분 제외]', v(eq, 'T'), v(eq, 'T-1')],
      ['자본금', v('cap_impair.자본금', 'T'), v('cap_impair.자본금', 'T-1')]]});
  if (Object.keys(f.fields).some(k => k.startsWith(PRETAX))) {
    const p = ['T', 'T-1', 'T-2'];
    forms.push({key: 'pretaxLossRate', rows: [['구분', '당해사업연도', '직전사업연도', '전전사업연도'],
      ['(법인세비용차감전계속사업손실/자기자본)×100(%)', ...p.map(x => v(PRETAX + '(법인세비용차감전계속사업손실/자기자본)×100(%)', x))],
      ['법인세비용차감전계속사업손실', ...p.map(x => v(PRETAX + '법인세비용차감전계속사업손실', x))],
      ['리픽싱조건부 금융부채 평가손실 제외 여부', ...p.map(x => v(PRETAX + '리픽싱조건부금융부채평가손실제외여부', x))],
      ['자기자본[지배회사 또는 지주회사인 경우에는 비지배지분 포함]', ...p.map(x => v(PRETAX + '자기자본[지배회사또는지주회사인경우에는비지배지분포함]', x))]]});
  }
  const op = 'op_loss.영업손실(지배회사인경우에는별도재무제표,지주회사인경우에는연결재무제표)';
  if (f.fields[op]) forms.push({key: 'operatingLoss', rows: [['구분', 'T', 'T-1', 'T-2', 'T-3', 'T-4'],
    ['영업손실', ...['T', 'T-1', 'T-2', 'T-3', 'T-4'].map(x => v(op, x))]]});
  return forms;
}
// 유가 화면은 감사보고서를 엑셀 시트에 붙여넣은 셀을 읽는다. 원문 문단과 표 행을 순서대로 한 행씩 펼친다.
function sheetCells(w, xmlText) {
  const m = new w.Map();
  const doc = new w.DOMParser().parseFromString(xmlText, 'text/xml');
  const sections = [...doc.querySelectorAll('SECTION-1')];
  const sec = sections.find(section => {
    const title = [...section.children].find(node => node.tagName === 'TITLE')?.textContent.replace(/\s+/g, '') || '';
    return title.includes('재무제표') && !/주석|감사보고서/.test(title);
  }) || sections[0];
  let row = 0, inEquity = false;
  const col = i => { let s = ''; for (let n = i + 1; n > 0; n = Math.floor((n - 1) / 26)) s = String.fromCharCode(65 + (n - 1) % 26) + s; return s; };
  function blocks(section) {
    return [...section.children].flatMap(node =>
      ['TABLE-GROUP', 'LIBRARY', 'INSERTION', 'SECTION-2', 'SECTION-3'].includes(node.tagName) ? blocks(node) : [node]);
  }
  for (const node of sec ? blocks(sec) : []) {
    if (node.tagName === 'P' || (node.tagName === 'TITLE' && node.parentElement !== sec)) {
      const t = node.textContent.trim();
      if (t) m.set('A' + (++row), t);
    }
    if (node.tagName !== 'TABLE') continue;
    // 자본변동표는 실제 엑셀처럼 세로 병합 칸(ROWSPAN) 자리를 비워 둔다(다른 재무제표는 기존 변환 유지)
    const text = node.textContent.replace(/\s+/g, '');
    if (/자본변동표/.test(text)) inEquity = true;
    else if (/현금흐름표|재무상태표|손익계산서/.test(text)) inEquity = false;
    const pending = [];
    for (const tr of node.querySelectorAll('TR')) {
      row++; let c = 0;
      const skip = () => { while (inEquity && pending[c] > 0) { pending[c]--; c++; } };
      for (const td of tr.children) {
        skip();
        const t = td.textContent.trim();
        if (t) m.set(col(c) + row, t);
        const cs = Math.max(1, parseInt(td.getAttribute('COLSPAN') || '1', 10) || 1);
        const rs = Math.max(1, parseInt(td.getAttribute('ROWSPAN') || '1', 10) || 1);
        if (inEquity && rs > 1) for (let k = 0; k < cs; k++) pending[c + k] = rs - 1;
        c += cs;
      }
      skip();
    }
  }
  return m;
}

/* ── 실행 ── */
function main() {
const w = loadPage();
const out = fs.createWriteStream(OUT);
const [shard, of] = (SHARD || '0/1').split('/').map(Number);
const only = ONLY ? new Set(ONLY.split(',')) : null;
let n = 0;
const started = Date.now();
for (const f of filings) {
  if (f.market !== MARKET) continue;
  if (only && !only.has(f.id)) continue;
  if ((n++ % of) !== shard) continue;
  const rec = {id: f.id, corp: f.corp, name: f.name, market: f.market, year: f.date.slice(0, 4), date: f.date, version: VERSION, items: [], error: null, docs: {}};
  try {
    const needCon = conRequired(f);
    const docs = {};
    for (const scope of ['con', 'sep']) {
      const d = f.docs[scope];
      rec.docs[scope] = !d ? 'none' : d.status !== 'ok' ? d.status : !documents[d.key] ? 'not_converted' : !documents[d.key].parsed ? 'no_table' : 'ok';
      if (rec.docs[scope] === 'ok') docs[scope] = {key: d.key, data: report(d.key)};
    }
    rec.docs.etc = f.docs.etc?.status || 'none';
    rec.conRequired = needCon;
    const priors = priorCandidates(f, Object.values(docs).map(d => d.key));
    rec.priors = priors.map(p => ({scope: p.scope, end: p.dates[0], key: p.key, source: p.source, separateOnly: p.separateOnly}));
    if (MARKET === 'K') runKosdaq(w, f, docs, needCon, priors, rec); else runKospi(w, f, docs, needCon, priors, rec);
  } catch (e) { rec.error = String(e && e.stack || e).slice(0, 400); }
  out.write(JSON.stringify(rec) + '\n');
}
out.end(() => process.stderr.write(`${VERSION} ${MARKET} shard ${shard}/${of}: ${Math.round((Date.now() - started) / 1000)}s\n`));
}

if (require.main === module) main();
module.exports = {filings, documents, cached, loadPage, report, sheetCells};

function runKosdaq(w, f, docs, needCon, priors, rec) {
  const S = w.eval('S');
  if (VERSION === 'new') w.eval('S.priorFiles=[];S.priorSepOnly=new Set();');
  w.eval('S.drt={con:null,sep:null};S.stmts={con:null,sep:null};S.files={draft:null,con:null,sep:null};S.customAliases={};');
  const draft = {};
  for (const [label, code] of Object.entries(KQ_FIELD)) {
    for (const [sec, src] of [['con', 'con.'], ['sep', 'main.']]) {
      draft[`${sec}_${code}_c`] = fieldValue(f, src + label, 'T');
      draft[`${sec}_${code}_p`] = fieldValue(f, src + label, 'T-1');
    }
  }
  S.draft = w.JSON.parse(JSON.stringify(draft));
  S.conRequired = needCon;
  S.unitForms = w.JSON.parse(JSON.stringify(unitForms(f)));
  S.files.draft = {name: 'draft'};
  const parser = new w.DOMParser();
  for (const scope of ['con', 'sep']) {
    if (!docs[scope]) continue;
    const xml = parser.parseFromString(docs[scope].data.xml, 'text/xml');
    const stmts = w.extractStmts(xml);
    if (!stmts) { rec.docs[scope + 'Stmts'] = 'none'; continue; }
    S.drt[scope] = xml; S.stmts[scope] = stmts; S.files[scope] = {name: scope};
  }
  if (VERSION === 'new') {
    const sepOnly = [];
    for (const p of priors) {
      const data = report(p.key); if (!data) continue;
      const xml = parser.parseFromString(data.xml, 'text/xml');
      const stmts = w.extractStmts(xml); if (!stmts) continue;
      w.addPriorReport(p.key, xml, stmts, p.scope);
      if (p.separateOnly && !priors.some(q => q.scope === 'con' && q.dates[0] === p.dates[0])) sepOnly.push(p.dates[0]);
    }
    S.priorSepOnly = new w.Set(sepOnly);
  }
  S.results = {}; S.unitResults = {}; S.verified = false;
  if (VERSION === 'new') { S.historyCorp = f.corp; S.historyAsOf = f.date; S.historyAsOfRcept = f.id; }
  S.draftPeriod = {currentEnd: fieldValue(f, 'main.결산기간_종료일', 'T'),
    priorStart: fieldValue(f, 'main.결산기간_시작일', 'T-1'), priorEnd: fieldValue(f, 'main.결산기간_종료일', 'T-1')};
  w.verifyAll();
  const meta = w.eval('META');
  if (!S.verified) {
    // 화면이 사전 점검에서 멈춘 경우(재무제표를 읽지 못함 등): 모든 본문 항목을 확인 필요로 기록
    const why = !S.stmts.sep ? '별도 감사보고서에서 재무제표를 읽지 못해 검증이 실행되지 않았습니다.' : '연결 감사보고서에서 재무제표를 읽지 못해 검증이 실행되지 않았습니다.';
    for (const fd of w.eval('FIELDS')) {
      if (fd.sec === 'con' && !needCon) continue;
      for (const [id, p] of [[fd.c, 'T'], [fd.p, 'T-1']]) {
        const d = S.draft[id], blank = d == null || /^\s*[-–—]?\s*$/.test(String(d));
        rec.items.push({item: `${fd.sec}.${fd.label}`, period: p, status: blank ? 'miss' : 'warn', category: blank ? null : 'statement_missing', reason: blank ? '' : why, draft: d});
      }
    }
    rec.precheckFailed = true;
    return;
  }
  for (const [id, r] of Object.entries(S.results || {})) {
    const m = meta[id];
    rec.items.push({item: `${m.sec}.${m.label}`, period: id.endsWith('_c') ? 'T' : 'T-1', status: r.status, category: r.category || null,
      reason: r.reason || '', label: r.info?.label ?? r.label ?? null, drt: r.info?.drt ?? null, ti: r.info?.tIdx ?? null, ri: r.info?.rIdx ?? null,
      stmt: r.info?.stmt ?? null, rowLabel: r.info?.rowLabel ?? null,
      value: r.drt ?? null, draft: r.draft ?? null, unit: r.unit ?? null, ref: r.reference || null});
  }
  for (const [dp, r] of Object.entries(S.unitResults || {})) {
    rec.items.push({item: 'unit.' + dp, period: null, status: r.status, category: r.category || null, reason: r.reason || '',
      label: r.info?.label ?? r.label ?? null, drt: r.info?.drt ?? null, ti: r.info?.tIdx ?? null, ri: r.info?.rIdx ?? null,
      stmt: r.info?.stmt ?? null, rowLabel: r.info?.rowLabel ?? null,
      value: r.expected ?? null, draft: r.draft ?? null, ref: r.reference || null});
  }
}

function runKospi(w, f, docs, needCon, priors, rec) {
  const book = w.eval('book');
  w.eval("book.sep=null;book.con=null;customAliases={};");
  if (VERSION === 'new') w.eval('kpClearPriors()');
  for (const scope of ['con', 'sep']) if (docs[scope]) book[scope] = sheetCells(w, docs[scope].data.xml);
  book.conRequired = needCon;
  if (VERSION === 'new') {
    const sepOnly = [];
    for (const p of priors) {
      const data = report(p.key); if (!data) continue;
      w.kpAddPrior(p.key, sheetCells(w, data.xml), p.scope);
      if (p.separateOnly && !priors.some(q => q.scope === 'con' && q.dates[0] === p.dates[0])) sepOnly.push(p.dates[0]);
    }
    book.priorSepOnly = new w.Set(sepOnly);
  }
  // 단위서식
  const facts = {};
  const v = (k, p) => f.fields[k]?.[p] ?? '';
  const ci = Object.keys(f.fields).find(k => /^cap_impair\.자본잠식률/.test(k));
  const raw = {'91567-35': v(ci, 'T'), '91567-36': v(ci, 'T-1'),
    '91567-37': v('cap_impair.자본총계[지배회사또는지주회사인경우에는비지배지분제외]', 'T'), '91567-38': v('cap_impair.자본총계[지배회사또는지주회사인경우에는비지배지분제외]', 'T-1'),
    '91567-39': v('cap_impair.자본금', 'T'), '91567-40': v('cap_impair.자본금', 'T-1')};
  for (const [id, value] of Object.entries(raw)) facts[id] = {dpId: id, rawValue: value, source: 'batch'};
  const periodDef = (w.KOSPI_AUDIT_DP_MAPPING || []).find(d => d.key === 'sep|결산기간 종료일|당해');
  if (periodDef) facts[periodDef.dpId] = {dpId: periodDef.dpId, rawValue: (f.fields['main.결산기간_종료일'] || {}).T || '', source: 'batch'};
  // 직전 결산일(과거 공시 사슬의 시작점)
  const priorDef = (w.KOSPI_AUDIT_DP_MAPPING || []).find(d => d.key === 'sep|결산기간 종료일|직전');
  if (priorDef) facts[priorDef.dpId] = {dpId: priorDef.dpId, rawValue: (f.fields['main.결산기간_종료일'] || {})['T-1'] || '', source: 'batch'};
  book.dpFacts = w.JSON.parse(JSON.stringify(facts));
  if (VERSION === 'new') { book.historyCorp = f.corp; book.historyAsOf = f.date; book.historyAsOfRcept = f.id; }
  const COMPARISONS = w.eval('COMPARISONS');
  const key = label => label === '지배기업 소유주지분 순이익' ? '지배기업소유주지분순이익' : label === '비지배지분 제외 자본총계' ? '비지배지분제외자본총계' : label;
  const bodyValue = (kind, label, period) => fieldValue(f, (kind === 'con' ? 'con.' : 'main.') + key(label), period);
  if (VERSION === 'new') {
    const ym = w.eval('YM');
    const priorValues = COMPARISONS.filter(([kind]) => kind !== 'con' || needCon).map(([kind, label]) => bodyValue(kind, label, 'T-1'));
    book.noPriorPeriod = ym.hasNoPriorPeriod(v('main.결산기간_시작일', 'T-1'), v('main.결산기간_종료일', 'T-1'), priorValues);
  }
  for (const comp of COMPARISONS) {
    const [kind, label] = comp;
    if (kind === 'con' && !needCon) continue;
    if (!book[kind]) {
      for (const p of ['T', 'T-1']) rec.items.push({item: `${kind}.${label}`, period: p, status: 'warn', category: 'no_attachment', reason: '첨부 감사보고서 없음'});
      continue;
    }
    for (const [pi, p] of [[0, 'T'], [1, 'T-1']]) {
      const value = bodyValue(kind, label, p);
      const r = w.comparisonResult(comp, pi, value);
      rec.items.push({item: `${kind}.${label}`, period: p, status: r.status === 'empty' ? 'miss' : r.status, category: r.category || null, reason: r.reason || '',
        label: r.source?.label ?? r.label ?? null, drt: r.source?.kind ?? (r.source ? kind : null), row: r.source?.row ?? null,
        stmt: r.source?.stmt ?? null, rowLabel: (pi && VERSION !== 'new' ? r.source?.priorRowLabel : r.source?.rowLabel) ?? null,
        value: r.status === 'ok' || r.status === 'bad' ? (pi && VERSION !== 'new' ? r.source?.prior : r.source?.current) ?? null : null, draft: value, ref: r.reference || null});
    }
  }
  if (!book.sep) return;
  if (!Object.keys(f.fields).some(k => k.startsWith('cap_impair.'))) return;
  for (const id of w.eval('UNIT_VALIDATION_IDS')) {
    const r = w.unitValidation(id);
    rec.items.push({item: 'unit.' + id, period: null, status: r.status === 'empty' ? 'miss' : r.status, category: r.category || null, reason: r.reason || '',
      label: r.label ?? null, row: r.refs?.[0]?.row ?? null, drt: r.refs?.[0]?.kind ?? null, value: r.expected ?? null, draft: raw[id],
      stmt: r.refs?.[0]?.stmt ?? null, rowLabel: r.refs?.[0]?.rowLabel ?? null});
  }
}
