/** 교회 사진 관리 */

const JOB_POLL_MS = 800;

let current = null;
let selected = new Set();
let uploading = false;

const $ = (id) => document.getElementById(id);
const uploadModal = new bootstrap.Modal($("photo-upload-modal"));

async function apiErrorMessage(res, fallback) {
  try {
    const data = await res.json();
    return data.detail || fallback;
  } catch {
    return fallback;
  }
}

function imageUrl(kind, name) {
  const q = new URLSearchParams({ event_id: current.event_id, file: name });
  return `/api/photos/${kind}?${q}`;
}

function postLink(post) {
  return `<a href="${escapeHtml(post.public_url)}" target="_blank" rel="noopener">게시글 보기</a>`;
}

function renderEvents(data) {
  $("photo-root").textContent = `사진 라이브러리: ${data.root}`;
  $("photo-event-count").textContent = `${data.events.length}개`;

  const problems = $("photo-problems");
  problems.classList.toggle("d-none", data.problems.length === 0);
  $("photo-problem-list").innerHTML = data.problems
    .map((p) => `<li><strong>${escapeHtml(p.folder)}</strong> — ${escapeHtml(p.reason)}</li>`)
    .join("");

  const list = $("photo-event-list");
  if (!data.events.length) {
    list.className = "photo-empty";
    list.textContent = "행사 폴더가 없습니다. '연도\\YYYYMMDD 행사명' 형식으로 사진을 넣어 주세요.";
    return;
  }
  list.className = "photo-event-list";
  list.innerHTML = data.events.map((ev) => {
    const status = ev.post
      ? `<span class="photo-badge is-posted"><i class="fa-solid fa-check me-1"></i>게시됨</span> ${postLink(ev.post)}`
      : '<span class="photo-badge">미게시</span>';
    const excluded = ev.excluded_count ? ` · 제외 ${ev.excluded_count}개` : "";
    const action = ev.photo_count
      ? `<button type="button" class="btn-ghost" data-event-id="${escapeHtml(ev.event_id)}">교회공동체앨범 게시판에 업로드하기</button>`
      : '<span class="photo-muted">사진 없음</span>';
    return `<div class="photo-event-row">
      <div class="photo-event-date">${escapeHtml(ev.date)}</div>
      <div class="photo-event-main">
        <div class="photo-event-title">${escapeHtml(ev.title)}</div>
        <div class="photo-muted">사진 ${ev.photo_count}장${excluded}</div>
      </div>
      <div class="photo-event-status">${status}</div>
      <div class="photo-event-action">${action}</div>
    </div>`;
  }).join("");
}

async function scan() {
  const btn = $("photo-btn-scan");
  btn.disabled = true;
  $("photo-event-list").className = "photo-empty";
  $("photo-event-list").textContent = "스캔 중...";
  try {
    const res = await fetch("/api/photos/scan", { method: "POST" });
    if (!res.ok) throw new Error(await apiErrorMessage(res, "폴더를 스캔하지 못했습니다."));
    renderEvents(await res.json());
  } catch (err) {
    $("photo-event-list").textContent = err.message;
    showToast(err.message, "danger");
  } finally {
    btn.disabled = false;
  }
}

function renderNotices(data) {
  const notices = [];
  if (data.post) {
    notices.push(`<div class="photo-notice is-posted">이 행사는 이미 게시판에 있습니다. ${postLink(data.post)}</div>`);
  }
  if (data.board_message) {
    notices.push(`<div class="photo-notice is-warn">${escapeHtml(data.board_message)}</div>`);
  }
  if (data.still_arriving) {
    notices.push(`<div class="photo-notice is-warn">최근 ${data.settle_minutes}분 안에 들어온 파일이 있습니다. 동기화가 끝났는지 확인해 주세요.</div>`);
  }
  $("photo-notices").innerHTML = notices.join("");
}

function renderGrid() {
  $("photo-grid").innerHTML = current.photos.map((photo, index) => `
    <div class="photo-tile" data-name="${escapeHtml(photo.name)}">
      <label class="photo-check">
        <input type="checkbox" data-index="${index}" aria-label="${escapeHtml(photo.name)} 선택">
      </label>
      <button type="button" class="photo-thumb" data-preview="${index}" title="크게 보기">
        <img src="${imageUrl("thumb", photo.name)}" alt="${escapeHtml(photo.name)}" loading="lazy">
      </button>
      <div class="photo-name" title="${escapeHtml(photo.name)}">${escapeHtml(photo.name)}</div>
    </div>`).join("");
  $("photo-grid").querySelectorAll("img").forEach((img) => {
    img.addEventListener("error", () => {
      const tile = img.closest(".photo-tile");
      tile.classList.add("is-broken");
      const box = tile.querySelector("input");
      box.checked = false;
      box.disabled = true;
      selected.delete(tile.dataset.name);
      syncSelection();
    });
  });
}

