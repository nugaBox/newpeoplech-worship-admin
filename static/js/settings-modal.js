/** 설정 모달 — 사용자·경로·즐겨찾기 */

let favoritesDraft = [];

function setModalStatus(id, msg, isError = false) {
  const el = document.getElementById(id);
  if (msg) notify(msg, { type: isError ? "danger" : "success" });
  if (el) el.textContent = "";
}

function apiErrorMessage(data, fallback) {
  if (Array.isArray(data.detail)) {
    return data.detail.map((d) => d.msg).join(", ");
  }
  return data.detail || fallback;
}

function updateSidebarProfile(data) {
  const nameEl = document.getElementById("side-user-name");
  if (nameEl && data.display_name) nameEl.textContent = data.display_name;

  const avatarEl = document.getElementById("side-user-avatar");
  if (!avatarEl) return;
  if (data.profile_url) {
    avatarEl.innerHTML = `<img src="${data.profile_url}" alt="" class="avatar-img">`;
  } else {
    avatarEl.innerHTML = '<i class="fa-solid fa-user" id="side-user-icon"></i>';
  }
}

function renderProfilePreview(profileUrl) {
  const preview = document.getElementById("settings-profile-preview");
  const removeBtn = document.getElementById("settings-btn-remove-profile");
  if (!preview) return;
  if (profileUrl) {
    preview.innerHTML = `<img src="${profileUrl}" alt="" class="profile-avatar-img">`;
    if (removeBtn) removeBtn.style.display = "";
  } else {
    preview.innerHTML = '<i class="fa-solid fa-user"></i>';
    if (removeBtn) removeBtn.style.display = "none";
  }
}

async function loadModalProfile() {
  try {
    const res = await fetch("/api/auth/me");
    const data = await res.json();
    if (!res.ok) throw new Error(apiErrorMessage(data, "프로필을 불러오지 못했습니다."));

    const usernameEl = document.getElementById("settings-profile-username");
    const nameInput = document.getElementById("settings-profile-display-name");
    if (usernameEl) usernameEl.textContent = data.username;
    if (nameInput) nameInput.value = data.display_name || "";

    renderProfilePreview(data.profile_url);
    setModalStatus("settings-profile-name-status", "");
    setModalStatus("settings-profile-image-status", "");
    setModalStatus("settings-profile-password-status", "");
    document.getElementById("settings-profile-password-form")?.reset();
  } catch (err) {
    setModalStatus("settings-profile-name-status", err.message, true);
  }
}

async function loadSettingsModal(profileOnly = false) {
  const tasks = [loadModalProfile()];
  if (!profileOnly) {
    tasks.push(loadModalPaths(), loadModalFavorites());
  }
  await Promise.all(tasks);
}

async function loadModalPaths() {
  const res = await fetch("/api/settings/paths");
  const data = await res.json();
  const el = document.getElementById("modal-paths-list");

  const groupOrder = ["document", "quick_start", "broadcast", "dashboard", "photo"];
  const groupTitles = {
    document: "문서·생성",
    quick_start: "빠른 시작",
    broadcast: "방송 (OBS·Snaz)",
    dashboard: "대시보드 바로가기",
    photo: "교회 사진",
  };

  el.innerHTML = groupOrder.map((groupId) => {
    const items = data.paths.filter((p) => (p.group || "document") === groupId);
    if (!items.length) return "";
    return `
      <div class="path-group">
        <div class="path-group-label">${groupTitles[groupId] || items[0].group_label}</div>
        ${items.map((p) => renderPathRow(p)).join("")}
      </div>`;
  }).join("");

  el.querySelectorAll(".path-browse-btn").forEach((btn) => {
    btn.addEventListener("click", () => browsePath(btn.dataset.key));
  });
  el.querySelectorAll(".path-save-btn").forEach((btn) => {
    btn.addEventListener("click", () => savePath(btn.dataset.key));
  });
}

function renderPathRow(p) {
  const hint = p.hint
    ? `<p class="path-setting-hint small text-muted mb-2">${p.hint}</p>`
    : "";
  return `
    <div class="path-setting-row" data-key="${p.key}"${p.optional ? ' data-optional="1"' : ""}>
      <div class="path-setting-meta">
        <h6><span class="path-status ${p.exists ? "ok" : "bad"}">${p.exists ? "✓" : "✗"}</span> ${p.label}</h6>
        ${hint}
        <div class="path-setting-field">
          <input type="text" class="form-control form-control-sm path-input" value="${escapeAttr(p.path)}">
          <button type="button" class="btn-ghost path-browse-btn" data-key="${p.key}">
            <i class="fa-solid fa-folder-open me-1"></i>${p.kind === "file" ? "파일 찾기" : "폴더 찾기"}
          </button>
          <button type="button" class="btn-dark-pill path-save-btn" data-key="${p.key}">저장</button>
        </div>
      </div>
    </div>`;
}

