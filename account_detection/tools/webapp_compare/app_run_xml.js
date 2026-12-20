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
// 개선판(26.12, yoo_html/2026-12-matching)은 공통 모듈 audit-matching.js 등 같은 폴더의 스크립트를 <script src>로 불러온다.
// jsdom 은 파일을 스스로 읽지 않으므로 그 내용을 HTML 안에 넣어 실행한다(넣지 않으면 개선 코드가 실패해 26.11 로직이 측정된다).
let html = fs.readFileSync(HTML, 'utf8');
const IMPROVED = /<script src="\.\/audit-matching\.js"><\/script>/.test(html);
html = html.replace(/<script src="\.\/([^"]+\.js)"><\/script>/g, (m, rel) => {
  const file = path.join(path.dirname(HTML), rel);
  return fs.existsSync(file) ? '<script>' + fs.readFileSync(file, 'utf8').replace(/<\/script>/gi, '<\\/script>') + '\n</script>' : m;
});
const dom = new JSDOM(html, { runScripts: 'dangerously', virtualConsole: vc, pretendToBeVisual: false });
const w = dom.window;
const S = w.eval('S'), FIELDS = w.eval('FIELDS');
if (IMPROVED && w.eval('typeof YooMatching') === 'undefined') throw new Error('개선판 공통 모듈(audit-matching.js)을 불러오지 못했습니다');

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
// 제안 반영 버전 (docs/06 R1~R7, R15~R17 + 실데이터 유형 W1~W18, B7). 웹앱에 옮길 때의 참고 구현.
// 원래 함수는 건드리지 않고, 같은 입력에 대해 '고쳤다면' 결과를 따로 낸다.
// ---------------------------------------------------------------------------
const EXTRA_ALIASES = {
  // R4
  '자산총계': ['자산합계'], '부채총계': ['부채합계'],
  // R16 법인세차감전 (실제 표기)
  '법인세비용차감전계속사업이익': ['법인세차감전순이익', '법인세차감전순이익손실', '법인세차감전순손익', '법인세차감전순손실',
    '당기법인세차감전순이익', '법인세비용차감전계속영업이익', '법인세비용차감전계속영업이익손실', '법인세비용차감전계속영업손실'],
  // W14 그 밖의 실제 표기
  '매출액': ['영업수익매출', '영업수익매출액', '매출액및지분법손익', '매출액및지분법이익', '매출및지분법손익', '매출및지분법이익',
          '수익'],   // B7: K-IFRS 1115 식 '수익' 단독 표기 (완전일치라 금융수익·기타수익과 섞이지 않음)
  '당기순이익': ['당기연결순이익', '당기연결순이익손실', '당기연결순손실', '연결순이익', '연결순손실'],
};
const CAPITAL_FALLBACK = [['보통주자본금'], ['납입자본금', '납입자본']];   // R3 — 엑셀처럼 순서대로 시도

// R7: 완전일치 실패 시에만 쓰는 글자 포함 규칙(낮은 점수 50). 엑셀 2026 패턴을 웹앱식으로 옮긴 것.
const CHARSET_RULES = {
  '법인세비용차감전계속사업이익': n => n.includes('법인세') && n.includes('차감') && n.includes('전'),
  '당기순이익': n => /(순이익|순손실|순손익)/.test(n) && /^(당기|연결|총)/.test(n)
                   && !/(법인세|주당|계속|중단|포괄|비지배|지배|귀속|조정|이자|금융|수수료)/.test(n),
};

// ── 정규화 보강 (W9 주석 표기, W10 번호 접두어) ──
const ORIG_FN = { stripNoteRef: w.stripNoteRef, stripItemPrefix: w.stripItemPrefix };
function stripNoteRefPatched(s) {
  return ORIG_FN.stripNoteRef(String(s ?? '')
    .replace(/\s*[(<\[（［]\s*주\s*(?:석\s*)?\d[\d\s,.~\-·]*[)>\]）］]/g, '')      // (주21) (주1,22) <주석 5,18>
    .replace(/\s*\(\s*[IVXⅠ-Ⅻ]+\s*[-+]\s*[IVXⅠ-Ⅻ][^)]*\)/g, '')                  // (I-II) 같은 계산식
    .replace(/\s*\(\s*대손준비금[\s\S]*$/, ''));                                    // (대손준비금 반영후 조정이익 …)
}
function stripItemPrefixPatched(s) {
  return ORIG_FN.stripItemPrefix(s)
    .replace(/^[(（]\s*\d+\s*[)）]\s*/, '')                                         // (1) 자본금
    .replace(/^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫIVX]+\s*[.．、:)）-]*\s*(?=[가-힣])/, '')             // XⅡ. / Ⅸ당기 / XIV 당기 / I.. 매출액
    .trim();
}

