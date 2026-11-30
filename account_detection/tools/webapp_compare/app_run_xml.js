// kosdaq.html 을 jsdom 으로 통째로 띄우고, 감사보고서 XML 마다 웹앱의 실제 함수
// (extractStmts → findDrtField → detectStatementUnit → comparableDrtValue)를 그대로 호출한다.
//
//   node app_run_xml.js <kosdaq.html> <xml 폴더> <jsdom 모듈 경로>
//   - xml 폴더: {접수번호}_{sep|con}.xml 파일들 (DART 원문 XML = DRT 의 contents.xml 과 같은 형식)
//   - 출력(stdout): 파일별 JSON 한 줄
//
// 웹앱이 못 찾은 계정은 '재무제표 SECTION 의 모든 표'를 대상으로 같은 함수를 다시 돌려(diag),
// 표 묶기(extractStmts) 단계에서 빠진 것인지 계정명 판정 단계에서 빠진 것인지 구분한다.
const fs = require('fs'), path = require('path');
const [, , HTML, XMLDIR, JSDOM_PATH] = process.argv;
const { JSDOM, VirtualConsole } = require(JSDOM_PATH);

const vc = new VirtualConsole();           // 페이지 초기화 중 경고는 버린다
const dom = new JSDOM(fs.readFileSync(HTML, 'utf8'), { runScripts: 'dangerously', virtualConsole: vc, pretendToBeVisual: false });
const w = dom.window;
const S = w.eval('S'), FIELDS = w.eval('FIELDS');

function sectionTables(xml) {
  const body = xml.querySelector('BODY'); if (!body) return [];
  for (const sx of body.querySelectorAll('SECTION-1')) {
    const nt = w.normLabel(sx.querySelector('TITLE')?.textContent || '');
    if (nt.includes('재무제표')) return [...sx.children].filter(c => c.tagName === 'TABLE');
  }
  return [];
}
function runField(sec, f) {
  const found = w.findDrtField(sec, f);
  const unit = w.detectStatementUnit(sec, f.stmt);
  if (!found) return { found: false, unit: unit.name, factor: unit.factor };
  const cur = w.comparableDrtValue(f.label, found.label, found.current);
  const prev = w.comparableDrtValue(f.label, found.label, found.previous);
  return {
    found: true, label: found.label, ti: found.ti, ri: found.ri, ambiguous: found.ambiguous, count: found.count,
    current_raw: found.current, previous_raw: found.previous,
    current: w.parseDrtScaledNumber(cur), previous: w.parseDrtScaledNumber(prev),
    unit: unit.name, factor: unit.factor,
  };
}

// ---------------------------------------------------------------------------
// 제안 반영 버전 (docs/06 의 R1~R4, R15 제목 문단, R16 법인세차감전 별칭, R17 귀속 구분 없음). 웹앱에 옮길 때의 참고 구현.
// 원래 함수는 건드리지 않고, 같은 입력에 대해 '고쳤다면' 결과를 따로 낸다.
// ---------------------------------------------------------------------------
const EXTRA_ALIASES = {
  // R4
  '자산총계': ['자산합계'], '부채총계': ['부채합계'],
  // 실제 180건에서 놓친 표기 (법인세차감전…)
  '법인세비용차감전계속사업이익': ['법인세차감전순이익', '법인세차감전순이익손실', '법인세차감전순손익', '법인세차감전순손실',
    '당기법인세차감전순이익', '법인세비용차감전계속영업이익', '법인세비용차감전계속영업이익손실', '법인세비용차감전계속영업손실'],
};
const CAPITAL_FALLBACK = ['납입자본', '보통주자본금'];   // R3

