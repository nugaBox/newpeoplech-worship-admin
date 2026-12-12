/** 관리자 공통 UI (테마, 사이드바, 모달) — 기본 라이트, 다크 전환 가능 */

const themeBtn = document.getElementById("themeToggle");
const themeIcon = document.getElementById("themeIcon");

/** 테마 적용 — 기본 라이트, 다크는 localStorage "admin-theme" 에 기억 */
function setTheme(t, save = true) {
  const theme = t === "dark" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", theme);
  document.documentElement.setAttribute("data-bs-theme", theme);
  if (themeIcon) themeIcon.className = theme === "dark" ? "fa-solid fa-sun" : "fa-solid fa-moon";
  if (!save) return;
  try {
    if (theme === "dark") localStorage.setItem("admin-theme", "dark");
    else localStorage.removeItem("admin-theme");
  } catch (e) {}
}

themeBtn?.addEventListener("click", () => {
  const cur = document.documentElement.getAttribute("data-theme") || "light";
  setTheme(cur === "dark" ? "light" : "dark");
});
setTheme(document.documentElement.getAttribute("data-theme"), false);
window.setAdminTheme = setTheme;

document.getElementById("btnRefresh")?.addEventListener("click", () => {
  location.reload();
});
const sb = document.getElementById("sidebar");
const sc = document.getElementById("scrim");
const appEl = document.getElementById("adminApp");
const sideToggle = document.getElementById("sideToggle");

sideToggle?.addEventListener("click", () => {
  if (window.matchMedia("(max-width: 768px)").matches) {
    sb?.classList.add("open");
    sc?.classList.add("show");
  } else {
    appEl?.classList.toggle("collapsed");
  }
});
sc?.addEventListener("click", () => {
  sb?.classList.remove("open");
  sc?.classList.remove("show");
});

(function () {
  const curPath = location.pathname.replace(/\/$/, "") || "/";
  document.querySelectorAll(".sidebar .nav-item").forEach((a) => {
    const href = a.getAttribute("href")?.replace(/\/$/, "") || "/";
    if (href === curPath) a.classList.add("active");
  });
})();

function switchSettingsPane(modalRoot, paneId) {
  if (!modalRoot || !paneId) return;
  modalRoot.querySelectorAll(".ms-item").forEach((i) => {
    i.classList.toggle("active", i.dataset.ms === paneId);
  });
  modalRoot.querySelectorAll(".ms-pane").forEach((p) => {
    p.style.display = p.dataset.pane === paneId ? "" : "none";
  });
  if (paneId === "profile" && typeof loadModalProfile === "function") {
    loadModalProfile();
  }
  if (paneId === "logs" && typeof startLogStream === "function") {
    startLogStream();
  }
}

function openModal(id, pane) {
  const el = document.getElementById("modal-" + id);
  if (el) {
    el.classList.add("show");
    document.body.style.overflow = "hidden";
    if (pane && id === "settings") {
      switchSettingsPane(el.querySelector(".modal-settings"), pane);
    }
    if (id === "settings" && typeof loadSettingsModal === "function") {
      loadSettingsModal(pane === "profile");
    }
    if (id === "system" && typeof loadSystemModal === "function") {
      loadSystemModal();
    }
  }
}
function closeModal(el) {
  if (el.id === "modal-system" && typeof stopSystemLogStream === "function") {
    stopSystemLogStream();
  }
  el.classList.remove("show");
  if (!document.querySelector(".modal-bd.show")) document.body.style.overflow = "";
}

document.addEventListener("click", (e) => {
  const trigger = e.target.closest("[data-open-modal]");
  if (trigger) {
    openModal(trigger.dataset.openModal, trigger.dataset.ms || null);
    e.preventDefault();
    return;
  }
  if (e.target.closest("[data-close-modal]")) {
    const m = e.target.closest(".modal-bd");
    if (m) closeModal(m);
    return;
  }
  if (e.target.classList.contains("modal-bd")) closeModal(e.target);
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.querySelectorAll(".modal-bd.show").forEach(closeModal);
});

document.querySelectorAll(".modal-settings .ms-item").forEach((item) => {
  item.addEventListener("click", () => {
    const modalRoot = item.closest(".modal-settings");
    if (!modalRoot) return;
    switchSettingsPane(modalRoot, item.dataset.ms);
  });
});