// ── W1·W7·W8 재무제표 표 묶기: 하위 태그까지 펼치고, '제목' 노드에서 재무제표를 나눈다 ──
const TITLE_HEAD = /^(?:요약|연결|별도|개별|포괄)*(재무상태표|대차대조표|포괄손익계산서|손익계산서|자본변동표|현금흐름표|이익잉여금처분계산서|결손금처리계산서)/;
function stmtKey(t) {
  const m = t.match(TITLE_HEAD); if (!m) return null;
  return /재무상태표|대차대조표/.test(m[1]) ? 'BS' : /손익계산서/.test(m[1]) ? 'IS'
       : m[1] === '자본변동표' ? 'SE' : m[1] === '현금흐름표' ? 'CF' : 'X';
}
function extractStmtsPatched(xmlDoc) {
  const body = xmlDoc.querySelector('BODY'); if (!body) return null;
  let sec = null;
  for (const sx of body.querySelectorAll('SECTION-1')) {
    if (w.normLabel(sx.querySelector('TITLE')?.textContent || '').includes('재무제표')) { sec = sx; break; }
  }
  if (!sec) return null;
  const nodes = [];
  (function walk(n) {                                    // LIBRARY·TABLE-GROUP·INSERTION 안의 표까지
    for (const c of n.children) {
      if (c.tagName === 'TABLE' || c.tagName === 'P') nodes.push(c);
      else if (c.tagName === 'TITLE' && n !== sec) nodes.push(c);           // TABLE-GROUP 안의 <TITLE>재무상태표</TITLE>
      else if (['TABLE-GROUP', 'LIBRARY', 'INSERTION'].includes(c.tagName)) walk(c);
    }
  })(sec);
  const res = {}; let cur = null;
  for (const c of nodes) {
    const k = stmtKey(w.normLabel(c.textContent || ''));  // 문단이든 표든 '제목으로 시작'하면 새 재무제표
    if (k) { cur = k === 'X' ? null : k; if (cur && !res[cur]) res[cur] = []; }
    if (c.tagName === 'TABLE' && cur) res[cur].push(c);   // 제목 없는 다음 페이지는 앞 재무제표에 이어 붙임
  }                                                       // 손익계산서 + 포괄손익계산서 는 둘 다 IS 로 합쳐짐
  return Object.keys(res).length ? res : null;
}