// 제목이 표가 아니라 문단(<P>재 무 상 태 표</P>)에 있는 문서: 페이지 안의 P 글자도 제목 판정에 쓴다.
function extractStmtsPatched(xmlDoc) {
  const body = xmlDoc.querySelector('BODY'); if (!body) return null;
  let sec = null;
  for (const sx of body.querySelectorAll('SECTION-1')) {
    if (w.normLabel(sx.querySelector('TITLE')?.textContent || '').includes('재무제표')) { sec = sx; break; }
  }
  if (!sec) return null;
  const groups = []; let cur = [], text = '';
  for (const c of [...sec.children]) {
    if (c.tagName === 'TABLE') { cur.push(c); text += ' ' + (c.textContent || ''); }
    else if (c.tagName === 'P') text += ' ' + (c.textContent || '');
    else if (c.tagName === 'PGBRK' && cur.length) { groups.push({ tables: cur, text }); cur = []; text = ''; }
  }
  if (cur.length) groups.push({ tables: cur, text });
  const res = {};
  for (const g of groups) {
    const gt = w.normLabel(g.text); let k = null;
    if (gt.includes('재무상태표')) k = 'BS';
    else if (gt.includes('포괄손익계산서') || gt.includes('손익계산서')) k = 'IS';
    else if (gt.includes('자본변동표')) k = 'SE';
    else if (gt.includes('현금흐름표')) k = 'CF';
    if (k && !res[k]) res[k] = g.tables;
  }
  return Object.keys(res).length ? res : null;
}

// R1+R2: 지배주주 순이익 = '당기순이익' 줄 다음부터 '포괄…귀속/배분' 줄 전까지에서
//        '지배' 가 들어가고 '비지배'·'계속'·'중단' 이 없는 첫 줄. (엑셀 2026 GW·HM~HO 와 같은 범위)
function findParentProfitPatched(sec) {
  const niField = FIELDS.find(f => f.sec === sec && f.label === '당기순이익');
  const ni = w.findDrtField(sec, niField); if (!ni) return null;
  const tables = S.stmts[sec]?.IS || [];
  for (let ti = ni.ti; ti < tables.length; ti++) {
    const tbl = tables[ti], cm = w.tableColumnMeta(tbl), body = tbl.querySelector('TBODY'); if (!body) continue;
    const colCount = cm.heads.length; if (!colCount) continue;
    let ri = 0;
    for (const tr of [...body.children].filter(x => x.tagName === 'TR')) {
      if (cm.bodyHeaderRows?.has(ri) || (ti === ni.ti && ri <= ni.ri)) { ri++; continue; }
      const row = w.logicalRowCells(tr, colCount);
      const label = w.stripNoteRef(row.vals[Math.min(cm.labelCol, row.vals.length - 1)] || '');
      const n = w.normLabel(label);
      if (n.includes('포괄') && /(귀속|배분)/.test(n)) return null;
      if (n.includes('지배') && !/(비지배|계속|중단)/.test(n)) {
        const c = w.pickPeriodValue(row, cm.currentCols || []), p = w.pickPeriodValue(row, cm.previousCols || []);
        return { label, ti, ri, current: c?.value ?? null, previous: p?.value ?? null, ambiguous: false, count: 1 };
      }
      ri++;
    }
  }
  return null;
}

// R17: 손익계산서에 지배/비지배 귀속 구분이 아예 없으면(= 비지배지분 없음) 당기순이익 전액이 지배주주 몫.
//      손익계산서 표 어디에도 '비지배' 줄이 없을 때만 당기순이익 값을 쓰고, 그 사실을 via 로 표시한다.
function parentFromNetIncomeIfNoNci(sec) {
  const niField = FIELDS.find(f => f.sec === sec && f.label === '당기순이익');
  const ni = w.findDrtField(sec, niField); if (!ni || ni.ambiguous) return null;
  for (const tbl of S.stmts[sec]?.IS || []) {
    const cm = w.tableColumnMeta(tbl), body = tbl.querySelector('TBODY'); if (!body) continue;
    for (const tr of [...body.children].filter(x => x.tagName === 'TR')) {
      const row = w.logicalRowCells(tr, cm.heads.length);
      if (w.normLabel(row.vals[Math.min(cm.labelCol, row.vals.length - 1)] || '').includes('비지배')) return null;
    }
  }
  return { ...ni, via: '귀속 구분 없음 → 당기순이익' };
}

