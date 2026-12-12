/** 전역 알림 — Bootstrap Toast (jQuery/toastr 불필요) */

const TOAST_DURATION_MS = 3200;
/* 색은 CSS 변수(--toast-*)에서 — 관리 화면은 테마(admin.css)를 따르고,
   변수가 없는 대시보드는 뒤의 다크 기본값을 쓴다. */
const TOAST_BG = {
  success: "var(--toast-success, #10A37F)",
  danger: "var(--toast-danger, #E05252)",
  error: "var(--toast-danger, #E05252)",
  warning: "var(--toast-warning, #3A3F4B)",
  info: "var(--toast-info, #252932)",
};

let lastToastKey = "";
let lastToastAt = 0;

function ensureToastContainer() {
  let container = document.getElementById("toast-container");
  if (container) return container;

  container = document.createElement("div");
  container.id = "toast-container";
  container.className = "app-toast-container";
  container.setAttribute("aria-live", "polite");
  container.setAttribute("aria-atomic", "true");
  document.body.appendChild(container);
  return container;
}

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * @param {string} message
 * @param {"success"|"danger"|"error"|"warning"|"info"} [variant]
 * @param {number} [duration]
 */
function showToast(message, variant = "info", duration = TOAST_DURATION_MS) {
  const text = String(message ?? "").trim();
  if (!text) return;

  const key = `${variant}:${text}`;
  const now = Date.now();
  if (key === lastToastKey && now - lastToastAt < 400) return;
  lastToastKey = key;
  lastToastAt = now;

  const type = variant === "error" ? "danger" : variant;
  const bg = TOAST_BG[type] || TOAST_BG.info;
  const container = ensureToastContainer();

  const toastEl = document.createElement("div");
  toastEl.className = "app-toast";
  toastEl.setAttribute("role", "alert");
  toastEl.style.background = bg;
  toastEl.innerHTML = `
    <span class="app-toast-body">${escapeHtml(text)}</span>
    <button type="button" class="app-toast-close" aria-label="닫기">&times;</button>`;

  const remove = () => {
    toastEl.classList.add("is-hiding");
    window.setTimeout(() => toastEl.remove(), 180);
  };

  toastEl.querySelector(".app-toast-close")?.addEventListener("click", remove);
  container.appendChild(toastEl);

  requestAnimationFrame(() => toastEl.classList.add("is-show"));
  window.setTimeout(remove, duration);
}

/**
 * @param {string} message
 * @param {{ type?: string, error?: boolean }} [options]
 */
function notify(message, options = {}) {
  const text = String(message ?? "").trim();
  if (!text) return;
  let type = options.type;
  if (!type) type = options.error ? "danger" : "info";
  showToast(text, type);
}

function patchGlobalAlert() {
  const nativeAlert = window.alert.bind(window);
  window.alert = (message) => {
    const text = String(message ?? "").trim();
    if (!text) return;
    showToast(text, "info");
  };
  window.__nativeAlert = nativeAlert;
}

patchGlobalAlert();

window.showToast = showToast;
window.notify = notify;
