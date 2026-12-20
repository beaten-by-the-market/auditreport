// Run the normal account resolvers on each distinct saved DART attachment.
// Usage: YOO_VALIDATION_INPUT=<snapshot> node audit_attachments.js new <K|Y> <out.jsonl> [shard/total]
const fs = require('node:fs');
const path = require('node:path');
const batch = require('./run_batch.js');
const [, , , market, output, shardOption = '0/1', selected] = process.argv;
const [shard, total] = shardOption.split('/').map(Number);
const only = selected ? new Set(selected.split(',')) : null;
const w = batch.loadPage();
const ym = w.eval('YM');
const state = w.eval(market === 'K' ? 'S' : 'book');
const cases = new Map();
const companies = new Map();
for (const f of batch.filings) {
  if (f.market !== market) continue;
  companies.set(f.corp, f);
  for (const scope of ['con', 'sep']) {
    const d = f.docs[scope];
    if (d?.status === 'ok' && d.key && !cases.has(d.key)) cases.set(d.key, {f, scope, source: f.parentFiling ? 'annual_attachment' : 'attachment'});
  }
}
for (const d of batch.cached) {
  const f = companies.get(d.corp);
  if (f && batch.documents[d.key] && !cases.has(d.key)) cases.set(d.key, {f, scope: d.scope, source: d.source || 'cache'});
}

const targets = [
  ['자산총계','BS'], ['부채총계','BS'], ['자본총계','BS'], [ym.CAPITAL,'BS'], [ym.PARENT_EQUITY,'BS'],
  [ym.REVENUE,'IS'], [ym.OPERATING,'IS'], [ym.PRETAX,'IS'], [ym.NET,'IS'], [ym.PARENT_NET,'IS']
];
const kpRules = market === 'Y' ? w.eval('COMPARISONS') : [];
const parser = new w.DOMParser();

function prepare(scope, data) {
  if (market === 'K') {
    state.stmts = {[scope]: w.extractStmts(parser.parseFromString(data.xml, 'text/xml'))};
    state.periodIssue = {};
    return {bs: w.drtRows(scope, 'BS'), is: w.drtRows(scope, 'IS'), closing: w.reportDates(scope)[0]};
  }
  state.sep = state.con = null;
  state[scope] = batch.sheetCells(w, data.xml);
  state.dpFacts = {};
  const rows = w.sheetRows(state[scope]);
  return {bs: w.kpStatementRows(rows, 'BS').rows, is: w.kpStatementRows(rows, 'IS').rows, closing: w.kpReportDates(state[scope])[0]};
}

function resolver(scope, label, stmt) {
  if (market === 'K') return label === ym.PARENT_EQUITY ? w.resolveParentEquity(scope) : w.resolveDrtField(scope, {sec:scope, label, stmt});
  const customAlias = kpRules.find(([sec, name]) => sec === scope && name === label)?.[3];
  return w.kpResolve(scope, scope, label, customAlias, stmt).resolved;
}

function checkField(scope, label, stmt, rows) {
  if (!rows.length) return {field:label, status:'statement_missing'};
  const pick = resolver(scope, label, stmt);
  if (!pick) return {field:label, status:'row_not_identified'};
  if (pick.exception || pick.unresolved || pick.ambiguous) return {
    field:label, status:pick.exception ? 'exception' : pick.ambiguous ? 'ambiguous' : 'row_not_identified',
    label:pick.label || '', reason:pick.reason || ''
  };
  const amount = ym.signedAmount(label, pick.label, pick.current, w.auditNumberText);
  return {field:label, status:/^대체계정/.test(pick.reason || '') ? 'substitute' : 'mapped',
    label:pick.label, current:amount, currentBlank:amount===null, reason:pick.reason || '',
    table:pick.ti, row:pick.ri ?? pick.row, sourceLabels:pick.sourceLabels};
}

const stream = fs.createWriteStream(output);
let n = 0, checked = 0;
for (const [key, {f, scope, source}] of cases) {
  if (only && !only.has(f.id)) continue;
  if (n++ % total !== shard) continue;
  const result = {document:key, filing:f.parentFiling || f.id, year:f.date.slice(0,4), company:f.name, market, scope, source, fields:[]};
  try {
    const data = batch.report(key);
    if (!data) result.error = 'missing_input';
    else {
      const {bs, is, closing} = prepare(scope, data);
      result.closing = closing || null;
      result.sourceClosing = data.dates?.[0] || null;
      const numericRows = rows => rows.filter(r => [r.current,r.prior].some(value => w.auditNumberText(ym.numericText(value), true) !== null)).length;
      result.statementRows = {BS:numericRows(bs), IS:numericRows(is)};
      result.fields = targets.filter(([label]) => scope === 'con' || ![ym.PARENT_EQUITY,ym.PARENT_NET].includes(label))
        .map(([label, stmt]) => checkField(scope, label, stmt, stmt === 'BS' ? bs : is));
    }
  } catch (error) { result.error = String(error.stack || error).slice(0,600); }
  stream.write(JSON.stringify(result)+'\n');
  checked++;
}
w.close();
stream.end(() => process.stdout.write(market+' '+shardOption+' '+checked+'\n'));
