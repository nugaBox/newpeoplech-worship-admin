/** 음악 목록 관리 팝업 (/dashboard/music) — 대시보드 '목록' 버튼이 연다.
 *  목록 = 예배 준비 음악 폴더. 파일 추가·유튜브 받기·빼기·순서 바꾸기를 하고,
 *  바뀔 때마다 BroadcastChannel("dashboard-music")로 대시보드에 알려 목록을 다시 읽게 한다. */

(function () {
  const $ = (id) => document.getElementById(id);
  const listEl = $("mm-list");
  const countEl = $("mm-count");
  const folderEl = $("mm-folder");
  const footEl = $("mm-foot");
  const saveStateEl = $("mm-save-state");
  const progressEl = $("mm-progress");
  const progressText = $("mm-progress-text");
  const ytToggle = $("mm-yt-toggle");
  const ytForm = $("mm-yt-form");
  const ytUrl = $("mm-yt-url");
  const ytBtn = $("mm-yt-btn");
  const fileBtn = $("mm-file-btn");
  const fileInput = $("mm-file");
  const dropEl = $("mm-drop");
  const msgEl = $("mm-msg");

  const channel = "BroadcastChannel" in window ? new BroadcastChannel("dashboard-music") : null;
  const ORDER_SAVE_DELAY_MS = 400;

  let tracks = [];
  let newIds = new Set();
  let orderTimer = null;
  let busy = 0;
  let ytLoading = false;          // 유튜브 받는 중 — 목록 맨 아래 스켈레톤 줄
  const durations = new Map();    // 곡 id → 길이(초). 오디오 메타데이터로 읽어 둔다

  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const timeText = (sec) => {
    if (!Number.isFinite(sec) || sec <= 0) return "";
    const s = Math.round(sec);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = String(s % 60).padStart(2, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${r}` : `${m}:${r}`;
  };
  const ext = (name) => (String(name).match(/\.([A-Za-z0-9]+)$/)?.[1] || "").toUpperCase();

  // ── 알림 (대시보드와 같은 박스) ──
  let msgTimer = null;
  function notify(text, type = "success") {
    const icon = { success: "fa-circle-check", info: "fa-circle-info", warning: "fa-triangle-exclamation",
      danger: "fa-circle-exclamation" }[type] || "fa-circle-info";
    msgEl.innerHTML = `<i class="fa-solid ${icon}" aria-hidden="true"></i><span class="dash-msg-text">${esc(text)}</span>`;
    msgEl.className = `dash-msg is-${type}`;
    msgEl.title = text;
    msgEl.hidden = false;
    requestAnimationFrame(() => msgEl.classList.add("is-show"));
    clearTimeout(msgTimer);
    msgTimer = setTimeout(hideMsg, type === "danger" || type === "warning" ? 7000 : 3000);
  }
  function hideMsg() {
    msgEl.classList.remove("is-show");
    setTimeout(() => { if (!msgEl.classList.contains("is-show")) msgEl.hidden = true; }, 200);
  }
  msgEl.addEventListener("click", hideMsg);

  function tellDashboard(extra = {}) {
    channel?.postMessage({ type: "changed", ...extra });
  }

  function setBusy(on, text = "") {
    busy += on ? 1 : -1;
    progressEl.hidden = busy <= 0;
    if (text) progressText.textContent = text;
    ytBtn.disabled = busy > 0 || ytLoading;
    fileBtn.disabled = busy > 0;
  }

  async function api(url, options, fallback) {
    const res = await fetch(url, options);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const d = data.detail;
      throw new Error(typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).join(", ") : fallback);
    }
    return data;
  }

  // ── 목록 ──
  function render() {
    countEl.textContent = `${tracks.length}곡`;
    const skeleton = ytLoading ? `
      <li class="mm-row mm-skeleton" aria-label="유튜브에서 받는 중">
        <span class="mm-handle" aria-hidden="true"></span>
        <span class="mm-num">${tracks.length + 1}</span>
        <span class="mm-title"><span class="mm-sk mm-sk-main"></span><span class="mm-sk mm-sk-sub"></span></span>
      </li>` : "";
    if (!tracks.length) {
      listEl.innerHTML = skeleton || `<li class="mm-empty">음악이 없습니다. 위에서 파일이나 유튜브로 추가하세요.</li>`;
      return;
    }
    listEl.innerHTML = tracks.map((t, i) => `
      <li class="mm-row${newIds.has(t.id) ? " is-new" : ""}" data-id="${esc(t.id)}">
        <span class="mm-handle" title="끌어서 순서 바꾸기" aria-hidden="true"><i class="fa-solid fa-grip-vertical"></i></span>
        <span class="mm-num">${i + 1}</span>
        <span class="mm-title" title="${esc(t.file_name || t.title)}">
          <span class="mm-title-main">${esc(t.title)}</span>
          <span class="mm-title-sub">${ext(t.file_name)}<span class="mm-time" data-time="${esc(t.id)}">${durText(t)}</span></span>
        </span>
        <span class="mm-row-btns">
          <button type="button" class="mm-icon-btn mm-remove" title="목록에서 빼기" aria-label="목록에서 빼기"><i class="fa-solid fa-trash-can"></i></button>
        </span>
      </li>`).join("") + skeleton;
    readDurations();
  }

  // ── 곡 길이: 서버가 주면 그대로, 아니면 오디오 메타데이터(파일 앞부분)만 읽는다. 동시에 3개까지 ──
  function durText(t) {
    const sec = durations.get(t.id) ?? t.duration;
    const s = timeText(sec);
    return s ? ` · ${s}` : "";
  }
  const durQueue = [];
  const durPending = new Set();
  let durActive = 0;
  function readDurations() {
    tracks.forEach((t) => {
      if (t.duration) durations.set(t.id, t.duration);
      if (!durations.has(t.id) && !durPending.has(t.id)) { durPending.add(t.id); durQueue.push(t.id); }
    });
    pumpDurations();
  }
  function pumpDurations() {
    while (durActive < 3 && durQueue.length) {
      const id = durQueue.shift();
      durActive += 1;
      const a = new Audio();
      a.preload = "metadata";
      let finished = false;
      const done = (sec) => {
        if (finished) return;
        finished = true;
        a.removeAttribute("src");
        a.load();
        durActive -= 1;
        durPending.delete(id);
        durations.set(id, Number.isFinite(sec) ? sec : 0);
        const el = listEl.querySelector(`[data-time="${CSS.escape(id)}"]`);
        if (el) { const s = timeText(sec); el.textContent = s ? ` · ${s}` : ""; }
        pumpDurations();
      };
      a.addEventListener("loadedmetadata", () => done(a.duration));
      a.addEventListener("error", () => done(NaN));
      setTimeout(() => done(NaN), 15000);
      a.src = `/api/music/file/${encodeURIComponent(id)}`;
    }
  }

  async function load() {
    try {
      const data = await api("/api/music/tracks", undefined, "음악 목록을 불러오지 못했습니다.");
      tracks = data.tracks || [];
      folderEl.textContent = data.folder;
      folderEl.title = data.folder;
      if (data.removed_folder) footEl.title = data.removed_folder;
      if (!data.youtube_ready) {
        ytToggle.disabled = true;
        ytToggle.title = "유튜브 받기: yt-dlp 설치 필요";
      }
      render();
    } catch (err) {
      listEl.innerHTML = `<li class="mm-empty">${esc(err.message)}</li>`;
      notify(err.message, "danger");
    }
  }

  // ── 순서 ──
  function setSaveState(text, cls = "") {
    saveStateEl.textContent = text;
    saveStateEl.className = `mm-save-state${cls ? ` ${cls}` : ""}`;
  }

  function scheduleOrderSave() {
    setSaveState("순서 저장 중...");
    clearTimeout(orderTimer);
    orderTimer = setTimeout(saveOrder, ORDER_SAVE_DELAY_MS);
  }

  async function saveOrder() {
    orderTimer = null;
    try {
      const data = await api("/api/music/order", {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids: tracks.map((t) => t.id) }),
      }, "순서를 저장하지 못했습니다.");
      tracks = data.tracks || tracks;
      render();
      setSaveState("순서 저장됨", "is-saved");
      setTimeout(() => { if (!orderTimer) setSaveState(""); }, 1500);
      tellDashboard();
    } catch (err) {
      setSaveState("저장 실패", "is-error");
      notify(err.message, "danger");
      await load();
    }
  }

  function moveTrack(from, to) {
    if (from === to || from < 0 || to < 0 || from >= tracks.length || to >= tracks.length) return;
    const [t] = tracks.splice(from, 1);
    tracks.splice(to, 0, t);
    render();
    scheduleOrderSave();
  }

  // ── 빼기 (두 번 눌러 확인) ──
  async function removeTrack(btn, id) {
    if (!btn.classList.contains("is-confirm")) {
      listEl.querySelectorAll(".mm-remove.is-confirm").forEach((b) => resetRemove(b));
      btn.classList.add("is-confirm");
      btn.innerHTML = "빼기";
      btn.title = "한 번 더 누르면 목록에서 뺍니다";
      btn._timer = setTimeout(() => resetRemove(btn), 3000);
      return;
    }
    clearTimeout(btn._timer);
    btn.disabled = true;
    const t = tracks.find((x) => x.id === id);
    try {
      await api(`/api/music/tracks/${encodeURIComponent(id)}`, { method: "DELETE" }, "목록에서 빼지 못했습니다.");
      tracks = tracks.filter((x) => x.id !== id);
      render();
      notify(`목록에서 뺐습니다: ${t?.title || ""} ('_목록에서 뺀 곡' 폴더로 옮김)`);
      tellDashboard({ removedId: id });
    } catch (err) {
      notify(err.message, "danger");
      await load();
    }
  }

  function resetRemove(btn) {
    clearTimeout(btn._timer);
    btn.classList.remove("is-confirm");
    btn.innerHTML = '<i class="fa-solid fa-trash-can"></i>';
    btn.title = "목록에서 빼기";
  }

  listEl.addEventListener("click", (e) => {
    const row = e.target.closest(".mm-row");
    if (!row) return;
    const rm = e.target.closest(".mm-remove");
    if (rm) removeTrack(rm, row.dataset.id);
  });

  // ── 끌어서 순서 바꾸기 (손잡이를 잡았을 때만) ──
  let dragId = null;
  listEl.addEventListener("mousedown", (e) => {
    const row = e.target.closest(".mm-row");
    if (row && e.target.closest(".mm-handle")) row.draggable = true;
  });
  listEl.addEventListener("dragstart", (e) => {
    const row = e.target.closest(".mm-row");
    if (!row?.draggable) return;
    dragId = row.dataset.id;
    row.classList.add("is-dragging");
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", dragId);
  });
  function clearDropMarks() {
    listEl.querySelectorAll(".is-drop-before, .is-drop-after").forEach((el) => el.classList.remove("is-drop-before", "is-drop-after"));
  }
  listEl.addEventListener("dragover", (e) => {
    if (!dragId) return;
    const row = e.target.closest(".mm-row:not(.mm-skeleton)");
    if (!row) return;
    e.preventDefault();
    clearDropMarks();
    const r = row.getBoundingClientRect();
    row.classList.add(e.clientY < r.top + r.height / 2 ? "is-drop-before" : "is-drop-after");
  });
  listEl.addEventListener("drop", (e) => {
    if (!dragId) return;
    e.preventDefault();
    e.stopPropagation();
    const row = e.target.closest(".mm-row:not(.mm-skeleton)");
    const from = tracks.findIndex((t) => t.id === dragId);
    if (row && from >= 0) {
      let to = tracks.findIndex((t) => t.id === row.dataset.id);
      const after = row.classList.contains("is-drop-after");
      if (after) to += 1;
      if (from < to) to -= 1;
      moveTrack(from, to);
    }
    clearDropMarks();
  });
  listEl.addEventListener("dragend", () => {
    listEl.querySelectorAll(".mm-row").forEach((r) => { r.draggable = false; r.classList.remove("is-dragging"); });
    clearDropMarks();
    dragId = null;
  });

  // ── 유튜브: 버튼을 누르면 주소 입력이 열린다 ──
  function setYtOpen(open) {
    ytForm.hidden = !open;
    ytToggle.setAttribute("aria-expanded", String(open));
    ytToggle.classList.toggle("is-on", open);
    if (open) ytUrl.focus();
  }
  ytToggle.addEventListener("click", () => setYtOpen(ytForm.hidden));
  ytUrl.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !ytLoading) { ytUrl.value = ""; setYtOpen(false); }
  });

  ytForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const url = ytUrl.value.trim();
    if (!url) {
      notify("유튜브 주소를 붙여넣으세요.", "warning");
      ytUrl.focus();
      return;
    }
    // 받는 동안 목록 맨 아래에 스켈레톤 줄을 둔다(곡 길이에 따라 수십 초)
    ytLoading = true;
    ytBtn.disabled = true;
    ytUrl.disabled = true;
    render();
    listEl.querySelector(".mm-skeleton")?.scrollIntoView({ block: "nearest" });
    try {
      const t = await api("/api/music/youtube", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }),
      }, "유튜브에서 받지 못했습니다.");
      ytUrl.value = "";
      if (t.duration) durations.set(t.id, t.duration);
      ytLoading = false;
      newIds = new Set([t.id]);
      await load();
      setYtOpen(false);
      listEl.querySelector(".mm-row.is-new")?.scrollIntoView({ block: "nearest" });
      notify(`추가했습니다: ${t.file_name}`);
      tellDashboard({ addedId: t.id });
    } catch (err) {
      notify(err.message, "danger");
    } finally {
      ytLoading = false;
      ytUrl.disabled = false;
      ytBtn.disabled = busy > 0;
      render();
    }
  });

  // ── 파일 추가 (고르기·끌어다 놓기) ──
  function upload(files) {
    files = Array.from(files || []);
    if (!files.length) return;
    const form = new FormData();
    files.forEach((f) => form.append("files", f, f.name));
    setBusy(true, `파일 ${files.length}개 올리는 중...`);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/music/upload");
    xhr.upload.addEventListener("progress", (e) => {
      if (e.lengthComputable) progressText.textContent = `파일 ${files.length}개 올리는 중... ${Math.round((e.loaded / e.total) * 100)}%`;
    });
    xhr.addEventListener("load", async () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || "{}"); } catch { /* 무시 */ }
      setBusy(false);
      if (xhr.status < 200 || xhr.status >= 300) {
        notify(typeof data.detail === "string" ? data.detail : "파일을 추가하지 못했습니다.", "danger");
        return;
      }
      newIds = new Set((data.added || []).map((t) => t.id));
      await load();
      listEl.querySelector(".mm-row.is-new")?.scrollIntoView({ block: "nearest" });
      if (data.errors?.length) notify(`${data.added.length}개 추가, ${data.errors.length}개 실패: ${data.errors.join(" / ")}`, "warning");
      else notify(`${data.added.length}개 추가했습니다.`);
      tellDashboard({ addedId: data.added?.[0]?.id });
    });
    xhr.addEventListener("error", () => {
      setBusy(false);
      notify("파일을 올리지 못했습니다(서버 연결 끊김).", "danger");
    });
    xhr.send(form);
  }

  fileBtn.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    upload(fileInput.files);
    fileInput.value = "";
  });

  let dragDepth = 0;
  const hasFiles = (e) => Array.from(e.dataTransfer?.types || []).includes("Files");
  window.addEventListener("dragenter", (e) => {
    if (!hasFiles(e)) return;
    dragDepth += 1;
    dropEl.hidden = false;
  });
  window.addEventListener("dragleave", (e) => {
    if (!hasFiles(e)) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) dropEl.hidden = true;
  });
  window.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
  window.addEventListener("drop", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragDepth = 0;
    dropEl.hidden = true;
    upload(e.dataTransfer.files);
  });

  $("mm-reload").addEventListener("click", async () => {
    newIds = new Set();
    await load();
    tellDashboard();
    notify("음악 폴더를 다시 읽었습니다.", "info");
  });

  load();
})();
