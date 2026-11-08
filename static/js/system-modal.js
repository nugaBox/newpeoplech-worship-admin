/** 시스템 모달 — 서버·실행모드·로그·바로가기 */

let logEventSource = null;
let logPaused = false;
let logLines = [];
const LOG_MAX_LINES = 500;
let deferredPwaPrompt = null;

function setSystemStatus(id, msg, isError = false) {
  const el = document.getElementById(id);
  const persistent = id === "sys-log-stream-status" || id === "modal-server-status";
  if (msg && !persistent) {
    notify(msg, { type: isError ? "danger" : "success" });
  }
  if (!el) return;
  if (persistent) {
    el.textContent = msg;
    el.style.color = isError ? "var(--danger)" : "var(--muted)";
  } else {
    el.textContent = "";
  }
}

function apiErrorMessage(data, fallback) {
  if (Array.isArray(data.detail)) {
    return data.detail.map((d) => d.msg).join(", ");
  }
  return data.detail || fallback;
}

async function loadSystemModal() {
  await Promise.all([
    loadModalServer(),
    loadModalRuntime(),
    loadBatShortcuts(),
    updatePwaInstallUi(),
  ]);
}

function formatModalUptime(seconds) {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  if (m > 0) return `${m}분 ${s}초`;
  return `${s}초`;
}

async function loadModalServer() {
  const statusEl = document.getElementById("modal-server-status");
  const dotEl = document.getElementById("modal-server-dot");
  const modeEl = document.getElementById("modal-server-mode");
  if (!statusEl) return;
  try {
    const data = await fetch("/api/server/status").then((r) => r.json());
    const uptime = formatModalUptime(data.uptime_seconds);
    statusEl.innerHTML = `
      <strong>${data.mode_label}</strong> · ${data.url}<br>
      가동 ${uptime} · PID ${data.pid}`;
    if (dotEl) {
      dotEl.className = "server-dot online";
      dotEl.title = `실행 중 (${data.mode_label})`;
    }
    if (modeEl) modeEl.textContent = data.mode_label;
  } catch {
    statusEl.textContent = "서버에 연결할 수 없습니다.";
    if (dotEl) {
      dotEl.className = "server-dot offline";
      dotEl.title = "연결 끊김";
    }
    if (modeEl) modeEl.textContent = "연결 끊김";
  }
}

async function loadModalRuntime() {
  const res = await fetch("/api/settings/runtime");
  const data = await res.json();
  const modeEl = document.getElementById("modal-run-mode");
  const hostEl = document.getElementById("modal-host");
  const portEl = document.getElementById("modal-port");
  if (modeEl) modeEl.value = data.run_mode;
  if (hostEl) hostEl.value = data.host;
  if (portEl) portEl.value = data.port;
}

function logLevelClass(level) {
  const lv = String(level || "").toUpperCase();
  if (lv === "ERROR" || lv === "CRITICAL") return "log-level-error";
  if (lv === "WARNING") return "log-level-warn";
  if (lv === "DEBUG") return "log-level-debug";
  return "log-level-info";
}

function formatLogLine(entry) {
  const ts = entry.ts ? entry.ts.replace("T", " ").replace("+00:00", "") : "";
  const level = entry.level || "INFO";
  const msg = entry.message || "";
  return `<span class="log-ts">${ts}</span> <span class="${logLevelClass(level)}">[${level}]</span> ${escapeHtml(msg)}`;
}

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function renderLogViewer() {
  const viewer = document.getElementById("sys-log-viewer");
  if (!viewer) return;
  viewer.innerHTML = logLines.map(formatLogLine).join("\n");
  viewer.scrollTop = viewer.scrollHeight;
}

function appendLogEntry(entry) {
  if (logPaused) return;
  logLines.push(entry);
  if (logLines.length > LOG_MAX_LINES) {
    logLines = logLines.slice(-LOG_MAX_LINES);
  }
  renderLogViewer();
}

function stopLogStream() {
  if (logEventSource) {
    logEventSource.close();
    logEventSource = null;
  }
}

