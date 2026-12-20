"use strict";
const {cases, forms, attachments} = JSON.parse(document.getElementById("review-data").textContent);
const $ = (id) => document.getElementById(id);
const marketNames = {K: "코스닥", Y: "유가증권"};
const bucketNames = {A: "본문·첨부 차이", B: "원인 미분류 검토", C: "기존 원인 재검토"};
const scopeNames = {con: "연결", sep: "별도", conpref: "연결 우선", seppref: "별도 우선"};
const periodNames = {T: "당해", "T-1": "직전", "T-2": "전전기"};
const causes = {
  unknown: "원인 미확정", restated: "재작성 가능성", form_other_item: "다른 계정 금액", definition: "계정 정의·합산 차이",
  period: "기간 차이", form_calc: "계산값", rounding: "반올림", form_sign: "부호 차이", form_unit: "단위 차이",
  form_typo: "오타 가능성", parse_miss: "파싱 누락"
};
const confidenceNames = {high: "높음", medium: "중간", low: "낮음"};
const ruleNames = {
  multi_diff: "값이 다른 후보 여럿", nf_other: "미분류", nf_form_diff: "본문 값 차이", nf_restate: "재작성",
  nf_sign: "부호 차이", nf_typo: "오타", nf_ci_value: "총포괄손익 값", nf_period: "기간 차이", nf_round: "반올림",
  nf_unit: "단위 차이", calc: "계산값"
};
const frameStyle = `
html { background: white; }
[data-review-section] { scroll-margin-top: 12px; }
.review-selected > td, .review-selected > th { background: #fff1bd !important; }
td.review-cell, th.review-cell { background: #ffd978 !important; }
.review-location > td, .review-location > th { background: #e1efff !important; }
.review-related > td:first-child, .review-related > th:first-child { box-shadow: inset 3px 0 #3279b9; }
td.review-exact, th.review-exact { background: #d9f3e6 !important; }
td.review-sign, th.review-sign { background: #fff0cc !important; }
.review-focused { outline: 2px solid #377dcc; outline-offset: -2px; }
section[data-review-supplement] { border-top: 1px solid #cbd5e1; padding-top: 8px; margin-top: 32px; }
`;
const display = {mode: "both", zoom: "fit", hideList: false};
let filtered = [];
let selected = null;
let observer = null;

function el(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined && value !== null) node.textContent = value;
  if (className) node.className = className;
  return node;
}

function option(value, label) {
  const node = el("option", label);
  node.value = value;
  return node;
}

function link(url, label) {
  const node = el("a", label);
  node.href = url;
  node.target = "_blank";
  node.rel = "noopener noreferrer";
  return node;
}