function syncSelection() {
  const limit = current.max_file_count;
  const over = selected.size > limit;
  const count = $("photo-selected-count");
  count.textContent = `${current.photos.length}장 중 ${selected.size}장 선택${over ? ` — 한 게시글에 ${limit}장까지 올릴 수 있습니다` : ""}`;
  count.classList.toggle("is-over", over);
  document.querySelectorAll(".photo-tile").forEach((tile) => {
    tile.classList.toggle("is-selected", selected.has(tile.dataset.name));
  });
  $("photo-btn-upload").disabled = uploading || !selected.size || over || Boolean(current.post);
}

function setProgress(message, kind = "") {
  const el = $("photo-progress");
  el.textContent = message;
  el.className = `photo-progress${kind ? ` is-${kind}` : ""}`;
}

async function openEvent(eventId) {
  try {
    const res = await fetch(`/api/photos/event?${new URLSearchParams({ event_id: eventId })}`);
    if (!res.ok) throw new Error(await apiErrorMessage(res, "행사 폴더를 열지 못했습니다."));
    current = await res.json();
  } catch (err) {
    showToast(err.message, "danger");
    return;
  }
  selected = new Set();
  $("photo-title").value = current.post ? current.post.title : current.title;
  $("photo-date").value = current.post ? current.post.date : current.date;
  $("photo-folder-label").textContent = `폴더: ${current.folder}`;
  setProgress("");
  renderNotices(current);
  renderGrid();

  const excluded = $("photo-excluded");
  excluded.classList.toggle("d-none", current.excluded.length === 0);
  excluded.innerHTML = current.excluded.length
    ? `<strong>업로드에서 제외된 파일 ${current.excluded.length}개</strong><ul>${current.excluded
        .map((x) => `<li>${escapeHtml(x.name)} — ${escapeHtml(x.reason)}</li>`)
        .join("")}</ul>`
    : "";

  syncSelection();
  uploadModal.show();
}

function setUploading(active) {
  uploading = active;
  document.querySelectorAll("#photo-btn-close, #photo-upload-modal .btn-close").forEach((btn) => {
    btn.disabled = active;
  });
  syncSelection();
}

async function pollJob(jobId) {
  for (;;) {
    await new Promise((resolve) => setTimeout(resolve, JOB_POLL_MS));
    const res = await fetch(`/api/photos/upload/${jobId}`);
    if (!res.ok) throw new Error(await apiErrorMessage(res, "업로드 상태를 확인하지 못했습니다."));
    const job = await res.json();
    if (job.state !== "running") return job;
    setProgress(job.message);
  }
}

async function upload() {
  const title = $("photo-title").value.trim();
  const date = $("photo-date").value;
  if (!title || !date) {
    showToast("행사명과 행사일자를 입력해 주세요.", "warning");
    return;
  }
  if (!confirm(`'${title}' (${date})\n사진 ${selected.size}장을 홈페이지 공동체 앨범에 게시합니다.`)) return;

  setUploading(true);
  setProgress("업로드 준비 중...");
  try {
    const res = await fetch("/api/photos/upload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event_id: current.event_id, title, date, files: [...selected] }),
    });
    if (!res.ok) throw new Error(await apiErrorMessage(res, "업로드를 시작하지 못했습니다."));
    const job = await pollJob((await res.json()).job_id);
    if (job.state === "failed") throw new Error(job.message);

    current.post = job.post;
    renderNotices({ ...current, board_message: "", still_arriving: false });
    setProgress(job.message, job.state === "done" ? "ok" : "warn");
    showToast(job.message, job.state === "done" ? "success" : "warning");
    scan();
  } catch (err) {
    setProgress(err.message, "error");
    showToast(err.message, "danger");
  } finally {
    setUploading(false);
  }
}

function closeLightbox() {
  $("photo-lightbox").classList.add("d-none");
  $("photo-lightbox-img").removeAttribute("src");
}

$("photo-btn-scan").addEventListener("click", scan);
$("photo-btn-upload").addEventListener("click", upload);

$("photo-event-list").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-event-id]");
  if (btn) openEvent(btn.dataset.eventId);
});

$("photo-grid").addEventListener("change", (e) => {
  if (!e.target.matches("input[type=checkbox]")) return;
  const { name } = current.photos[Number(e.target.dataset.index)];
  if (e.target.checked) selected.add(name);
  else selected.delete(name);
  syncSelection();
});

$("photo-grid").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-preview]");
  if (!btn) return;
  $("photo-lightbox-img").src = imageUrl("preview", current.photos[Number(btn.dataset.preview)].name);
  $("photo-lightbox").classList.remove("d-none");
});

$("photo-lightbox").addEventListener("click", closeLightbox);

function setAll(checked) {
  document.querySelectorAll("#photo-grid input[type=checkbox]:not(:disabled)").forEach((box) => {
    box.checked = checked;
    const { name } = current.photos[Number(box.dataset.index)];
    if (checked) selected.add(name);
    else selected.delete(name);
  });
  syncSelection();
}

$("photo-btn-all").addEventListener("click", () => setAll(true));
$("photo-btn-none").addEventListener("click", () => setAll(false));

$("photo-upload-modal").addEventListener("hide.bs.modal", (e) => {
  if (uploading) e.preventDefault();
});