function startLogStream() {
  const logsPane = document.querySelector('#modal-system .ms-pane[data-pane="logs"]');
  if (!logsPane || logsPane.style.display === "none") return;
  if (logEventSource) return;

  fetch("/api/system/logs?limit=150")
    .then((r) => r.json())
    .then((data) => {
      if (!logLines.length && data.items?.length) {
        logLines = data.items;
        renderLogViewer();
      }
    })
    .catch(() => {});

  setSystemStatus("sys-log-stream-status", "연결 중...");
  logEventSource = new EventSource("/api/system/logs/stream");

  logEventSource.onopen = () => {
    setSystemStatus("sys-log-stream-status", "실시간 연결됨");
  };

  logEventSource.onmessage = (ev) => {
    if (!ev.data || ev.data.startsWith(":")) return;
    try {
      appendLogEntry(JSON.parse(ev.data));
    } catch {
      /* ignore malformed */
    }
  };

  logEventSource.onerror = () => {
    setSystemStatus("sys-log-stream-status", "연결 끊김 — 재연결 시도 중...", true);
    stopLogStream();
    setTimeout(() => {
      const pane = document.querySelector('#modal-system .ms-pane[data-pane="logs"]');
      if (pane && pane.style.display !== "none" && document.getElementById("modal-system")?.classList.contains("show")) {
        startLogStream();
      }
    }, 3000);
  };
}

async function loadBatShortcuts() {
  const listEl = document.getElementById("sys-bat-shortcuts-list");
  if (!listEl) return;
  listEl.innerHTML = '<p class="small text-muted">불러오는 중...</p>';
  try {
    const data = await fetch("/api/system/bat-scripts").then((r) => r.json());
    if (!data.items?.length) {
      listEl.innerHTML = '<p class="small text-muted">사용 가능한 배치 스크립트가 없습니다.</p>';
      return;
    }
    listEl.innerHTML = data.items.map((item) => `
      <div class="sys-bat-row">
        <div class="sys-bat-meta">
          <h6>${escapeHtml(item.label)}</h6>
          <p>${escapeHtml(item.description || item.filename)}</p>
        </div>
        <button type="button" class="btn-dark-pill sys-bat-shortcut-btn" data-bat-id="${escapeAttr(item.id)}">
          <i class="fa-solid fa-arrow-up-right-from-square me-1"></i>바로가기 만들기
        </button>
      </div>`).join("");

    listEl.querySelectorAll(".sys-bat-shortcut-btn").forEach((btn) => {
      btn.addEventListener("click", () => createBatShortcut(btn.dataset.batId, btn));
    });
  } catch (err) {
    listEl.innerHTML = `<p class="small text-danger">${escapeHtml(err.message)}</p>`;
  }
}

function escapeAttr(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;");
}

async function createBatShortcut(scriptId, btn) {
  if (!scriptId) return;
  btn.disabled = true;
  setSystemStatus("sys-bat-shortcuts-status", "바로가기 생성 중...");
  try {
    const res = await fetch(`/api/system/shortcuts/bat/${encodeURIComponent(scriptId)}`, {
      method: "POST",
    });
    const data = await res.json();
    if (!res.ok) throw new Error(apiErrorMessage(data, "바로가기 생성 실패"));
    setSystemStatus("sys-bat-shortcuts-status", data.message || "바탕화면에 바로가기를 만들었습니다.");
  } catch (err) {
    setSystemStatus("sys-bat-shortcuts-status", err.message, true);
  } finally {
    btn.disabled = false;
  }
}

function isPwaInstalled() {
  return window.matchMedia("(display-mode: standalone)").matches
    || window.navigator.standalone === true;
}

