/**
 * 빠른 실행 공용 모듈 — 홈(home.js)과 예배 대시보드(dashboard.js)가 같이 쓴다.
 * 찬송가·교독문 번호 실행(후보 선택 포함), 최근 실행 목록(localStorage), 성경 PPT, OBS+Snaz.
 * toast.js 의 notify() 가 먼저 로드되어 있어야 한다.
 */
(function () {
  const RECENT_LIMIT = 5;

  const KINDS = {
    hymn: {
      endpoint: "/api/quick-start/hymn",
      label: "찬송가",
      emptyMessage: "찬송가 장 번호를 입력하세요.",
      storageKey: "quickStart.recent.hymn",
    },
    responsive: {
      endpoint: "/api/quick-start/responsive",
      label: "교독문",
      emptyMessage: "교독문 장 번호를 입력하세요.",
      storageKey: "quickStart.recent.responsive",
    },
  };

  const BROADCAST_STATUS_ICONS = {
    started: "fa-circle-check",
    already_running: "fa-circle-info",
    failed: "fa-circle-exclamation",
  };

  function esc(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/"/g, "&quot;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  /** FastAPI 오류 응답 → 사람이 읽을 문구. 422 는 detail 이 배열({msg}...)이다. */
  function apiError(data, fallback) {
    const detail = data?.detail;
    if (Array.isArray(detail)) {
      const text = detail.map((d) => (d && typeof d === "object" ? d.msg : d)).filter(Boolean).join(", ");
      return text || fallback;
    }
    if (detail && typeof detail === "object") return detail.msg || fallback;
    return detail || fallback;
  }

  async function readJson(res) {
    try {
      return await res.json();
    } catch {
      return {};
    }
  }

  function normalizeNumber(value) {
    const n = Number(value);
    return Number.isFinite(n) && n > 0 ? Math.trunc(n) : 0;
  }

  /** 최근 실행 목록 — 브라우저 localStorage에만 저장 */
  function loadRecent(kind) {
    try {
      const list = JSON.parse(localStorage.getItem(KINDS[kind].storageKey) || "[]");
      if (!Array.isArray(list)) return [];
      // 옛 항목은 번호가 문자열("35")로 저장된 경우가 있어, 숫자로 맞춘 뒤 같은 번호·파일은 하나로 합친다
      const seen = new Set();
      return list
        .map((item) => ({ number: normalizeNumber(item?.number), file_name: String(item?.file_name || "") }))
        .filter((item) => {
          if (item.number <= 0) return false;
          const key = `${item.number}|${item.file_name}`;
          if (seen.has(key)) return false;
          seen.add(key);
          return true;
        });
    } catch {
      return [];
    }
  }

  function saveRecent(kind, number, fileName) {
    const num = normalizeNumber(number);
    const name = String(fileName || "");
    if (!num) return;
    const list = loadRecent(kind).filter((item) => !(item.number === num && item.file_name === name));
    list.unshift({ number: num, file_name: name });
    try {
      localStorage.setItem(KINDS[kind].storageKey, JSON.stringify(list.slice(0, RECENT_LIMIT)));
    } catch {
      // 저장 공간 문제는 무시 (실행 자체에는 영향 없음)
    }
    window.dispatchEvent(new CustomEvent("quickstart:recent", { detail: { kind } }));
  }

  /** 파일명에서 번호·접두사·확장자를 뗀 제목 */
  function baseTitle(fileName) {
    return String(fileName || "")
      .replace(/\.[^.]+$/, "")
      .replace(/^\D*\d+[\s_\-.]*/, "")
      .trim();
  }

  function clip(text, maxLen) {
    return text.length > maxLen ? `${text.slice(0, maxLen)}…` : text;
  }

  function shortTitle(fileName, maxLen = 6) {
    return clip(baseTitle(fileName), maxLen);
  }

  /** 같은 번호 칩끼리 구분되는 부분만 (공통 앞부분 제거, 같으면 확장자) */
  function distinctLabels(fileNames, maxLen = 6) {
    const titles = fileNames.map(baseTitle);
    let common = 0;
    if (titles.length > 1) {
      const first = titles[0];
      while (common < first.length && titles.every((t) => t[common] === first[common])) common += 1;
    }
    return fileNames.map((name, i) => {
      const diff = titles[i].slice(common).replace(/^[\s_\-.]+/, "");
      if (diff) return clip(diff, maxLen);
      const ext = (String(name).match(/\.([^.]+)$/) || [])[1] || "";
      return ext ? ext.toLowerCase() : clip(titles[i], maxLen);
    });
  }

  /** 최근 칩 렌더 — 같은 번호가 여러 파일이면 칩에 제목 일부를 같이 보여 준다 */
  function renderRecentChips(el, kind, onPick, { label = "최근" } = {}) {
    if (!el) return;
    const list = loadRecent(kind);
    if (!list.length) {
      el.innerHTML = "";
      return;
    }
    // 같은 번호가 여러 파일이면 칩 위에 구분 글자를 붙인다
    const byNumber = new Map();
    list.forEach((item, i) => {
      if (!byNumber.has(item.number)) byNumber.set(item.number, []);
      byNumber.get(item.number).push(i);
    });
    const subs = new Array(list.length).fill("");
    byNumber.forEach((indexes) => {
      if (indexes.length < 2) return;
      const labels = distinctLabels(indexes.map((i) => list[i].file_name));
      indexes.forEach((i, k) => { subs[i] = labels[k]; });
    });
    el.innerHTML = (label ? `<span class="quick-start-recent-label">${esc(label)}</span>` : "") + list.map((item, i) => {
      const sub = subs[i];
      return `
      <button type="button" class="quick-start-chip${sub ? " has-sub" : ""}" data-number="${item.number}"
        data-file="${esc(item.file_name)}" title="${esc(item.file_name)}">${item.number}${sub ? `<small class="quick-start-chip-sub">${esc(sub)}</small>` : ""}</button>`;
    }).join("");
    el.querySelectorAll(".quick-start-chip").forEach((btn) => {
      btn.addEventListener("click", () => onPick(Number(btn.dataset.number), btn.dataset.file || null));
    });
  }

  function hideCandidates(el) {
    if (!el) return;
    el.innerHTML = "";
    el.hidden = true;
  }

  function showCandidates(el, message, candidates, onPick, { closable = false } = {}) {
    if (!el) return;
    const closeBtn = closable
      ? `<button type="button" class="quick-start-candidates-close" aria-label="닫기"><i class="fa-solid fa-xmark"></i></button>`
      : "";
    el.innerHTML = `<p class="quick-start-candidates-msg">${esc(message)}${closeBtn}</p>` + candidates.map((name) => `
      <button type="button" class="quick-btn quick-start-candidate" data-file="${esc(name)}">
        <span class="ic"><i class="fa-solid fa-file-powerpoint"></i></span>
        <span>${esc(name)}</span>
      </button>`).join("");
    el.hidden = false;
    el.querySelector(".quick-start-candidates-close")?.addEventListener("click", () => hideCandidates(el));
    el.querySelectorAll(".quick-start-candidate").forEach((btn) => {
      btn.addEventListener("click", () => onPick(btn.dataset.file));
    });
    el.querySelector(".quick-start-candidate")?.focus();
  }

  /**
   * 번호로 찬송가/교독문 실행.
   * 반환: { status: "success", data } | { status: "candidates", message, candidates } | { status: "error" }
   */
  async function runNumber(kind, number, { filename = null, fromRecent = false } = {}) {
    const config = KINDS[kind];
    const num = normalizeNumber(number);
    if (!num) {
      notify(config.emptyMessage, { type: "warning" });
      return { status: "error" };
    }

    notify(`${config.label} ${num}장 화면출력 중...`, { type: "info" });
    try {
      const payload = { number: num };
      if (filename) payload.filename = filename;
      const res = await fetch(config.endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await readJson(res);
      if (!res.ok) {
        // 최근 목록의 파일명이 바뀌었으면 번호로만 다시 찾는다
        if (fromRecent && filename && res.status === 400) {
          return runNumber(kind, num);
        }
        notify(apiError(data, "실행 실패"), { type: "danger" });
        return { status: "error" };
      }
      if (!data.success && data.candidates?.length) {
        notify(data.message, { type: "warning" });
        return { status: "candidates", message: data.message, candidates: data.candidates, number: num };
      }
      notify(`${data.message} (${data.file_name})`, { type: "success" });
      saveRecent(kind, num, data.file_name);
      return { status: "success", data, number: num };
    } catch {
      notify("실행 중 오류가 발생했습니다.", { type: "danger" });
      return { status: "error" };
    }
  }

  async function runScripture(reference) {
    const ref = String(reference || "").trim();
    if (!ref) {
      notify("성경 구절을 입력하세요. 예: 요 3:16-18", { type: "warning" });
      return { status: "error" };
    }
    notify(`${ref} 성경 PPT 생성 중...`, { type: "info" });
    try {
      const res = await fetch("/api/quick-start/scripture", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reference: ref }),
      });
      const data = await readJson(res);
      if (!res.ok) {
        notify(apiError(data, "실행 실패"), { type: "danger" });
        return { status: "error" };
      }
      notify(`${data.message} (${data.file_name})`, { type: "success" });
      return { status: "success", data };
    } catch {
      notify("실행 중 오류가 발생했습니다.", { type: "danger" });
      return { status: "error" };
    }
  }

  function renderBroadcastStatus(el, programs, { settingsHref = null } = {}) {
    if (!el) return;
    el.innerHTML = programs.map((p) => {
      let settingsLink = "";
      if (p.status === "failed") {
        settingsLink = settingsHref
          ? ` <a href="${esc(settingsHref)}" class="quick-broadcast-settings" target="_blank" rel="noopener">경로 설정 열기</a>`
          : ` <a href="#" class="quick-broadcast-settings" data-open-modal="settings" data-ms="paths">경로 설정 열기</a>`;
      }
      return `<li class="is-${esc(p.status)}" title="${esc(p.message)}">
        <i class="fa-solid ${BROADCAST_STATUS_ICONS[p.status] || "fa-circle"}"></i>
        <span>${esc(p.message)}</span>${settingsLink}
      </li>`;
    }).join("");
    el.hidden = !programs.length;
  }

  /** slot: "am"(주일낮예배 자막) | "pm"(주일찬양예배 자막) | 없으면 시각으로 */
  async function runBroadcast(slot) {
    notify("OBS·Snaz 실행 요청 중...", { type: "info" });
    try {
      const url = slot ? `/api/run/broadcast?slot=${encodeURIComponent(slot)}` : "/api/run/broadcast";
      const res = await fetch(url, { method: "POST" });
      const data = await readJson(res);
      if (!res.ok) {
        notify(apiError(data, "OBS·Snaz 실행 실패"), { type: "danger" });
        return { status: "error", programs: [] };
      }
      notify(data.message, { type: data.success ? "success" : "danger" });
      return { status: data.success ? "success" : "failed", programs: data.programs || [], data };
    } catch {
      notify("OBS·Snaz 실행 중 오류가 발생했습니다.", { type: "danger" });
      return { status: "error", programs: [] };
    }
  }

  window.QuickStartCore = {
    KINDS,
    RECENT_LIMIT,
    apiError,
    escapeHtml: esc,
    normalizeNumber,
    loadRecent,
    saveRecent,
    shortTitle,
    renderRecentChips,
    showCandidates,
    hideCandidates,
    runNumber,
    runScripture,
    renderBroadcastStatus,
    runBroadcast,
  };
})();
