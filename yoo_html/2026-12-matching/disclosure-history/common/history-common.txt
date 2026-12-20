(function() {
  "use strict";
  const data = Array.isArray(window.DISCLOSURES) ? window.DISCLOSURES : [];
  const config = window.HISTORY_CONFIG || {};
  const $ = id => document.getElementById(id);
  const normalize = value => String(value || "").toLowerCase().replace(/주식회사|\(주\)|㈜|\s+/g, "");
  let selected = null;
  const release = document.querySelector(".app-header .package-release")?.textContent;
  document.title = [config.pageTitle || "과거 공시 조회", release].filter(Boolean).join(" · ");
  $("pageTitle").textContent = config.pageTitle || "과거 공시 조회";
  $("pageDescription").textContent = `${config.marketLabel||""} 감사보고서 제출 공시의 본문과 첨부 감사보고서를 조회합니다.`;

  function setFrame(frameId, emptyId, path, emptyText) {
    const frame = $(frameId),
      empty = $(emptyId);
    if (path) {
      frame.src = path;
      frame.classList.remove("hidden");
      empty.classList.add("hidden");
    } else {
      frame.removeAttribute("src");
      frame.classList.add("hidden");
      empty.textContent = emptyText;
      empty.classList.remove("hidden");
    }
  }

  function showAttachment(kind) {
    if (!selected) return;
    const path = selected.attachments?.[kind] || null;
    $("separateButton").classList.toggle("active", kind === "separate" && !!path);
    $("consolidatedButton").classList.toggle("active", kind === "consolidated" && !!path);
    $("attachmentTitle").textContent = path ? (kind === "separate" ? "별도감사보고서" : "연결감사보고서") : "첨부서류";
    setFrame("attachmentViewer", "emptyAttachment", path, "등록된 첨부서류가 없습니다.");
  }

  function configureAttachments(item) {
    const separate = !!item.attachments?.separate,
      consolidated = !!item.attachments?.consolidated;
    $("separateButton").disabled = !separate;
    $("consolidatedButton").disabled = !consolidated;
    $("separateButton").textContent = separate ? "별도감사보고서" : "별도 없음";
    $("consolidatedButton").textContent = consolidated ? "연결감사보고서" : "연결 없음";
    if (separate) showAttachment("separate");
    else if (consolidated) showAttachment("consolidated");
    else showAttachment("separate");
  }

  function clearDocuments() {
    selected = null;
    $("bodyTitle").textContent = "공시 본문";
    $("attachmentTitle").textContent = "첨부서류";
    $("separateButton").disabled = true;
    $("consolidatedButton").disabled = true;
    $("separateButton").textContent = "별도 없음";
    $("consolidatedButton").textContent = "연결 없음";
    $("separateButton").classList.remove("active");
    $("consolidatedButton").classList.remove("active");
    setFrame("bodyViewer", "emptyBody", null, "좌측에서 공시를 선택하면 본문이 표시됩니다.");
    setFrame("attachmentViewer", "emptyAttachment", null, "선택한 공시의 첨부서류가 표시됩니다.");
  }

  function openItem(item, row, radio) {
    selected = item;
    document.querySelectorAll("#resultsBody tr").forEach(el => el.classList.remove("active"));
    row.classList.add("active");
    radio.checked = true;
    $("bodyTitle").textContent = `${item.submitter} · ${item.submittedAt} · ${item.title}`;
    setFrame("bodyViewer", "emptyBody", item.bodyPath, "공시 본문 파일이 없습니다.");
    configureAttachments(item);
  }

  function addCell(row, text) {
    const cell = document.createElement("td");
    cell.textContent = text;
    row.appendChild(cell);
  }

  function renderResults(items, query) {
    const body = $("resultsBody");
    body.replaceChildren();
    clearDocuments();
    if (!items.length) {
      const row = document.createElement("tr");
      row.className = "no-results";
      const cell = document.createElement("td");
      cell.colSpan = 5;
      cell.textContent = `‘${query}’에 해당하는 공시가 없습니다.`;
      row.appendChild(cell);
      body.appendChild(row);
      $("message").textContent = "검색 결과 0건";
      return;
    }
    $("message").textContent = `검색 결과 ${items.length}건 · 접수번호 내림차순`;
    items.forEach((item, index) => {
      const row = document.createElement("tr");
      const selectCell = document.createElement("td");
      const radio = document.createElement("input");
      radio.type = "radio";
      radio.name = "disclosureSelection";
      radio.setAttribute("aria-label", `${item.submitter} ${item.disclosureId} 선택`);
      selectCell.appendChild(radio);
      row.appendChild(selectCell);
      addCell(row, item.disclosureId);
      addCell(row, item.submitter);
      addCell(row, item.submittedAt);
      addCell(row, item.title);
      const choose = () => openItem(item, row, radio);
      row.addEventListener("click", choose);
      radio.addEventListener("click", event => {
        event.stopPropagation();
        choose();
      });
      body.appendChild(row);
      if (index === 0) choose();
    });
  }

  function search() {
    const raw = $("submitterInput").value.trim();
    if (!raw) {
      $("message").textContent = "제출인을 입력해 주세요.";
      $("submitterInput").focus();
      return;
    }
    const query = normalize(raw);
    const items = data.filter(item => normalize(item.submitter).includes(query)).sort((a, b) => b
      .disclosureId.localeCompare(a.disclosureId)).slice(0, 5);
    renderResults(items, raw);
  }

  function reset() {
    $("submitterInput").value = "";
    $("resultsBody").innerHTML = '<tr class="no-results"><td colspan="5">제출인을 검색해 주세요.</td></tr>';
    clearDocuments();
    $("message").textContent = `등록된 본문 공시 ${data.length}건`;
    $("submitterInput").focus();
  }
  $("searchButton").addEventListener("click", search);
  $("submitterInput").addEventListener("keydown", event => {
    if (event.key === "Enter") search();
  });
  $("resetButton").addEventListener("click", reset);
  $("separateButton").addEventListener("click", () => showAttachment("separate"));
  $("consolidatedButton").addEventListener("click", () => showAttachment("consolidated"));
  clearDocuments();
  $("message").textContent = `등록된 본문 공시 ${data.length}건`;
})();