function updatePwaInstallUi() {
  const btn = document.getElementById("sys-btn-pwa-install");
  const statusEl = document.getElementById("sys-pwa-status");
  const hintEl = document.getElementById("sys-pwa-hint");
  if (!btn) return;

  if (isPwaInstalled()) {
    btn.disabled = true;
    if (statusEl) statusEl.textContent = "이미 웹앱으로 설치되어 있습니다.";
    if (hintEl) hintEl.style.display = "none";
    return;
  }

  if (deferredPwaPrompt) {
    btn.disabled = false;
    if (statusEl) statusEl.textContent = "설치 가능합니다.";
    if (hintEl) hintEl.style.display = "none";
    return;
  }

  btn.disabled = false;
  if (statusEl) statusEl.textContent = "";
  if (hintEl) {
    hintEl.style.display = "";
    hintEl.textContent =
      "설치 버튼이 비활성화되면 Chrome·Edge 주소창의 ⊕(앱 설치) 아이콘 또는 메뉴 ⋮ → 「웹앱으로 설치」를 사용하세요.";
  }
}

window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  deferredPwaPrompt = e;
  updatePwaInstallUi();
});

window.addEventListener("appinstalled", () => {
  deferredPwaPrompt = null;
  updatePwaInstallUi();
});

document.getElementById("modal-btn-refresh-server")?.addEventListener("click", () => {
  loadModalServer().then(() => setSystemStatus("modal-server-action", "새로고침했습니다."));
});

document.getElementById("modal-btn-restart-server")?.addEventListener("click", () => {
  restartServer({
    saveRuntimeFromModal: true,
    onStatus: (msg, isError) => setSystemStatus("modal-server-action", msg, isError),
  });
});

document.getElementById("modal-btn-stop-server")?.addEventListener("click", () => {
  stopServer({
    confirmMessage: "서버를 중지합니다. 다시 사용하려면 bin\\startup.bat 또는 바탕화면 바로가기를 실행하세요.",
    onStatus: (msg, isError) => setSystemStatus("modal-server-action", msg, isError),
  });
});

document.getElementById("modal-btn-save-runtime")?.addEventListener("click", async () => {
  const body = {
    run_mode: document.getElementById("modal-run-mode").value,
    host: document.getElementById("modal-host").value,
    port: Number(document.getElementById("modal-port").value),
    open_browser: false,
  };
  const res = await fetch("/api/settings/runtime", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) return setSystemStatus("modal-runtime-status", data.detail || "저장 실패", true);
  setSystemStatus("modal-runtime-status", `저장됨: ${data.mode_label} (포트 변경은 재시작 후 적용)`);
});

document.getElementById("sys-btn-log-pause")?.addEventListener("click", () => {
  logPaused = true;
  document.getElementById("sys-btn-log-pause").style.display = "none";
  document.getElementById("sys-btn-log-resume").style.display = "";
  setSystemStatus("sys-log-stream-status", "일시정지됨");
});

document.getElementById("sys-btn-log-resume")?.addEventListener("click", () => {
  logPaused = false;
  document.getElementById("sys-btn-log-pause").style.display = "";
  document.getElementById("sys-btn-log-resume").style.display = "none";
  renderLogViewer();
  setSystemStatus("sys-log-stream-status", "실시간 연결됨");
});

document.getElementById("sys-btn-log-clear")?.addEventListener("click", () => {
  logLines = [];
  renderLogViewer();
});

document.getElementById("sys-btn-pwa-install")?.addEventListener("click", async () => {
  if (isPwaInstalled()) {
    setSystemStatus("sys-pwa-status", "이미 웹앱으로 설치되어 있습니다.");
    return;
  }
  if (!deferredPwaPrompt) {
    setSystemStatus(
      "sys-pwa-status",
      "브라우저 메뉴에서 「웹앱으로 설치」 또는 주소창의 설치 아이콘을 사용해 주세요.",
      true,
    );
    return;
  }
  deferredPwaPrompt.prompt();
  const { outcome } = await deferredPwaPrompt.userChoice;
  deferredPwaPrompt = null;
  if (outcome === "accepted") {
    setSystemStatus("sys-pwa-status", "웹앱 설치를 완료했습니다.");
  } else {
    setSystemStatus("sys-pwa-status", "설치를 취소했습니다.");
  }
  updatePwaInstallUi();
});

window.loadModalServer = loadModalServer;
window.loadSystemModal = loadSystemModal;
window.stopSystemLogStream = stopLogStream;
window.startLogStream = startLogStream;
