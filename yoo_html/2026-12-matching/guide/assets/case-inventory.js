"use strict";

(() => {
  const sections = [...document.querySelectorAll("[data-inventory]")];
  const market = document.querySelector("[data-case-market-filter]");
  const topics = [...document.querySelectorAll("[data-market-totals]")].map(topic => ({
    topic, totals: JSON.parse(topic.dataset.marketTotals), examples: [...topic.querySelectorAll("[data-case-market]")],
    inventory: topic.querySelector("[data-inventory]"), title: topic.querySelector("[data-inventory-title]"),
    summary: topic.querySelector("[data-inventory-totals]")
  }));
  const sectionLinks = [...document.querySelectorAll(".section-nav a")];
  const dataUrl = new URL("case-inventory-data.js" + new URL(document.currentScript.src).search, document.currentScript.src);
  const pageSize = 10;
  const number = new Intl.NumberFormat("ko-KR");
  let pending;

  function selectedTotals(totals) {
    return (market.value ? totals.markets?.[market.value] : totals) || {};
  }

  function filterTopics() {
    const name = market.selectedOptions[0].textContent;
    for (const {topic, totals, examples, inventory, title, summary} of topics) {
      const {items = 0, companies = 0, filings = 0} = selectedTotals(totals);
      const navCount = document.querySelector(`[data-nav-count="${topic.id}"]`);
      if (navCount) navCount.textContent = `(${number.format(companies)}사)`;
      for (const example of examples) example.hidden = !!market.value && example.dataset.caseMarket !== market.value;
      topic.hidden = !!market.value && items === 0 && !examples.some(example => !example.hidden);
      if (inventory) {
        inventory.hidden = items === 0;
        title.textContent = `${market.value ? name + " " : ""}${number.format(companies)}개 회사`;
        summary.textContent = `같은 회사의 반복 사례는 한 줄로 묶었습니다 · 전체 ${number.format(items)}개 항목 · 공시 ${number.format(filings)}건`;
      }
    }
    for (const link of sectionLinks) link.hidden = !!document.getElementById(link.hash.slice(1))?.hidden;
  }

  market.addEventListener("change", filterTopics);
  filterTopics();

  function inventoryData() {
    if (!pending) {
      pending = new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = dataUrl.href;
        script.onload = () => window.YooCaseData ? resolve(window.YooCaseData) : reject();
        script.onerror = reject;
        document.head.append(script);
      });
    }
    return pending;
  }

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function message(rows, text) {
    const row = element("tr"), cell = element("td", text);
    cell.colSpan = 4;
    row.append(cell);
    rows.replaceChildren(row);
  }

  function resultRow(record) {
    const [company, id, year, market, account, period, state, label, report, example, detail, same] = record;
    const row = element("tr");
    const issuer = element("td");
    issuer.append(element("b", company), element("span", `${id} · ${market} · ${year}년`, "small filing-id"));
    if (same) issuer.append(element("span", same, "small repeat-note"));
    const field = element("td");
    field.append(element("span", account), element("span", period, "small filing-id"));
    const review = element("td");
    if (label) review.append(element("b", label));
    review.append(element(label ? "span" : "b", state, label ? "small filing-id" : ""));
    if (report) review.append(element("span", report, "small filing-id"));
    const sources = element("td");
    if (detail) {
      // 행을 누르면 바로 아래에 공시 본문 ↔ 첨부 감사보고서 비교를 펼친다(새 창 없이)
      row.classList.add("expandable");
      row.tabIndex = 0;
      row.setAttribute("aria-expanded", "false");
      const hint = element("span", "▸ 펼쳐 보기", "expand-hint");
      sources.append(hint);
      const toggle = () => {
        const open = row.nextElementSibling?.classList.contains("detail-row");
        if (open) {
          row.nextElementSibling.remove();
          row.setAttribute("aria-expanded", "false");
          hint.textContent = "▸ 펼쳐 보기";
          return;
        }
        const panel = element("tr", "", "detail-row"), cell = element("td");
        cell.colSpan = 4;
        const frame = element("iframe");
        frame.src = new URL(detail, dataUrl.href.replace(/assets\/[^/]*$/, "")).href;
        frame.title = `${company} ${account} 공시 본문과 감사보고서 비교`;
        frame.loading = "lazy";
        cell.append(frame);
        panel.append(cell);
        row.after(panel);
        row.setAttribute("aria-expanded", "true");
        hint.textContent = "▾ 접기";
      };
      row.addEventListener("click", event => { if (!event.target.closest("a")) toggle(); });
      row.addEventListener("keydown", event => { if ((event.key === "Enter" || event.key === " ") && !event.target.closest("a")) { event.preventDefault(); toggle(); } });
    }
    const dart = element("a", "DART ↗");
    dart.href = `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${encodeURIComponent(id)}`;
    dart.target = "_blank";
    dart.rel = "noopener";
    sources.append(dart);
    sources.className = "inventory-sources";
    row.append(issuer, field, review, sources);
    return row;
  }

  function exportCases(rows, topic) {
    const headers = ["회사", "대표 접수번호", "접수연도", "시장", "공시 항목", "기간", "라벨 확인 상태", "감사보고서 라벨", "근거 보고서", "같은 유형 묶음", "DART"];
    function csvValue(value) {
      const unsafe = /^[\s]*[=+@-]/.test(value) && !/^-?[0-9,.]+$/.test(value);
      return '"' + (unsafe ? "'" : "") + value.replaceAll('"', '""') + '"';
    }
    const lines = [headers, ...rows.map(row => [
      ...row.slice(0, 9), row[11] || "", `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${encodeURIComponent(row[1])}`
    ])];
    const file = new Blob(["\uFEFF", lines.map(row => row.map(csvValue).join(",")).join("\r\n")], {type:"text/csv;charset=utf-8"});
    const url = URL.createObjectURL(file);
    const link = element("a");
    const scope = market.value ? `_${market.selectedOptions[0].textContent}` : "";
    link.download = `감사보고서_검토_${topic}${scope}.csv`;
    link.href = url;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function render(section) {
    const target = section.querySelector("[data-case-rows]");
    let data;
    try {
      data = await inventoryData();
    } catch {
      message(target, "사례 데이터를 읽지 못했습니다. 안내서 assets 폴더가 함께 있는지 확인해 주세요.");
      return;
    }
    const topic = section.dataset.inventory;
    const all = (data.groups[topic] || []).map(ids => ids.map(id => data.words[id]));
    const query = section.querySelector("[data-case-filter]");
    const pageInput = section.querySelector("[data-case-page]");
    const position = section.querySelector("[data-case-position]");
    const previous = section.querySelector("[data-case-prev]");
    const next = section.querySelector("[data-case-next]");
    const download = section.querySelector("[data-case-download]");
    let marketRows, filtered, page = 1;

    function update() {
      const max = Math.max(1, Math.ceil(filtered.length / pageSize));
      page = Math.max(1, Math.min(page, max));
      pageInput.max = max;
      pageInput.value = page;
      pageInput.disabled = max === 1;
      previous.disabled = page <= 1;
      next.disabled = page >= max;
      const start = (page - 1) * pageSize;
      if (filtered.length) {
        target.replaceChildren(...filtered.slice(start, start + pageSize).map(resultRow));
        position.textContent = `${number.format(start + 1)}–${number.format(Math.min(start + pageSize, filtered.length))} / ${number.format(filtered.length)}개 · ${number.format(max)}페이지`;
      } else {
        message(target, "검색 결과가 없습니다.");
        position.textContent = "0개";
      }
    }

    function filterRows() {
      const terms = query.value.toLocaleLowerCase("ko").trim().split(/\s+/).filter(Boolean);
      filtered = terms.length ? marketRows.filter(row => {
        const haystack = row.join(" ").toLocaleLowerCase("ko");
        return terms.every(term => haystack.includes(term));
      }) : marketRows;
      page = 1;
      update();
    }

    function filterMarketRows() {
      const name = market.selectedOptions[0].textContent;
      marketRows = market.value ? all.filter(row => row[3] === name) : all;
      download.textContent = market.value ? `${name} CSV 받기` : "CSV 받기";
      filterRows();
    }

    query.addEventListener("input", filterRows);
    market.addEventListener("change", filterMarketRows);
    pageInput.addEventListener("change", () => { page = Math.trunc(Number(pageInput.value)) || 1; update(); });
    previous.addEventListener("click", () => { page--; update(); });
    next.addEventListener("click", () => { page++; update(); });
    download.addEventListener("click", () => exportCases(marketRows, topic));
    filterMarketRows();
    // 처음 그릴 때만 첫 행을 펼쳐 원문 비교를 바로 보여 준다
    target.querySelector("tr.expandable")?.click();
  }

  if (!("IntersectionObserver" in window)) {
    sections.forEach(render);
    return;
  }
  const observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        observer.unobserve(entry.target);
        render(entry.target);
      }
    }
  }, {rootMargin: "250px"});
  sections.forEach(section => observer.observe(section));
})();