function runFieldPatched(sec, f) {
  const unit = w.detectStatementUnit(sec, f.stmt);
  let found;
  if (f.label === '지배기업 소유주지분 순이익') found = findParentProfitPatched(sec) || parentFromNetIncomeIfNoNci(sec);
  else {
    found = w.findDrtField(sec, f);
    if (!found && f.label === '자본금') {
      const fb = w.findDrtByAliases(sec, 'BS', CAPITAL_FALLBACK);
      if (fb) { const t = S.stmts[sec].BS[fb.ti]; found = { ...fb, previous: null, via: '대체계정' };
        // findDrtByAliases 는 당기만 돌려주므로 전기는 같은 줄에서 다시 읽는다
        const cm = w.tableColumnMeta(t), rows = [...t.querySelector('TBODY').children].filter(x => x.tagName === 'TR');
        const row = w.logicalRowCells(rows[fb.ri], cm.heads.length); found.previous = w.pickPeriodValue(row, cm.previousCols || [])?.value ?? null; }
    }
  }
  if (!found) return { found: false, unit: unit.name, factor: unit.factor };
  const cur = w.comparableDrtValue(f.label, found.label, found.current);
  const prev = w.comparableDrtValue(f.label, found.label, found.previous);
  return { found: true, label: found.label, ti: found.ti, ri: found.ri, ambiguous: found.ambiguous, count: found.count,
    via: found.via || null, current: w.parseDrtScaledNumber(cur), previous: w.parseDrtScaledNumber(prev), unit: unit.name, factor: unit.factor };
}

const AIA = w.eval('AUDIT_ITEM_ALIASES');
const ORIG_ALIASES = JSON.parse(JSON.stringify(AIA));
function setPatched(on) {
  for (const k of Object.keys(EXTRA_ALIASES)) AIA[k] = on ? [...ORIG_ALIASES[k], ...EXTRA_ALIASES[k]] : [...ORIG_ALIASES[k]];
}

const files = fs.readdirSync(XMLDIR).filter(n => /_(sep|con)\.xml$/.test(n)).sort();
for (const fn of files) {
  const [rcept, kind] = fn.replace('.xml', '').split('_');
  const out = { file: fn, rcept, kind, fields: {}, groups: null, error: null };
  try {
    const xml = new w.DOMParser().parseFromString(fs.readFileSync(path.join(XMLDIR, fn), 'utf8'), 'text/xml');
    if (xml.querySelector('parsererror')) throw new Error('XML 파싱 실패');
    const stmts = w.extractStmts(xml);
    if (!stmts) throw new Error('재무제표를 찾지 못함(extractStmts=null)');
    S.stmts[kind] = stmts;
    out.groups = Object.fromEntries(Object.entries(stmts).map(([k, v]) => [k, v.length]));
    // 진단용: 재무제표 SECTION 의 모든 표를 BS/IS 로 간주한 가상 섹션
    const all = sectionTables(xml);
    S.stmts.diag = { BS: all, IS: all };
    out.allTables = all.length;
    for (const f of FIELDS.filter(f => f.sec === kind)) {
      const r = runField(kind, f);
      if (!r.found || r.ambiguous) {
        const d = w.findDrtField('diag', { ...f, sec: 'diag' });
        r.diag = d ? { label: d.label, ti: d.ti, ri: d.ri, ambiguous: d.ambiguous, count: d.count, current_raw: d.current } : null;
      }
      out.fields[f.label] = r;
    }
  } catch (e) { out.error = String(e && e.message || e); }
  // 제안 반영 버전
  out.patched = { fields: {}, error: null };
  try {
    const xml = new w.DOMParser().parseFromString(fs.readFileSync(path.join(XMLDIR, fn), 'utf8'), 'text/xml');
    const stmts = extractStmtsPatched(xml);
    if (!stmts) throw new Error('재무제표를 찾지 못함');
    S.stmts[kind] = stmts;
    setPatched(true);
    for (const f of FIELDS.filter(f => f.sec === kind)) out.patched.fields[f.label] = runFieldPatched(kind, f);
  } catch (e) { out.patched.error = String(e && e.message || e); }
  finally { setPatched(false); }
  process.stdout.write(JSON.stringify(out) + '\n');
}
