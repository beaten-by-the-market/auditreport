// 자본변동표 전수 조사: 열 역할(자본금·지배 소계·비지배·합계)과 행 역할(기초·기말·당기순이익)을 판별하고
// 첨부 검사(audit_attachments) 결과의 재무상태표 자본금·손익계산서 지배주주 순이익과 대조한다.
// Usage: node sce_survey.js <audit_attachments 결과 폴더> <out.jsonl> [shard/total]
const fs = require('node:fs'), path = require('node:path'), zlib = require('node:zlib');
const {JSDOM, VirtualConsole} = require('jsdom');
const [, , RESULTS, OUT, SHARD = '0/1', ONLY] = process.argv;
const only = ONLY ? new Set(ONLY.split(',')) : null;
const [shard, total] = SHARD.split('/').map(Number);
const APP = path.resolve(__dirname, '../../../yoo_html/2026-12-matching');
let html = fs.readFileSync(path.join(APP, 'kosdaq.html'), 'utf8')
  .replace(/<script src="\.\/([^"]+\.js)"><\/script>/g, (m, rel) => fs.existsSync(path.join(APP, rel)) ? '<script>' + fs.readFileSync(path.join(APP, rel), 'utf8').replace(/<\/script>/gi, '<\\/script>') + '\n</script>' : '');
const w = new JSDOM(html, {runScripts: 'dangerously', virtualConsole: new VirtualConsole()}).window;
const YM = w.eval('YM');
const parser = new w.DOMParser();
const num = v => { const x = w.auditNumberText(YM.numericText(v ?? ''), true); return x === null || x === undefined ? null : Number(x); };
const norm = t => String(t ?? '').replace(/\s+/g, '');

/** 표 하나를 병합 칸까지 펼친 격자로. 머리글용(text 반복)과 값용(첫 칸만) 두 벌 */
function gridOf(tbl) {
  const head = [], vals = [], pending = [];
  for (const tr of tbl.getElementsByTagName('TR')) {
    const h = [], v = [];
    let c = 0;
    const cells = [...tr.children];
    let k = 0;
    while (k < cells.length || pending.some((p, i) => i >= c && p && p.left > 0)) {
      if (pending[c] && pending[c].left > 0) { h[c] = pending[c].text; v[c] = ''; pending[c].left--; c++; continue; }
      if (k >= cells.length) { c++; if (c > 60) break; continue; }
      const td = cells[k++];
      const cs = Math.max(1, parseInt(td.getAttribute('COLSPAN') || td.getAttribute('colspan') || '1', 10) || 1);
      const rs = Math.max(1, parseInt(td.getAttribute('ROWSPAN') || td.getAttribute('rowspan') || '1', 10) || 1);
      const t = (td.textContent || '').replace(/\r?\n/g, ' ').replace(/\s+/g, ' ').trim();
      for (let i = 0; i < cs; i++) {
        h[c + i] = t; v[c + i] = i === 0 ? t : '';
        if (rs > 1) pending[c + i] = {left: rs - 1, text: t};
      }
      c += cs;
    }
    head.push(h.map(x => x ?? '')); vals.push(v.map(x => x ?? ''));
  }
  return {head, vals};
}
const isNumeric = t => /\d{1,3}(?:,\d{3})+|^\(?\d+\)?$/.test(norm(t)) && !/년|월|일|\.\d{2}\.|기$/.test(norm(t));
const COLWORD = /자본금|잉여금|자본조정|기타포괄|기타자본|이익|결손|합계|총계|비지배|지배|소계|구분|과목|자본/;

