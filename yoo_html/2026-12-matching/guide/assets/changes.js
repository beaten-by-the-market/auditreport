// 원본 코드 변경 내역: 폴더 트리 → 파일 선택 → 주제별 변경 → 전/후 코드
(function () {
  const data = window.YooChanges;
  if (!data) return;
  const tree = document.getElementById("change-tree");
  const detail = document.getElementById("change-detail");
  const STATUS = {
    modified: ["수정", "원본 파일을 고쳤습니다"],
    new: ["새 파일", "이번에 새로 만든 파일"],
    restored: ["확장자 복원", ".txt → .js, 내용 동일"],
    data: ["새 데이터", "과거 공시 값"],
    doc: ["안내서", "설명 페이지, 동작과 무관"],
    removed: ["삭제", "원본에만 있는 파일"],
    same: ["그대로", ""],
  };
  const KIND = {override: "원본 함수 덮어씀", add: "새로 추가", edit: "원본 코드 수정"};
  const topicName = Object.fromEntries(data.topics.map(t => [t.key, t.name]));
  const topicDesc = Object.fromEntries(data.topics.map(t => [t.key, t.desc]));
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));

  // ── 트리 ──
  const root = {name: "2026-12-matching", dirs: {}, files: []};
  for (const f of data.files) {
    const parts = f.path.replace(/\/$/, "").split("/");
    let node = root;
    if (f.folder) { node.files.push({...f, label: parts[parts.length - 1] + "/"}); continue; }
    for (const p of parts.slice(0, -1)) node = node.dirs[p] ??= {name: p, dirs: {}, files: []};
    node.files.push({...f, label: parts[parts.length - 1]});
  }
  const changed = f => !["same"].includes(f.status);
  function countChanged(node) {
    return node.files.filter(changed).length + Object.values(node.dirs).reduce((a, d) => a + countChanged(d), 0);
  }
  function renderNode(node, depth) {
    let out = "";
    const dirs = Object.values(node.dirs).sort((a, b) => a.name.localeCompare(b.name));
    for (const d of dirs) {
      const n = countChanged(d);
      out += `<li class="ct-dir"><details ${n ? "open" : ""}><summary><span class="ct-icon">📁</span>${esc(d.name)}/ ${n ? `<span class="ct-dirnote">${n}개 변경</span>` : ""}</summary><ul>${renderNode(d, depth + 1)}</ul></details></li>`;
    }
    const files = node.files.slice().sort((a, b) => (changed(b) - changed(a)) || a.label.localeCompare(b.label));
    for (const f of files) {
      const [badge] = STATUS[f.status] || [f.status];
      const count = f.changes ? `<span class="ct-count">${f.changes.length}</span>` : "";
      out += `<li class="ct-file ct-${f.status}"><button type="button" data-path="${esc(f.path)}">${esc(f.label)} <span class="ct-badge">${esc(badge)}</span>${count}</button></li>`;
    }
    return out;
  }
  // 위아래 배치: 최상위 파일 묶음과 최상위 폴더를 화면 폭에 맞춰 한 칸씩 나란히 놓는다
  const topFiles = {name: root.name, dirs: {}, files: root.files};
  const blocks = [`<div class="ct-block"><p class="ct-head">📁 ${esc(root.name)}/ <span class="ct-dirnote">최상위 파일</span></p><ul class="ct-root">${renderNode(topFiles, 0)}</ul></div>`];
  for (const d of Object.values(root.dirs).sort((a, b) => countChanged(b) - countChanged(a) || a.name.localeCompare(b.name))) {
    const n = countChanged(d);
    blocks.push(`<div class="ct-block"><p class="ct-head">📁 ${esc(d.name)}/ ${n ? `<span class="ct-dirnote">${n}개 변경</span>` : ""}</p><ul class="ct-root">${renderNode(d, 1)}</ul></div>`);
  }
  tree.innerHTML = `<div class="ct-grid">${blocks.join("")}</div>`;

  // ── 상세 ──
  function codeBlock(text, start, empty) {
    if (!text) return `<div class="cd-empty">${esc(empty)}</div>`;
    const lines = text.split("\n");
    return `<pre class="cd"><code>${lines.map((l, i) => `<span class="cd-line"><span class="cd-no">${start ? start + i : ""}</span>${esc(l) || " "}</span>`).join("")}</code></pre>`;
  }
  function changeItem(c, i) {
    const lines = c.kind === "edit"
      ? `원본 ${c.before_line}행 → 개선판 ${c.after_line}행`
      : c.kind === "override" ? `원본 ${c.before_line}행의 함수 → 개선판 ${c.after_line}행에서 다시 정의` : `개선판 ${c.after_line}행`;
    return `<details class="cg-item" data-i="${i}"><summary><span class="cg-kind cg-${c.kind}">${esc(KIND[c.kind])}</span>
      <b class="cg-name">${esc(c.name || "(이름 없는 수정)")}</b> <span class="cg-lines">${esc(lines)}</span>
      ${c.desc ? `<span class="cg-desc">${esc(c.desc)}</span>` : ""}</summary><div class="cg-body"></div></details>`;
  }
  function show(path, scroll = true) {
    const f = data.files.find(x => x.path === path);
    if (!f) return;
    for (const b of tree.querySelectorAll("button[data-path]")) b.classList.toggle("on", b.dataset.path === path);
    const [badge, note] = STATUS[f.status] || [f.status, ""];
    let html = `<h2 class="cd-title">${esc(f.path)} <span class="ct-badge">${esc(badge)}</span></h2>`;
    html += `<p class="cd-note">${esc(f.note || note)}</p>`;
    const changes = f.changes || [];
    if (!changes.length) { detail.innerHTML = html + (f.status === "same" ? `<p class="small">원본과 같습니다.</p>` : ""); return; }
    const groups = {};
    changes.forEach((c, i) => (groups[c.topic] ??= []).push([c, i]));
    const order = data.topics.map(t => t.key).filter(k => groups[k]);
    const overrides = changes.filter(c => c.kind === "override").length;
    html += `<p class="cd-sum">변경 ${changes.length}곳 · 원본 함수 덮어씀 ${overrides}개 · 주제 ${order.length}개</p>`;
    html += `<div class="cd-chips">${order.map(k => `<a href="#cg-${k}" class="cd-chip">${esc(topicName[k])} <b>${groups[k].length}</b></a>`).join("")}</div>`;
    for (const k of order) {
      html += `<section class="cg-topic" id="cg-${k}"><h3>${esc(topicName[k])}</h3><p class="small">${esc(topicDesc[k])}</p>${groups[k].map(([c, i]) => changeItem(c, i)).join("")}</section>`;
    }
    detail.innerHTML = html;
    detail.querySelectorAll(".cg-item").forEach(el => el.addEventListener("toggle", () => {
      const body = el.querySelector(".cg-body");
      if (!el.open || body.dataset.done) return;
      const c = changes[Number(el.dataset.i)];
      body.innerHTML = `<div class="cd-pair"><div><p class="cd-side">전 · 원본</p>${codeBlock(c.before, c.before_line, "원본에 없음 (새로 추가)")}</div>
        <div><p class="cd-side">후 · 개선판</p>${codeBlock(c.after, c.after_line, "")}</div></div>`;
      body.dataset.done = "1";
    }));
    if (scroll) detail.scrollIntoView({block: "start"});
  }
  tree.addEventListener("click", e => { const b = e.target.closest("button[data-path]"); if (b) { history.replaceState(null, "", "#file=" + encodeURIComponent(b.dataset.path)); show(b.dataset.path); } });
  document.addEventListener("click", e => {
    const a = e.target.closest("a[data-open]");
    if (!a) return;
    e.preventDefault();
    show(a.dataset.open);
    const name = a.dataset.fn;
    if (name) {
      const item = [...detail.querySelectorAll(".cg-item")].find(el => el.querySelector(".cg-name")?.textContent === name);
      if (item) { item.open = true; item.scrollIntoView({block: "start"}); }
    }
  });
  const fromHash = decodeURIComponent((location.hash.match(/#file=(.*)$/) || [])[1] || "");
  show(fromHash || "kosdaq.html", !!fromHash);
})();