function button(title, action, className) {
  const node = el("button", title, className);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

function readableDate(v) {
  return v.replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3");
}

function compact(value) {
  return String(value ?? "").normalize("NFKC").toLowerCase().replace(/\s+/g, "");
}

function amount(value) {
  let raw = String(value ?? "").replace(/[,\s]/g, "");
  if (/^(\(.*\)|[△▲−–].+)$/.test(raw)) raw = "-" + raw.replace(/^[\(△▲−–]|\)$/g, "");
  const match = /^(-?)(\d+)(?:\.(\d{1,4}))?$/.exec(raw);
  if (!match) return null;
  return BigInt(match[1] + match[2] + (match[3] ?? "").padEnd(4, "0"));
}

function numberText(value) {
  const [integer, decimals] = value.split(".");
  const fraction = (decimals ?? "").replace(/0+$/, "");
  return integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (fraction ? "." + fraction : "");
}

function filtersChanged(preferred) {
  const terms = $("search").value.trim().split(/\s+/).map(compact).filter(Boolean);
  filtered = cases.filter((item) =>
    (!$("bucket").value || item.bucket === $("bucket").value) &&
    (!$("market").value || item.market === $("market").value) &&
    (!$("period").value || item.period === $("period").value) &&
    terms.every((term) => item.searchText.includes(term)));
  $("result-count").textContent = `${filtered.length}건 / 검토 필요 ${cases.length}건`;
  $("clear").hidden = !(terms.length || $("bucket").value || $("market").value || $("period").value);
  const next = filtered.find((item) => item.id === preferred) ?? filtered[0];
  $("list").replaceChildren(...filtered.map((item) => {
    const node = button(null, () => selectCase(item), "case-button");
    node.dataset.caseId = item.id;
    node.append(el("strong", item.corp),
      el("span", `${scopeNames[item.scope]} · ${item.detailed_label}`),
      el("span", `${readableDate(item.date)} · ${periodNames[item.period] ?? item.period} · ${causes[item.cause] ?? item.cause}`));
    return node;
  }));
  selectCase(next);
}

function frame(title) {
  const node = el("iframe");
  node.title = title;
  node.setAttribute("sandbox", "allow-same-origin");
  return node;
}

function loadDocument(view, original, loaded) {
  view.onload = () => {
    view.onload = null;
    loaded(view.contentDocument);
  };
  view.srcdoc = `<!doctype html><html lang="ko"><head><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
    <style>${original?.css ?? ""}\n${frameStyle}</style></head>${original?.markup ?? "<body>저장된 원문이 없습니다.</body>"}</html>`;
}

function tableRow(doc, table, row) {
  return doc?.querySelector(`[data-review-table="${table}"] > tr[data-review-row="${row}"],
    [data-review-table="${table}"] > :is(thead,tbody,tfoot) > tr[data-review-row="${row}"]`);
}

function focusAt(view, node, top = 32) {
  if (!node) return;
  view.contentWindow.scrollBy({top: node.getBoundingClientRect().top - top, behavior: "instant"});
}

function fitFrame(view, anchor) {
  const doc = view.contentDocument;
  const body = doc?.body;
  if (!body || !view.clientWidth) return;
  body.style.zoom = "1";
  if (display.zoom !== "fit") return;
  const table = anchor ?? body.querySelector("table");
  const rightEdge = () => Math.max(body.getBoundingClientRect().right, table?.getBoundingClientRect().right ?? 0);
  const available = doc.documentElement.clientWidth - 8;
  const zoom = Math.min(1, available / Math.max(1, rightEdge()));
  body.style.zoom = zoom;
  // Some original styles reflow percentage widths after CSS zoom.
  if (rightEdge() > available + 1) body.style.zoom = zoom * available / rightEdge();
}

function bodyPanel(item) {
  const panel = el("section", null, "source-panel");
  const header = el("header", null, "panel-head");
  const actions = el("div", null, "panel-actions");
  const view = frame("공시 본문 원문");
  const formRow = item.form_rows.find((r) => r.period === item.period && r.value === item.form_value);
  let located = null;
  let table = null;
  const jump = button("선택 항목", () => focusAt(view, located, 100));
  jump.disabled = true;
  actions.append(jump, button("문서 처음", () => view.contentWindow.scrollTo(0, 0)), link(item.body_url, "DART 원문 ↗"));
  header.append(el("h3", "공시 본문"), actions);
  panel.append(header, view);
  function fit() { fitFrame(view, table); }
  loadDocument(view, forms[item.form_id], (doc) => {
    table = formRow && doc.querySelector(`[data-review-table="${formRow.table}:0"]`);
    located = formRow && tableRow(doc, `${formRow.table}:0`, formRow.row);
    if (located) {
      const exact = [...located.cells].filter((cell) => compact(cell.textContent) === compact(item.form_value));
      if (exact.length === 1) exact[0].classList.add("review-cell");
      located.classList.add("review-selected");
      jump.disabled = false;
    }
    fit();
    focusAt(view, located, 100);
  });
  return {panel, fit};
}

function attachmentPanel(item) {
  const panel = el("section", null, "source-panel");
  const header = el("header", null, "panel-head");
  const actions = el("div", null, "panel-actions");
  const view = frame("첨부 감사보고서 재무제표 원문");
  const comparison = el("select");
  const scope = el("select");
  const section = el("select");
  const sourceNote = el("p", null, "source-caption");
  comparison.setAttribute("aria-label", "과거 수치 비교 기준");
  if (item.prior) comparison.append(option("prior", "전년도 제출본 · 당기"), option("current", "올해 보고서 · 비교표시"));
  scope.setAttribute("aria-label", "첨부 재무제표 기준");
  section.setAttribute("aria-label", "재무제표 섹션");
  for (const key of ["con", "sep"]) if (item.attachments[key]) scope.append(option(key, scopeNames[key]));
  const preferred = item.scope.startsWith("sep") ? "sep" : "con";
  if (item.attachments[preferred]) scope.value = preferred;
  const originalLink = link("#", "DART 원문 ↗");
  let current;
  let ready = false;
  let anchorTable = null;
  let related = [];
  let relatedIndex = 0;
  const jump = button("관련 행", () => {
    setFocus(related[relatedIndex++ % related.length]);
  });
  if (item.prior) actions.append(comparison);
  actions.append(scope, section, jump, originalLink);
  header.append(el("h3", "첨부 감사보고서 재무제표"), actions, sourceNote);
  panel.append(header, view);
  const notes = el("details", null, "candidate-box");
  if (item.candidates.length) {
    notes.append(el("summary", `${item.prior ? "올해 보고서의 " : ""}기존 후보 위치 ${item.candidates.length}건`));
    for (const candidate of item.candidates) {
      const label = `${scopeNames[candidate.scope]} · 표 ${candidate.table} / 행 ${candidate.row} · ${candidate.label || "행 이름 없음"} · ${candidate.value ?? "—"} ${candidate.unit}`;
      notes.append(button(label, () => {
        if (comparison.value !== "prior" && scope.value === candidate.scope && ready) jumpTo(candidate);
        else if (item.attachments[candidate.scope]) {
          if (item.prior) comparison.value = "current";
          scope.value = candidate.scope;
          showAttachment(candidate);
        }
      }, "candidate"));
    }
    panel.append(notes);
  }
  function fit() { fitFrame(view, anchorTable); }
  function setFocus(row) {
    if (!ready || !row) return;
    view.contentDocument.querySelector(".review-focused")?.classList.remove("review-focused");
    row.classList.add("review-focused");
    focusAt(view, row, 110);
  }
  function jumpTo(location) {
    anchorTable = view.contentDocument.querySelector(`[data-review-table="${location.table}:0"]`);
    fit();
    setFocus(tableRow(view.contentDocument, `${location.table}:0`, location.row));
  }
  function showSection(id) {
    if (!ready || !id) return;
    const doc = view.contentDocument;
    const targets = current.tables.filter((table) => table.section === id);
    anchorTable = targets.length ? doc.querySelector(`[data-review-table="${targets[0].key}"]`) : null;
    fit();
    const heading = doc.querySelector(`[data-review-section~="${id}"]`);
    focusAt(view, heading ?? anchorTable, 14);
    related = [...doc.querySelectorAll(".review-related,.review-location")]
      .filter((row) => targets.some(({key}) => row.closest("[data-review-table]")?.dataset.reviewTable === key));
    relatedIndex = 0;
    jump.disabled = !related.length;
  }
  function showAttachment(location) {
    const prior = comparison.value === "prior";
    const columnPeriod = prior ? "T" : item.period;
    current = attachments[prior ? item.prior.document : item.attachments[scope.value]];
    scope.hidden = prior;
    sourceNote.textContent = prior
      ? (current
        ? [`${scopeNames[item.prior.scope]} · ${item.prior.closing} 결산 · 당기 열`,
          `${readableDate(item.prior.date)} ${({standalone: "외부감사 공시", registration: "증권신고서 첨부"})[item.prior.source] ?? "제출"}`,
          item.prior.separate_only ? "해당 연도 거래소 공시는 별도만 제출" : null].filter(Boolean).join(" · ")
        : `${item.prior.closing ? item.prior.closing + " 결산의 " : ""}전년도 제출본을 확보하지 못했습니다.`)
      : item.prior ? "참고용 · 올해 감사보고서의 전기 비교표시 열" : "";
    sourceNote.hidden = !sourceNote.textContent;
    ready = false;
    related = [];
    anchorTable = null;
    jump.disabled = true;
    originalLink.hidden = !current?.url;
    if (current?.url) originalLink.href = current.url;
    section.replaceChildren(...(current?.sections ?? []).map(({id, name}) => option(id, name)));
    section.disabled = !section.options.length;
    const target = current?.sections.find(({kind}) => kind === item.expected || (item.expected === "IS" && kind === "CI"));
    if (target) section.value = target.id;
    const empty = prior ? {markup: "<body><p>전년도 원문의 당기 값을 확인할 수 없습니다.</p><p>올해 보고서의 비교표시는 위 선택 메뉴에서 열 수 있습니다.</p></body>", css: "body {font: 14px/1.6 system-ui; padding: 12px}"} : null;
    loadDocument(view, current ?? empty, (doc) => {
      ready = true;
      const pattern = item.account_pattern ? new RegExp(item.account_pattern) : null;
      const adjudication = item.adjudication;
      const inherited = item.verification;
      let confirmedMapping = null;
      if (["wrong_account_value", "mapped_difference"].includes(adjudication?.decision)
          && adjudication.url === current?.url) {
        confirmedMapping = adjudication;
      } else if (inherited?.method === "upper" && inherited.url === current?.url) {
        confirmedMapping = {label: inherited.audit.label, amount_won: inherited.audit.amount};
      }
      const referenceAmount = amount(confirmedMapping?.amount_won ?? item.form_number);
      for (const table of current?.tables ?? []) {
        const grid = doc.querySelector(`[data-review-table="${table.key}"]`);
        if (!grid) continue;
        for (const row of grid.rows) {
          const label = compact(row.cells[0]?.textContent);
          if (confirmedMapping && label !== compact(confirmedMapping.label)) continue;
          if (!confirmedMapping && pattern?.test(label)) row.classList.add("review-related");
          for (const cell of row.cells) {
            if (cell.dataset.reviewPeriod !== columnPeriod) continue;
            const value = table.scale ? amount(cell.textContent) : null;
            if (value === null || referenceAmount === null || referenceAmount === 0n) continue;
            const scaled = value * BigInt(table.scale);
            if (scaled !== referenceAmount && scaled !== -referenceAmount) continue;
            if (confirmedMapping) {
              cell.classList.add("review-cell");
              cell.title = "확인된 대응 계정의 금액";
              row.classList.add("review-location");
            } else {
              const same = scaled === referenceAmount;
              cell.classList.add(same ? "review-exact" : "review-sign");
              cell.title = same ? "공시 값과 일치" : "공시 값과 절댓값 일치, 부호 다름";
              row.classList.add("review-related");
            }
          }
        }
      }
      if (!prior && !confirmedMapping) {
        for (const place of item.places.filter((p) => p.scope === scope.value)) {
          tableRow(doc, `${place.table}:0`, place.row)?.classList.add("review-location");
        }
      }
      showSection(section.value);
      if (location) jumpTo(location);
      else if (confirmedMapping) setFocus(doc.querySelector(".review-location"));
    });
  }
  comparison.addEventListener("change", () => showAttachment());
  scope.addEventListener("change", () => showAttachment());
  section.addEventListener("change", () => showSection(section.value));
  showAttachment();
  return {panel, fit};
}

function selectCase(item, reveal = false) {
  observer?.disconnect();
  selected = item;
  for (const node of $("list").children) {
    const active = node.dataset.caseId === item?.id;
    node.setAttribute("aria-current", active ? "true" : "false");
    if (active && reveal) node.scrollIntoView({block: "nearest"});
  }
  if (!item) {
    $("detail").replaceChildren(el("p", "조건에 맞는 검토 항목이 없습니다.", "empty"));
    return;
  }
  history.replaceState(null, "", "#" + encodeURIComponent(item.id));
  const index = filtered.indexOf(item);
  const header = el("header", null, "case-head");
  const top = el("div", null, "case-top");
  const pager = el("div", null, "pager");
  const previous = button("이전", () => selectCase(filtered[index - 1], true));
  const next = button("다음", () => selectCase(filtered[index + 1], true));
  previous.disabled = index === 0;
  next.disabled = index === filtered.length - 1;
  pager.append(previous, el("span", `${index + 1} / ${filtered.length}`), next);
  top.append(el("h2", item.corp), pager);
  header.append(top, el("p", `${scopeNames[item.scope]} · ${item.detailed_label}`, "field"),
    el("p", [marketNames[item.market], item.stock, readableDate(item.date), item.rcept_no, item.report].filter(Boolean).join(" · "), "meta"));
  const note = el("section", null, "review-note");
  note.append(el("strong", `${periodNames[item.period] ?? item.period} 공시 값 ${item.form_value}원`));
  if (item.verification?.method === "upper") {
    const mapping = item.verification;
    note.append(el("p", `상단 ${scopeNames[mapping.scope]} ${mapping.upper_label} ${numberText(mapping.upper_amount)}원 → ${mapping.audit.label}`));
  } else if (item.verification?.method === "upper_less_nci") {
    const mapping = item.verification;
    note.append(el("p", `첨부의 ${mapping.audit.label} ${numberText(mapping.audit.amount)}원 − ${mapping.non_controlling.label} ${numberText(mapping.non_controlling.amount)}원 = ${numberText(mapping.derived_amount)}원`));
  } else if (item.verification) {
    note.append(el("p", item.verification.status));
  }
  if (item.refixing) note.append(el("p", `리픽싱조건부 금융부채 평가손실 제외 여부 · ${item.refixing}`));
  if (item.adjudication) {
    const result = item.adjudication;
    note.append(el("p", `${result.status} · ${result.label}`), el("p", result.reason));
    note.append(el("p", result.account_check));
    if (result.formula) note.append(el("p", result.formula));
    note.append(link(result.url, result.source + " ↗"));
    if (result.support_url) {
      const support = el("p");
      support.append(link(result.support_url, result.support_source + " ↗"));
      note.append(support);
    }
  } else if (item.prior) {
    const values = item.prior.comparison;
    if (values) {
      const previous = `${numberText(values.prior.amount)}원${values.matches_prior ? " (공시와 금액 동일)" : ""}`;
      const current = values.current
        ? `${numberText(values.current.amount)}원${values.matches_current ? " (공시와 금액 동일)" : ""}`
        : "해당 계정 금액 미확정";
      note.append(el("p", `전년도 제출본 당기 ${previous} · 올해 보고서 비교표시 ${current}`));
    } else {
      note.append(el("p", "직전 수치의 대조 기준은 해당 연도에 제출한 감사보고서의 당기 열입니다."));
    }
  } else note.append(el("p", item.note));
  const details = el("details");
  const summary = `${causes[item.cause] ?? item.cause} · 신뢰도 ${confidenceNames[item.confidence]}`;
  details.append(el("summary", item.prior ? `올해 비교표시로 한 초기 판정 · ${summary}` : `${summary} · 판정 정보`));
  if (item.prior || item.adjudication) details.append(el("p", item.note));
  details.append(el("p", `규칙 판정  ${ruleNames[item.rule_status] ?? item.rule_status}${item.rule_reason ? " · " + item.rule_reason : ""}`));
  if (item.ds !== null) details.append(el("p", `DeepSearch 참고 금액 ${numberText(item.ds)}원`));
  note.append(details);

  const documents = el("div", null, "source-grid");
  const body = bodyPanel(item);
  const attached = attachmentPanel(item);
  documents.append(body.panel, attached.panel);
  const toolbar = el("div", null, "toolbar");
  const side = button("", () => {
    display.hideList = !display.hideList;
    updateDisplay();
  });
  const mode = el("select");
  mode.setAttribute("aria-label", "비교 화면 보기");
  mode.append(option("both", "나란히 보기"), option("body", "공시 본문만"), option("attachment", "첨부 재무제표만"));
  mode.value = display.mode;
  const zoom = el("select");
  zoom.setAttribute("aria-label", "문서 확대");
  zoom.append(option("fit", "너비 맞춤"), option("original", "원본 크기"));
  zoom.value = display.zoom;
  mode.addEventListener("change", () => { display.mode = mode.value; updateDisplay(); });
  zoom.addEventListener("change", () => { display.zoom = zoom.value; body.fit(); attached.fit(); });
  const displayActions = el("div", null, "panel-actions");
  displayActions.append(mode, zoom);
  toolbar.append(side, displayActions);
  $("detail").replaceChildren(header, note, toolbar, documents);
  function updateDisplay() {
    document.querySelector(".workspace").classList.toggle("hide-list", display.hideList);
    side.textContent = display.hideList ? "목록 펼치기" : "목록 접기";
    side.setAttribute("aria-expanded", String(!display.hideList));
    documents.classList.toggle("single", display.mode !== "both");
    body.panel.hidden = display.mode === "attachment";
    attached.panel.hidden = display.mode === "body";
    body.fit();
    attached.fit();
  }
  updateDisplay();
  observer = new ResizeObserver(() => { body.fit(); attached.fit(); });
  observer.observe(body.panel);
  observer.observe(attached.panel);
}

for (const item of cases) {
  item.searchText = compact([item.corp, item.stock, item.detailed_label, item.field_key, item.rcept_no, item.form_value,
    item.note, item.adjudication?.status, item.adjudication?.label, item.adjudication?.account_check,
    causes[item.cause], scopeNames[item.scope], marketNames[item.market]].filter(Boolean).join(" "));
}
$("coverage").textContent = `검토 필요 ${cases.length}건 · 공시 ${new Set(cases.map((item) => item.rcept_no)).size}건`;
for (const [key, name] of Object.entries(bucketNames)) {
  $("bucket").append(option(key, `${name} ${cases.filter((item) => item.bucket === key).length}`));
}
for (const key of new Set(cases.map((item) => item.period))) {
  $("period").append(option(key, `${periodNames[key] ?? key} ${cases.filter((item) => item.period === key).length}건`));
}
for (const [key, name] of Object.entries(marketNames)) $("market").append(option(key, name));
$("search").addEventListener("input", () => filtersChanged(selected?.id));
for (const id of ["bucket", "market", "period"]) $(id).addEventListener("change", () => filtersChanged(selected?.id));
$("clear").addEventListener("click", () => {
  $("search").value = $("bucket").value = $("market").value = $("period").value = "";
  filtersChanged(selected?.id);
  $("search").focus();
});
const linkedCase = cases.find((item) => location.hash.slice(1) === encodeURIComponent(item.id));
filtersChanged(linkedCase?.id);