function survey(tables) {
  // 모든 표의 행을 이어 붙이고, 숫자 없는 머리글 블록을 찾는다
  let header = null, rows = [];
  for (const tbl of tables) {
    const {head, vals} = gridOf(tbl);
    for (let i = 0; i < head.length; i++) {
      const vrow = vals[i];
      const hasNum = vrow.slice(1).some(isNumeric);
      if (!hasNum && head[i].filter(x => COLWORD.test(norm(x))).length >= 3) {
        // 머리글 행: 연속된 머리글 행을 묶는다
        if (!header || header.closed) header = {rows: [], closed: false};
        header.rows.push(head[i]);
        continue;
      }
      if (header) header.closed = true;
      if (header && vrow.some(x => x)) rows.push({label: vrow[0] || head[i][0], vals: vrow, header});
    }
  }
  if (!rows.length) return {status: 'no_header'};
  const first = rows[0].header;
  const width = Math.max(...first.rows.map(r => r.length));
  const cols = [];
  for (let c = 0; c < width; c++) {
    const parts = [];
    for (const r of first.rows) { const t = norm(r[c]); if (t && parts[parts.length - 1] !== t) parts.push(t); }
    cols.push(parts);
  }
  const leaf = c => cols[c][cols[c].length - 1] || '';
  const all = c => cols[c].join('>');
  const role = {};
  const find = f => cols.map((_, c) => c).filter(c => c > 0 && f(c));
  role.capital = find(c => /^(?:보통주|우선주)?자본금$|^납입자본금?$/.test(leaf(c)));
  role.nci = find(c => /비지배|소수주주/.test(all(c)));
  role.total = find(c => /총계$|^합계$|^총자본$|자본합계$|자본총계$|^계$|^총합계$/.test(leaf(c)) && !/지배|비지배|소계/.test(leaf(c)) && !(cols[c].length > 1 && /지배|소유주/.test(cols[c][0]) && !/비지배/.test(cols[c][0])));
  role.parentSub = find(c => !/비지배/.test(all(c)) && (/^(?:소계|합계|계)$/.test(leaf(c)) && /지배|소유주/.test(cols[c][0]) || /지배|소유주/.test(leaf(c)) && /(?:합계|소계|지분|귀속|귀속분|주지분|자본)$/.test(leaf(c)) && cols[c].length === 1 || /지배|소유주/.test(leaf(c)) && /(?:합계|소계|계)$/.test(leaf(c))));
  const totalCol = role.total.length ? role.total[role.total.length - 1] : (width - 1);
  // 행 역할
  const L = r => YM.label(r.label);
  const balance = rows.filter(r => /기초|기말|^\d{2,4}[.\-년]\d{1,2}[.\-월]\d{1,2}|^\(?(?:전|당)기(?:초|말)|^(?:전|당)기[초말]/.test(norm(r.label)) && /기초|기말|\d{1,2}[.\-월]\d{1,2}|기[초말]/.test(norm(r.label)) && r.vals.slice(1).some(isNumeric));
  const ni = rows.filter(r => /^(?:연결)?(?:당기|분기|반기)?순(?:이익|손실|손익)/.test(L(r)) && !/귀속|주당|포괄/.test(L(r)));
  return {status: 'ok', cols: cols.map(p => p.join('>')), width, role, totalCol,
    balance: balance.map(r => ({label: r.label, cap: role.capital.map(c => r.vals[c]), total: r.vals[totalCol], n: r.vals.length})),
    ni: ni.map(r => ({label: r.label, nci: role.nci.map(c => r.vals[c]), parentSub: role.parentSub.map(c => r.vals[c]), total: r.vals[totalCol], n: r.vals.length})),
    rowCount: rows.length};
}

const docs = [];
for (const f of fs.readdirSync(RESULTS).filter(f => /^audit_attachments_[KY]_\d\.jsonl$/.test(f))) {
  for (const line of fs.readFileSync(path.join(RESULTS, f), 'utf8').split('\n')) if (line.trim()) docs.push(JSON.parse(line));
}
docs.sort((a, b) => a.document < b.document ? -1 : 1);
const out = fs.createWriteStream(OUT);
docs.forEach((d, i) => {
  if (i % total !== shard || (only && !only.has(d.document))) return;
  const file = path.join(__dirname, 'reports_section', d.document + '.json.gz');
  const rec = {document: d.document, filing: d.filing, company: d.company, market: d.market, scope: d.scope, year: d.year};
  const field = name => d.fields.find(x => x.field === name);
  rec.bsCapital = field('자본금'); rec.parentNet = field('지배기업 소유주지분 순이익'); rec.net = field('당기순이익');
  for (const k of ['bsCapital', 'parentNet', 'net']) if (rec[k]) rec[k] = {status: rec[k].status, label: rec[k].label, current: rec[k].current};
  try {
    if (!fs.existsSync(file)) { rec.sce = {status: 'no_file'}; out.write(JSON.stringify(rec) + '\n'); return; }
    const data = JSON.parse(zlib.gunzipSync(fs.readFileSync(file)));
    const st = w.extractStmts(parser.parseFromString(data.xml || '', 'text/xml'));
    const tables = st?.SE || [];
    rec.sce = tables.length ? survey(tables) : {status: 'no_se'};
  } catch (e) { rec.sce = {status: 'error', message: String(e.message).slice(0, 200)}; }
  out.write(JSON.stringify(rec) + '\n');
});
out.end(() => console.log('done', SHARD));
