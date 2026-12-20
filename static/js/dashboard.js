/** 예배 대시보드 — 예배 중 실행용 작은 창 (843×330 기준) */

(function () {
  const QS = window.QuickStartCore;
  const OUTLINE_STORAGE_KEY = "dashboard.outline";
  const OUTLINE_REMEMBER_MS = 7 * 24 * 60 * 60 * 1000;
  const MEMO_SAVE_DELAY_MS = 800;

  const INPUTS = { hymn: "dash-hymn-num", responsive: "dash-responsive-num" };

  const msgEl = document.getElementById("dash-msg");
  const candEl = document.getElementById("dash-candidates");
  const outlineSelect = document.getElementById("dash-outline");
  const deckBtns = document.querySelectorAll(".dash-deck[data-deck]");

  // ── 알림: 우측 위 작은 박스로 잠깐 띄웠다가 사라진다 (누르면 바로 닫힘) ─────
  const MSG_DURATION_MS = { success: 2600, info: 2600, warning: 4500, danger: 6500 };
  let msgTimer = null;
  let msgHideTimer = null;

  function hideMsg() {
    clearTimeout(msgTimer);
    msgEl.classList.remove("is-show");
    clearTimeout(msgHideTimer);
    msgHideTimer = setTimeout(() => { msgEl.hidden = true; }, 200);
  }

  function armMsgTimer() {
    clearTimeout(msgTimer);
    const type = msgEl.dataset.type || "info";
    msgTimer = setTimeout(hideMsg, MSG_DURATION_MS[type] || MSG_DURATION_MS.info);
  }

  window.notify = function dashboardNotify(message, options = {}) {
    const text = String(message ?? "").trim();
    if (!text || !msgEl) return;
    let type = options.type || (options.error ? "danger" : "info");
    if (type === "error") type = "danger";
    const icon = { success: "fa-circle-check", info: "fa-circle-info", warning: "fa-triangle-exclamation",
      danger: "fa-circle-exclamation" }[type] || "fa-circle-info";
    clearTimeout(msgHideTimer);
    msgEl.innerHTML = `<i class="fa-solid ${icon}" aria-hidden="true"></i><span class="dash-msg-text">${QS.escapeHtml(text)}</span>`;
    msgEl.title = `${text}\n(누르면 닫힘)`;
    msgEl.dataset.type = type;
    msgEl.className = `dash-msg is-${type}`;
    msgEl.hidden = false;
    requestAnimationFrame(() => msgEl.classList.add("is-show"));
    armMsgTimer();
  };

  msgEl?.addEventListener("click", hideMsg);
  msgEl?.addEventListener("mouseenter", () => clearTimeout(msgTimer));  // 읽는 동안은 그대로
  msgEl?.addEventListener("mouseleave", () => { if (!msgEl.hidden) armMsgTimer(); });

  // ── 후보 선택 (매칭 파일이 여러 개) — 예배 PPT·메모 줄을 덮는다 ──────────
  const UNITS = { hymn: "장", responsive: "번" };

  function closeCandidates() {
    QS.hideCandidates(candEl);
  }

  /** 파일 확장자로 짧은 설명: ppsx → 슬라이드쇼, pptx → 편집 파일 */
  function candidateMeta(name) {
    const ext = (String(name).match(/\.([A-Za-z0-9]+)$/)?.[1] || "").toLowerCase();
    if (ext === "ppsx" || ext === "pps" || ext === "ppsm") return "슬라이드쇼";
    if (ext === "pptx" || ext === "ppt" || ext === "pptm") return "편집 파일";
    return ext ? ext.toUpperCase() : "파일";
  }

  function openCandidates(kind, number, message, candidates) {
    const label = QS.KINDS[kind]?.label || "";
    const title = label
      ? `${label} ${number}${UNITS[kind] || ""} 파일이 ${candidates.length}개 있습니다. 띄울 파일을 고르세요.`
      : message;
    candEl.innerHTML = `
      <div class="dash-cand-head">
        <p class="dash-cand-title" title="${QS.escapeHtml(message || title)}">${QS.escapeHtml(title)}</p>
        <button type="button" class="dash-cand-cancel">취소</button>
      </div>
      <div class="dash-cand-list">
        ${candidates.map((name) => `
          <button type="button" class="dash-cand" data-file="${QS.escapeHtml(name)}" title="${QS.escapeHtml(name)}">
            <i class="fa-solid fa-display"></i>
            <span class="dash-cand-text">
              <span class="dash-cand-name">${QS.escapeHtml(name)}</span>
              <span class="dash-cand-meta">${QS.escapeHtml(candidateMeta(name))}</span>
            </span>
          </button>`).join("")}
      </div>`;
    candEl.hidden = false;
    candEl.querySelector(".dash-cand-cancel")?.addEventListener("click", () => {
      closeCandidates();
      notify("파일 고르기를 취소했습니다.", { type: "info" });
    });
    candEl.querySelectorAll(".dash-cand").forEach((btn) => {
      btn.addEventListener("click", async () => {
        closeCandidates();
        await QS.runNumber(kind, number, { filename: btn.dataset.file });
      });
    });
    candEl.querySelector(".dash-cand")?.focus();
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !candEl.hidden) closeCandidates();
  });

  // ── 번호 실행 ──────────────────────────────────────────────────────
  async function runKind(kind, number, { filename = null, fromRecent = false } = {}) {
    closeCandidates();
    const input = document.getElementById(INPUTS[kind]);
    if (input) input.value = number || "";
    if (!number) {
      notify(QS.KINDS[kind].emptyMessage, { type: "warning" });
      input?.focus();
      return;
    }
    const result = await QS.runNumber(kind, number, { filename, fromRecent });
    if (result.status === "candidates") {
      openCandidates(kind, result.number, result.message, result.candidates);
    }
  }

  Object.keys(INPUTS).forEach((kind) => {
    document.getElementById(`dash-${kind}-form`)?.addEventListener("submit", (e) => {
      e.preventDefault();
      const input = document.getElementById(INPUTS[kind]);
      runKind(kind, QS.normalizeNumber(input?.value)).then(() => input?.select());
    });
  });

  // ── 성경 ──────────────────────────────────────────────────────────
  async function runScripture(reference) {
    closeCandidates();
    await QS.runScripture(reference);
  }

  document.getElementById("dash-scripture-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const input = document.getElementById("dash-scripture-ref");
    runScripture(input?.value).then(() => input?.select());
  });

  // ── OBS + Snaz ────────────────────────────────────────────────────
  const broadcastBtns = document.querySelectorAll(".dash-broadcast[data-broadcast-slot]");

  /** 이번 주일(오늘이 주일이면 오늘) YYYYMMDD — 서버 obs_scenes.this_sunday 와 같은 규칙 */
  function thisSundayYmd() {
    const d = new Date();
    d.setDate(d.getDate() + ((7 - d.getDay()) % 7));
    return `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(d.getDate()).padStart(2, "0")}`;
  }

  broadcastBtns.forEach((btn) => {
    btn.title = `${btn.dataset.defaultTitle || "OBS 실행"}\n장면 모음: 예배 스트리밍 ${thisSundayYmd()}`;
  });

  /** 실행 결과는 알림 + 버튼 툴팁(전체 내용), 아이콘 색으로 성공/실패 표시 */
  function showBroadcastResult(btn, programs) {
    if (!programs.length) return;
    const failed = programs.filter((p) => p.status === "failed");
    btn.classList.remove("is-success", "is-failed");
    btn.classList.add(failed.length ? "is-failed" : "is-success");
    btn.title = `${btn.dataset.defaultTitle || "OBS 실행"}\n\n최근 실행 결과:\n`
      + programs.map((p) => `${p.label}: ${p.message}`).join("\n");
  }

  broadcastBtns.forEach((btn) => btn.addEventListener("click", async () => {
    broadcastBtns.forEach((b) => { b.disabled = true; });
    try {
      const result = await QS.runBroadcast(btn.dataset.broadcastSlot);
      showBroadcastResult(btn, result.programs);
    } finally {
      broadcastBtns.forEach((b) => { b.disabled = false; });
    }
  }));

  // ── 목차 선택 (예배 PPT 버튼이 어느 주 것을 열지 정한다) ─────────────
  /** "2026년 6월 21일" / "2026-06-21" → Date (자정) */
  function parseOutlineDate(text) {
    const m = String(text || "").match(/(\d{4})\D+(\d{1,2})\D+(\d{1,2})/);
    if (!m) return null;
    const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    return Number.isNaN(d.getTime()) ? null : d;
  }

  /** 오늘 이후 가장 가까운 날짜(이번 주일), 없으면 가장 최근 지난 날짜 */
  function pickDefaultOutline(outlines) {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    let upcoming = null;
    let past = null;
    outlines.forEach((o) => {
      const d = parseOutlineDate(o.date || o.title || o.fields?.F_날짜);
      if (!d) return;
      if (d >= today) {
        if (!upcoming || d < upcoming.d) upcoming = { o, d };
      } else if (!past || d > past.d) {
        past = { o, d };
      }
    });
    return (upcoming || past)?.o || outlines[0] || null;
  }

  function loadRemembered() {
    try {
      const saved = JSON.parse(localStorage.getItem(OUTLINE_STORAGE_KEY) || "null");
      if (saved?.id && Date.now() - Number(saved.at || 0) < OUTLINE_REMEMBER_MS) return saved.id;
    } catch {
      // 무시
    }
    return null;
  }

  function remember(id) {
    try {
      localStorage.setItem(OUTLINE_STORAGE_KEY, JSON.stringify({ id, at: Date.now() }));
    } catch {
      // 무시
    }
  }

  async function fetchJson(url, options, fallback = "불러오지 못했습니다.") {
    const res = await fetch(url, options);
    let data = {};
    try {
      data = await res.json();
    } catch {
      // 무시
    }
    if (!res.ok) throw new Error(QS.apiError(data, fallback));
    return data;
  }

  async function loadOutlines() {
    try {
      const data = await fetchJson("/api/outlines", undefined, "목차를 불러오지 못했습니다.");
      const outlines = data.outlines || [];
      if (!outlines.length) {
        outlineSelect.innerHTML = `<option value="">저장된 목차 없음</option>`;
        return;
      }
      const fallback = pickDefaultOutline(outlines);
      const rememberedId = loadRemembered();
      const current = outlines.find((o) => o.id === (outlineSelect.value || rememberedId)) || fallback;
      const sorted = [...outlines].sort((a, b) => {
        const da = parseOutlineDate(a.date || a.title)?.getTime() || 0;
        const db = parseOutlineDate(b.date || b.title)?.getTime() || 0;
        return db - da;
      });
      outlineSelect.innerHTML = sorted.map((o) => `
        <option value="${QS.escapeHtml(o.id)}">${QS.escapeHtml(o.title || o.date || o.id)}</option>`).join("");
      outlineSelect.value = current.id;
    } catch (err) {
      outlineSelect.innerHTML = `<option value="">목차 불러오기 실패</option>`;
      notify(err.message, { type: "warning" });
    }
  }

  // ── 이번 주 예배 PPT·설교목차·예배준비폴더 열기 ──────────────────────
  // 경로는 서버가 정한다 — 화면은 종류(kind)와 고른 목차 id 만 보낸다.
  let deckLoadSeq = 0;

  function setDeck(btn, item) {
    const sub = btn.querySelector(".dash-deck-sub");  // 예배준비폴더만 작은 글씨가 있다 — 나머지는 툴팁
    const name = btn.dataset.name || btn.querySelector(".dash-deck-label")?.textContent || "";
    btn.classList.remove("is-missing", "is-stale");
    if (!item) {
      btn.disabled = true;
      btn.classList.add("is-missing");
      if (sub) sub.textContent = "확인 실패";
      btn.title = `${name}: 확인 실패`;
      return;
    }
    btn.disabled = !item.exists;
    if (!item.exists) {
      btn.classList.add("is-missing");
      if (sub) sub.textContent = "없음";
      btn.title = `${name}: ${item.note || "파일이 없습니다."}`;
      return;
    }
    if (item.note) btn.classList.add("is-stale");
    if (sub) sub.textContent = item.file_name;
    btn.title = `${item.file_name}\n${item.path}${item.note ? `\n${item.note}` : ""}`;
  }

  async function loadDecks() {
    const seq = ++deckLoadSeq;
    const id = outlineSelect?.value || "";
    try {
      const data = await fetchJson(`/api/dashboard/decks${id ? `?outline_id=${encodeURIComponent(id)}` : ""}`,
        undefined, "예배 PPT 파일을 확인하지 못했습니다.");
      if (seq !== deckLoadSeq) return;
      const byKind = Object.fromEntries((data.items || []).map((i) => [i.kind, i]));
      deckBtns.forEach((btn) => setDeck(btn, byKind[btn.dataset.deck]));
    } catch (err) {
      if (seq !== deckLoadSeq) return;
      deckBtns.forEach((btn) => {
        setDeck(btn, null);
        btn.title = err.message;
      });
      notify(err.message, { type: "warning" });
    }
  }

  deckBtns.forEach((btn) => btn.addEventListener("click", async () => {
    if (btn.disabled) return;
    btn.disabled = true;
    btn.classList.add("is-busy");
    const label = btn.dataset.name || btn.querySelector(".dash-deck-label")?.textContent || "파일";
    notify(`${label} 여는 중...`, { type: "info" });
    try {
      const data = await fetchJson("/api/dashboard/open-deck", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: btn.dataset.deck, outline_id: outlineSelect?.value || null }),
      }, `${label}을(를) 열지 못했습니다.`);
      notify(data.message || `${label}을(를) 열었습니다.`, { type: "success" });
    } catch (err) {
      notify(err.message, { type: "danger" });
    } finally {
      btn.classList.remove("is-busy");
      btn.disabled = false;
      loadDecks();
    }
  }));

  outlineSelect?.addEventListener("change", () => {
    remember(outlineSelect.value);
    loadDecks();
  });

  document.getElementById("dash-outline-reload")?.addEventListener("click", async () => {
    await loadOutlines();
    await loadDecks();
    notify("목차와 예배 PPT 파일을 다시 확인했습니다.", { type: "info" });
  });

  // ── 바로가기 — 고르면 서버가 기본 브라우저(로그인된 프로필)로 연다 ─────────
  const linksSelect = document.getElementById("dash-links");

  async function loadLinks() {
    if (!linksSelect) return;
    try {
      const links = await fetchJson("/api/dashboard/links", undefined, "바로가기 목록을 불러오지 못했습니다.");
      linksSelect.innerHTML = `<option value="" hidden>바로가기</option>`
        + links.map((l) => `<option value="${QS.escapeHtml(l.key)}" data-url="${QS.escapeHtml(l.url)}">${QS.escapeHtml(l.label)}</option>`).join("");
    } catch (err) {
      notify(err.message, { type: "warning" });
    }
  }

  linksSelect?.addEventListener("change", async () => {
    const opt = linksSelect.selectedOptions[0];
    const key = linksSelect.value;
    linksSelect.value = "";
    if (!key) return;
    const label = opt?.textContent.trim() || "바로가기";
    try {
      const data = await fetchJson("/api/dashboard/open-link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key }),
      }, `${label}을(를) 열지 못했습니다.`);
      notify(data.message || `${label}을(를) 열었습니다.`, { type: "success" });
    } catch (err) {
      // 서버로 못 열면 이 창에서라도 새 창으로
      if (opt?.dataset.url) window.open(opt.dataset.url, "_blank", "noopener");
      notify(err.message, { type: "danger" });
    }
  });

  // ── 버튼 모음(찬양 PPT·찬양 순서·광고 PPT·디자인) + 음악줄 YouTube Music ─────
  // 경로는 서버가 정한다(설정 > 경로 관리 '대시보드 바로가기') — 화면은 key 만 보낸다.
  const shortcutBtns = document.querySelectorAll("[data-shortcut]");

  async function loadShortcuts() {
    try {
      const items = await fetchJson("/api/dashboard/shortcuts", undefined, "버튼 모음 경로를 확인하지 못했습니다.");
      const byKey = Object.fromEntries(items.map((i) => [i.key, i]));
      shortcutBtns.forEach((btn) => {
        const item = byKey[btn.dataset.shortcut];
        if (!item) return;
        const verb = item.kind === "dir" ? "탐색기로 엽니다" : "실행합니다";
        btn.classList.toggle("is-missing", !item.exists);
        btn.title = item.exists ? `${item.label} ${verb}\n${item.path}` : `${item.label}: 경로가 없습니다\n${item.path}`;
      });
    } catch (err) {
      notify(err.message, { type: "warning" });
    }
  }

  shortcutBtns.forEach((btn) => btn.addEventListener("click", async () => {
    if (btn.classList.contains("is-busy")) return;
    btn.classList.add("is-busy");
    try {
      const data = await fetchJson("/api/dashboard/open-shortcut", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: btn.dataset.shortcut }),
      }, "열지 못했습니다.");
      notify(data.message || "열었습니다.", { type: "success" });
    } catch (err) {
      notify(err.message, { type: "danger" });
    } finally {
      btn.classList.remove("is-busy");
    }
  }));

  // ── 메모 (서버 app/data/dashboard-memo.txt 에 자동 저장) ──────────────
  const memoEl = document.getElementById("dash-memo");
  const memoStateEl = document.getElementById("dash-memo-state");
  let memoSaved = "";
  let memoTimer = null;
  let memoSaving = null;

  let memoStateTimer = null;

  /** 저장 상태 글씨 — "저장됨"은 잠깐 보였다가 사라진다(마지막 줄 글자를 가리지 않게) */
  function setMemoState(text, cls = "") {
    if (!memoStateEl) return;
    clearTimeout(memoStateTimer);
    memoStateEl.textContent = text;
    memoStateEl.className = `dash-memo-state${cls ? ` ${cls}` : ""}`;
    if (cls === "is-saved") memoStateTimer = setTimeout(() => setMemoState(""), 1500);
  }

  async function saveMemo() {
    clearTimeout(memoTimer);
    memoTimer = null;
    if (!memoEl || memoEl.readOnly) return;
    const text = memoEl.value;
    if (text === memoSaved) {
      if (!memoSaving) setMemoState("저장됨", "is-saved");
      return;
    }
    if (memoSaving) await memoSaving;  // 앞 저장이 끝난 뒤 최신 글로 다시
    if (memoEl.value !== text) return;   // 그 사이 더 입력했으면 다음 예약이 저장한다
    setMemoState("저장 중...");
    memoSaving = fetchJson("/api/dashboard/memo", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    }, "메모를 저장하지 못했습니다.")
      .then(() => {
        memoSaved = text;
        setMemoState(memoEl.value === text ? "저장됨" : "저장 중...", memoEl.value === text ? "is-saved" : "");
      })
      .catch((err) => {
        setMemoState("저장 실패", "is-error");
        memoStateEl.title = err.message;
        notify(err.message, { type: "danger" });
      })
      .finally(() => { memoSaving = null; });
    await memoSaving;
  }

  async function loadMemo() {
    if (!memoEl) return;
    memoEl.readOnly = true;
    setMemoState("불러오는 중...");
    try {
      const data = await fetchJson("/api/dashboard/memo", undefined, "메모를 불러오지 못했습니다.");
      memoEl.value = data.text || "";
      memoSaved = data.saved ? memoEl.value : null;  // 저장 전 기본 문구는 처음 고칠 때 저장
      memoEl.readOnly = false;
      setMemoState("");
    } catch (err) {
      setMemoState("불러오기 실패", "is-error");
      memoStateEl.title = err.message;
      notify(err.message, { type: "warning" });
    }
  }

  memoEl?.addEventListener("input", () => {
    setMemoState("입력 중...");
    clearTimeout(memoTimer);
    memoTimer = setTimeout(saveMemo, MEMO_SAVE_DELAY_MS);
  });
  memoEl?.addEventListener("blur", () => {
    if (memoTimer || (memoSaved !== null && memoEl.value !== memoSaved)) saveMemo();
  });
  window.addEventListener("beforeunload", () => {
    if (!memoEl || memoEl.readOnly || memoEl.value === memoSaved || memoSaved === null && !memoTimer) return;
    // 창을 닫는 순간 — 대기 중인 입력을 keepalive 로 보낸다
    fetch("/api/dashboard/memo", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: memoEl.value }),
      keepalive: true,
    });
  });

  loadOutlines().then(loadDecks);
  loadLinks();
  loadShortcuts();
  loadMemo();
  document.getElementById("dash-hymn-num")?.focus();
})();
