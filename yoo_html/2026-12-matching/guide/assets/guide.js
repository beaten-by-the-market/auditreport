"use strict";

for (const comparison of document.querySelectorAll(".comparison")) {
  const body = comparison.querySelector("[data-form]");
  const reports = [...comparison.querySelectorAll("[data-report]")];
  const tabs = [...comparison.querySelectorAll("[data-tab]")];

  function rowIn(frame, mark) {
    return frame?.contentDocument?.querySelector(mark ? `[data-map~="${mark}"]` : ".map-row");
  }

  function focusRow(frame, mark) {
    const row = rowIn(frame, mark) || rowIn(frame);
    if (!row || frame.hidden || !frame.clientHeight) return;
    frame.contentDocument.querySelector("[data-active-map]")?.removeAttribute("data-active-map");
    if (mark && row.dataset.map.split(" ").includes(mark)) row.dataset.activeMap = mark;
    const viewport = frame.contentWindow;
    viewport.scrollTo({
      top: viewport.scrollY + row.getBoundingClientRect().top - 55,
      left: 0
    });
  }

  function setReport(index) {
    reports.forEach((frame, i) => { frame.hidden = i !== index; });
    tabs.forEach((tab, i) => { tab.setAttribute("aria-pressed", String(i === index)); });
  }

  for (const frame of [body, ...reports].filter(Boolean)) {
    frame.addEventListener("load", () => focusRow(frame, frame.dataset.focus));
    focusRow(frame, frame.dataset.focus);
  }

  for (const [index, tab] of tabs.entries()) {
    tab.addEventListener("click", () => {
      setReport(index);
      focusRow(reports[index], reports[index].dataset.focus);
    });
  }

  comparison.addEventListener("click", event => {
    const button = event.target.closest("[data-mark]");
    if (!button) return;
    const mark = button.dataset.mark;
    if (body) {
      body.dataset.focus = mark;
      focusRow(body, mark);
    }
    const index = reports.findIndex(frame => frame.dataset.labels.split(" ").includes(mark));
    if (index < 0) return;
    setReport(index);
    reports[index].dataset.focus = mark;
    focusRow(reports[index], mark);
  });

  comparison.closest("details")?.addEventListener("toggle", event => {
    if (event.currentTarget.open) {
      for (const frame of [body, ...reports].filter(Boolean)) focusRow(frame, frame.dataset.focus);
    }
  });
}

function markSection() {
  for (const link of document.querySelectorAll(".section-nav a")) {
    if (link.hash === (location.hash || document.querySelector(".section-nav a")?.hash || "#overview")) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
}
window.addEventListener("hashchange", markSection);
markSection();

// 왼쪽 메뉴로 이동하면 제목을 화면 맨 위에 둔다. 이동 직후 위쪽 목록이 늦게 그려져 높이가 바뀌어도
// 1.5초 동안 제목 위치를 다시 맞춘다(사용자가 직접 스크롤하면 바로 멈춤).
(function () {
  const GAP = 18;
  let stop = null;
  function pin(hash) {
    if (stop) stop();
    const target = hash && document.getElementById(decodeURIComponent(hash.slice(1)));
    if (!target) return;
    let alive = true;
    const until = performance.now() + 1500;
    const cancel = () => { alive = false; };
    stop = () => { alive = false; for (const e of ["wheel", "touchstart", "keydown", "mousedown"]) window.removeEventListener(e, cancel, true); };
    for (const e of ["wheel", "touchstart", "keydown", "mousedown"]) window.addEventListener(e, cancel, {capture: true, passive: true});
    const tick = () => {
      if (!alive) return;
      const top = target.getBoundingClientRect().top;
      if (Math.abs(top - GAP) > 2) window.scrollBy(0, top - GAP);
      if (performance.now() < until) setTimeout(tick, 60); else stop();
    };
    tick();
  }
  document.addEventListener("click", event => {
    const link = event.target.closest(".section-nav a[href^='#']");
    if (!link) return;
    event.preventDefault();
    history.pushState(null, "", link.hash);
    markSection();
    pin(link.hash);
  });
  window.addEventListener("load", () => { if (location.hash) pin(location.hash); });
  window.addEventListener("popstate", () => { markSection(); pin(location.hash); });
})();