function escapeAttr(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;");
}

function updatePathRow(row, pathData) {
  if (!row) return;
  const status = row.querySelector(".path-status");
  const input = row.querySelector(".path-input");
  if (status) {
    status.textContent = pathData.exists ? "✓" : "✗";
    status.classList.toggle("ok", pathData.exists);
    status.classList.toggle("bad", !pathData.exists);
  }
  if (input) input.value = pathData.path;
}

async function browsePath(key) {
  setModalStatus("modal-paths-status", "폴더·파일 찾기 창을 여는 중...");
  try {
    const res = await fetch(`/api/settings/paths/${key}/browse`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "찾기 실패");
    updatePathRow(document.querySelector(`.path-setting-row[data-key="${key}"]`), data);
    setModalStatus("modal-paths-status", `저장됨: ${data.path}`);
  } catch (err) {
    setModalStatus("modal-paths-status", err.message, true);
  }
}

async function savePath(key) {
  const row = document.querySelector(`.path-setting-row[data-key="${key}"]`);
  const input = row?.querySelector(".path-input");
  if (!input) return;
  const path = input.value.trim();
  // 선택 항목(Snaz 등)은 비워서 저장하면 미설정으로 되돌린다
  if (!path && !row.dataset.optional) return setModalStatus("modal-paths-status", "경로를 입력하세요.", true);

  setModalStatus("modal-paths-status", "저장 중...");
  try {
    const res = await fetch(`/api/settings/paths/${key}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "저장 실패");
    updatePathRow(row, data);
    setModalStatus("modal-paths-status", data.path ? `저장됨: ${data.path}` : "미설정으로 되돌렸습니다.");
  } catch (err) {
    setModalStatus("modal-paths-status", err.message, true);
  }
}

function renderFavoritesEditor() {
  const el = document.getElementById("modal-favorites-editor");
  el.innerHTML = favoritesDraft.map((item, idx) => {
    const isHeading = item.type === "heading" || item.type === "separator";
    const type = item.type === "separator" ? "heading" : item.type;
    return `
    <div class="fav-edit-row" data-idx="${idx}">
      <select class="form-select form-select-sm fav-category">
        <option value="folder" ${item.category !== "file" ? "selected" : ""}>폴더 영역</option>
        <option value="file" ${item.category === "file" ? "selected" : ""}>파일 영역</option>
      </select>
      <select class="form-select form-select-sm fav-type">
        <option value="folder" ${type === "folder" ? "selected" : ""}>폴더</option>
        <option value="file" ${type === "file" ? "selected" : ""}>파일</option>
        <option value="heading" ${type === "heading" ? "selected" : ""}>소제목</option>
      </select>
      <input class="form-control form-control-sm fav-name" value="${item.name || ""}" placeholder="${isHeading ? "소제목 (예: 찬송가)" : "메뉴 이름"}">
      <input class="form-control form-control-sm fav-path" value="${item.path || ""}" placeholder="경로" ${isHeading ? "disabled" : ""}>
      <button type="button" class="icon-btn fav-del" title="삭제"><i class="fa-solid fa-xmark"></i></button>
    </div>`;
  }).join("");

  el.querySelectorAll(".fav-edit-row").forEach((row) => {
    const idx = Number(row.dataset.idx);
    row.querySelector(".fav-category").addEventListener("change", (e) => {
      favoritesDraft[idx].category = e.target.value;
    });
    row.querySelector(".fav-type").addEventListener("change", (e) => {
      favoritesDraft[idx].type = e.target.value;
      if (e.target.value === "heading") favoritesDraft[idx].path = "";
      renderFavoritesEditor();
    });
    row.querySelector(".fav-name").addEventListener("input", (e) => {
      favoritesDraft[idx].name = e.target.value;
    });
    row.querySelector(".fav-path").addEventListener("input", (e) => {
      favoritesDraft[idx].path = e.target.value;
    });
    row.querySelector(".fav-del").addEventListener("click", () => {
      favoritesDraft.splice(idx, 1);
      renderFavoritesEditor();
    });
  });
}

async function loadModalFavorites() {
  const res = await fetch("/api/favorites");
  const data = await res.json();
  favoritesDraft = data.items.map((i) => ({
    ...i,
    category: i.category || (i.type === "file" ? "file" : "folder"),
    type: i.type === "separator" ? "heading" : i.type,
  }));
  renderFavoritesEditor();
}

function addFavorite(type, category = "folder") {
  favoritesDraft.push({
    id: `new_${Date.now()}`,
    type,
    category,
    name: type === "heading" ? "" : "",
    path: "",
  });
  renderFavoritesEditor();
}

document.getElementById("modal-btn-add-folder")?.addEventListener("click", () => addFavorite("folder", "folder"));
document.getElementById("modal-btn-add-file")?.addEventListener("click", () => addFavorite("file", "file"));
document.getElementById("modal-btn-add-heading")?.addEventListener("click", () => addFavorite("heading", "folder"));

document.getElementById("modal-btn-save-favorites")?.addEventListener("click", async () => {
  const res = await fetch("/api/favorites", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items: favoritesDraft }),
  });
  if (!res.ok) return setModalStatus("modal-favorites-status", "저장 실패", true);
  setModalStatus("modal-favorites-status", "저장되었습니다. 홈 화면을 새로고침하면 반영됩니다.");
});

document.getElementById("settings-profile-name-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = document.getElementById("settings-btn-save-name");
  const display_name = document.getElementById("settings-profile-display-name")?.value.trim();
  if (!display_name) {
    return setModalStatus("settings-profile-name-status", "관리자명을 입력해 주세요.", true);
  }

  btn.disabled = true;
  setModalStatus("settings-profile-name-status", "저장 중...");
  try {
    const res = await fetch("/api/auth/profile", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ display_name }),
    });
    const data = await res.json();
    if (!res.ok) {
      return setModalStatus("settings-profile-name-status", apiErrorMessage(data, "저장에 실패했습니다."), true);
    }
    updateSidebarProfile(data);
    setModalStatus("settings-profile-name-status", "관리자명이 저장되었습니다.");
  } catch {
    setModalStatus("settings-profile-name-status", "서버에 연결할 수 없습니다.", true);
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("settings-btn-pick-profile")?.addEventListener("click", () => {
  document.getElementById("settings-profile-file")?.click();
});

document.getElementById("settings-profile-file")?.addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  e.target.value = "";
  if (!file) return;

  setModalStatus("settings-profile-image-status", "업로드 중...");
  const formData = new FormData();
  formData.append("file", file);
  try {
    const res = await fetch("/api/auth/profile/image", { method: "POST", body: formData });
    const data = await res.json();
    if (!res.ok) {
      return setModalStatus("settings-profile-image-status", apiErrorMessage(data, "업로드에 실패했습니다."), true);
    }
    renderProfilePreview(data.profile_url);
    updateSidebarProfile(data);
    setModalStatus("settings-profile-image-status", "프로필 사진이 저장되었습니다.");
  } catch {
    setModalStatus("settings-profile-image-status", "서버에 연결할 수 없습니다.", true);
  }
});

document.getElementById("settings-btn-remove-profile")?.addEventListener("click", async () => {
  if (!confirm("프로필 사진을 제거하시겠습니까?")) return;
  setModalStatus("settings-profile-image-status", "제거 중...");
  try {
    const res = await fetch("/api/auth/profile/image", { method: "DELETE" });
    const data = await res.json();
    if (!res.ok) {
      return setModalStatus("settings-profile-image-status", apiErrorMessage(data, "제거에 실패했습니다."), true);
    }
    renderProfilePreview(null);
    updateSidebarProfile(data);
    setModalStatus("settings-profile-image-status", "프로필 사진이 제거되었습니다.");
  } catch {
    setModalStatus("settings-profile-image-status", "서버에 연결할 수 없습니다.", true);
  }
});

document.getElementById("settings-profile-password-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = document.getElementById("settings-btn-change-password");
  const current_password = document.getElementById("settings-profile-current-pw").value;
  const new_password = document.getElementById("settings-profile-new-pw").value;
  const new_password_confirm = document.getElementById("settings-profile-new-pw-confirm").value;

  if (new_password.length < 4) {
    return setModalStatus("settings-profile-password-status", "새 비밀번호는 4자 이상이어야 합니다.", true);
  }
  if (new_password !== new_password_confirm) {
    return setModalStatus("settings-profile-password-status", "새 비밀번호 확인이 일치하지 않습니다.", true);
  }

  btn.disabled = true;
  setModalStatus("settings-profile-password-status", "변경 중...");
  try {
    const res = await fetch("/api/auth/password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_password, new_password, new_password_confirm }),
    });
    const data = await res.json();
    if (!res.ok) {
      return setModalStatus("settings-profile-password-status", apiErrorMessage(data, "비밀번호 변경에 실패했습니다."), true);
    }
    document.getElementById("settings-profile-password-form")?.reset();
    setModalStatus("settings-profile-password-status", data.message || "비밀번호가 변경되었습니다.");
  } catch {
    setModalStatus("settings-profile-password-status", "서버에 연결할 수 없습니다.", true);
  } finally {
    btn.disabled = false;
  }
});

window.loadSettingsModal = loadSettingsModal;
window.loadModalProfile = loadModalProfile;