// ── W13 머리글보다 본문 금액 열이 많은 표 / W12 '-' 는 0 ──
// W16: 머리글 괄호 오타('제 23당)기')로 당기 기수를 못 읽어 전기 열을 당기로 쓰는 문제.
//      괄호가 빠져도 기수를 읽고, 원래 판정이 '더 오래된 기수' 열을 당기로 골랐을 때만 바로잡는다.
const FISCAL_LOOSE = /제\s*(\d+)\s*[(（]?\s*(?:당|전)?\s*[)）]?\s*기/;
function fixFiscalOrder(cm) {
  const f = (cm.dataCols || []).map(i => ({ i, n: +(((cm.heads[i] || []).join(' ').match(FISCAL_LOOSE) || [])[1] || NaN) }));
  const vals = [...new Set(f.map(x => x.n).filter(Number.isFinite))].sort((a, b) => b - a);
  if (vals.length < 2) return cm;
  const cur = f.filter(x => x.n === vals[0]).map(x => x.i), prev = f.filter(x => x.n === vals[1]).map(x => x.i);
  const pickedOlder = cm.currentCols.length && cm.currentCols.every(c => prev.includes(c));
  return pickedOlder ? { ...cm, currentCols: cur, previousCols: prev } : cm;
}
// W18: '과 목' 머리글이 두 칸(계정명+주석)에 걸치면 원래 판정은 '과목'이 있는 마지막 열(주석 열)을 계정명 열로 잡는다.
//      같은 머리글이 걸친 열 중 첫 열을 계정명 열로 본다.
function fixLabelCol(cm) {
  const t = cm.text?.[cm.labelCol]; if (!t) return cm;
  const first = cm.text.indexOf(t);
  return first >= 0 && first < cm.labelCol ? { ...cm, labelCol: first } : cm;
}
function tableColumnMetaPatched(tbl) {
  return fixFiscalOrder(fixLabelCol(tableColumnMetaSpan(tbl)));
}
function tableColumnMetaSpan(tbl) {
  const cm = w.tableColumnMeta(tbl), body = tbl.querySelector('TBODY'); if (!body) return cm;
  const rows = [...body.children].filter(x => x.tagName === 'TR').slice(0, 60);
  const span = td => Math.max(1, parseInt(td.getAttribute('COLSPAN') || '1', 10) || 1);
  const bodyCount = Math.max(0, ...rows.map(tr => [...tr.children].reduce((n, td) => n + span(td), 0)));
  const hc = cm.heads.length, c = cm.currentCols, p = cm.previousCols;
  if (bodyCount > hc && c.length === 1 && p.length === 1 && p[0] === c[0] + 1 && p[0] === hc - 1 && (bodyCount - hc) % 2 === 0) {
    const per = 1 + (bodyCount - hc) / 2;
    return { ...cm, heads: [...cm.heads, ...Array(bodyCount - hc).fill([])],
             currentCols: [...Array(per).keys()].map(i => c[0] + i), previousCols: [...Array(per).keys()].map(i => c[0] + per + i) };
  }
  return cm;
}
function pickValuePatched(row, cols) {
  // W15: '472,917,946,258=========' 처럼 숫자 뒤에 붙은 밑줄 문자(=, _)를 떼고 읽는다
  row = { ...row, vals: row.vals.map(v => String(v ?? '').replace(/\s*[=＝_]{2,}\s*$/, '').trim()) };
  const v = w.pickPeriodValue(row, cols); if (v) return v;
  const dash = cols.find(ci => /^[-–—]$/.test(String(row.vals[ci] ?? '').trim()));
  return dash != null ? { value: '0', ci: dash } : null;
}

// ── 계정 줄 찾기 (원래 findDrtField 와 같은 흐름 + R7 글자 규칙 + R6 같은 값 동점 해소) ──
function findDrtFieldPatched(sec, f) {
  const tables = S.stmts[sec]?.[f.stmt] || [];
  const aliases = w.getFieldAliases(f).map(x => w.normLabel(w.stripNoteRef(x))).filter(Boolean);
  const cand = []; let ctx = null;
  tables.forEach((tbl, ti) => {
    const cm = tableColumnMetaPatched(tbl), body = tbl.querySelector('TBODY'); if (!body) return;
    const cc = cm.heads.length; if (!cc) return;
    let ri = 0;
    for (const tr of [...body.children].filter(x => x.tagName === 'TR')) {
      if (cm.bodyHeaderRows?.has(ri)) { ri++; continue; }
      const row = w.logicalRowCells(tr, cc);
      const clean = w.stripNoteRef(row.vals[Math.min(cm.labelCol, row.vals.length - 1)] || '');
      ctx = w.auditAttributionContext(ctx, clean);
      const cs = w.auditAttributionScore(f.label, ctx), n = w.normLabel(clean);
      let ns = w.auditMatchScore(n, aliases);
      if (!ns && CHARSET_RULES[f.label]?.(w.auditLabel(n))) ns = 50;
      const score = ns && cs >= 0 ? ns + cs : 0;
      if (score) {
        const c = pickValuePatched(row, cm.currentCols || []), p = pickValuePatched(row, cm.previousCols || []);
        cand.push({ ti, ri, label: clean, current: c?.value ?? null, previous: p?.value ?? null, score });
      }
      ri++;
    }
  });
  if (!cand.length) return null;
  cand.sort((a, b) => b.score - a.score || a.ti - b.ti || a.ri - b.ri);
  if (process.env.DEBUG_FIELD === f.label) console.error(JSON.stringify({ sec, f: f.label, tables: tables.length, cand }));
  let top = cand.filter(x => x.score === cand[0].score);
  const n = top.length;
  // R6: 값을 읽은 후보만 남기고(같은 이름의 머리줄·빈 줄 제외), 그 후보들의 당기·전기 값이 모두 같으면 하나로 본다
  const valued = top.filter(x => w.auditNumberText(x.current, true) != null);
  if (valued.length) top = valued;
  const key = x => [x.current, x.previous].map(v => (w.auditNumberText(v, true) ?? '').replace('-', '')).join('|');
  const same = top.every(x => key(x) === key(top[0]));
  return { ...top[0], ambiguous: top.length > 1 && !same, count: n };
}

// R1+R2: 지배주주 순이익 = '당기순이익' 줄 다음부터 '포괄…귀속/배분' 줄 전까지에서
//        '지배' 가 들어가고 '비지배'·'계속'·'중단' 이 없는 첫 줄. (엑셀 2026 GW·HM~HO 와 같은 범위)
function findParentProfitPatched(sec) {
  const niField = FIELDS.find(f => f.sec === sec && f.label === '당기순이익');
  const ni = findDrtFieldPatched(sec, niField); if (!ni) return null;
  const tables = S.stmts[sec]?.IS || [];
  for (let ti = ni.ti; ti < tables.length; ti++) {
    const tbl = tables[ti], cm = tableColumnMetaPatched(tbl), body = tbl.querySelector('TBODY'); if (!body) continue;
    const colCount = cm.heads.length; if (!colCount) continue;
    let ri = 0;
    for (const tr of [...body.children].filter(x => x.tagName === 'TR')) {
      if (cm.bodyHeaderRows?.has(ri) || (ti === ni.ti && ri <= ni.ri)) { ri++; continue; }
      const row = w.logicalRowCells(tr, colCount);
      const label = w.stripNoteRef(row.vals[Math.min(cm.labelCol, row.vals.length - 1)] || '');
      const n = w.normLabel(label);
      if (n.includes('포괄') && /(귀속|배분)/.test(n)) return null;
      if (n.includes('지배') && !/(비지배|계속|중단)/.test(n)) {
        const c = pickValuePatched(row, cm.currentCols || []), p = pickValuePatched(row, cm.previousCols || []);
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
  const ni = findDrtFieldPatched(sec, niField); if (!ni || ni.ambiguous) return null;
  for (const tbl of S.stmts[sec]?.IS || []) {
    const cm = tableColumnMetaPatched(tbl), body = tbl.querySelector('TBODY'); if (!body) continue;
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
  if (f.label === '지배기업 소유주지분 순이익') {
    const niField = FIELDS.find(x => x.sec === sec && x.label === '당기순이익');
    found = findDrtFieldPatched(sec, niField)
      ? (findParentProfitPatched(sec) || parentFromNetIncomeIfNoNci(sec))
      : findDrtFieldPatched(sec, f);                     // 당기순이익 줄이 없으면 기존 방식(별칭 + '귀속' 머리줄 문맥)
  }
  else {
    found = findDrtFieldPatched(sec, f);
    for (let i = 0; !found && f.label === '자본금' && i < CAPITAL_FALLBACK.length; i++) {   // R3 대체계정
      const fb = findDrtFieldPatched(sec, { ...f, label: `__자본금대체${i}` });
      if (fb) found = { ...fb, via: '대체계정' };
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
  CAPITAL_FALLBACK.forEach((a, i) => { if (on) AIA[`__자본금대체${i}`] = a; else delete AIA[`__자본금대체${i}`]; });
  w.stripNoteRef = on ? stripNoteRefPatched : ORIG_FN.stripNoteRef;
  w.stripItemPrefix = on ? stripItemPrefixPatched : ORIG_FN.stripItemPrefix;
}

const files = fs.readdirSync(XMLDIR).filter(n => /_(sep|con)\.xml$/.test(n)).sort();
for (const fn of files) {
  const [rcept, kind] = fn.replace('.xml', '').split('_');
  const out = { file: fn, rcept, kind, engine: IMPROVED ? 'improved-26.12' : 'original', fields: {}, groups: null, error: null };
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
  // 제안 반영 버전: 개선판은 제안이 이미 들어 있으므로 덧씌우지 않고 개선판 결과를 그대로 쓴다
  if (IMPROVED) { out.patched = { fields: out.fields, error: out.error, note: '개선판(26.12) 결과와 같음' }; process.stdout.write(JSON.stringify(out) + '\n'); continue; }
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
