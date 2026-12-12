/** 예배 관리 — 목차 선택 + 생성 */

let selectedOutline = null;
// 후보가 여럿인 구역에서 고른 파일 {구역 필드: 파일명}
let chosenFiles = {};
// 생성 요청이 진행 중인지 — 중복 클릭 방지
let generating = false;

const DAY_PPT_FILES = {
  prayer_file: "prayer-file",
  sermon_file: "sermon-file",
  ad_file: "ad-file",
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

/** JSON이 아닌 응답(프록시 오류 페이지 등)도 알아볼 수 있는 메시지로 바꾼다. */
async function readJson(res) {
  const text = await res.text();
  try {
    return JSON.parse(text);
  } catch {
    throw new Error(`서버 응답을 해석하지 못했습니다(HTTP ${res.status})`);
  }
}

/** 결과 목록 한 줄 — ok(초록 체크) / warn(빨간 알림) */
function logRow(kind, text) {
  const icon = kind === "ok" ? "fa-circle-check" : "fa-circle-exclamation";
  const time = new Date().toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false });
  return `<li class="is-${kind}"><i class="fa-solid ${icon}"></i><span>${escapeHtml(text)}</span><time>${time}</time></li>`;
}

/** 카드 아래 '마지막 생성' 줄 */
function setCardStatus(endpoint, ok, text) {
  const id = { "/api/bulletin/hwp": "status-hwp", "/api/bulletin/ppt/day": "status-ppt-day" }[endpoint];
  const el = id && document.getElementById(id);
  if (!el) return;
  const now = new Date();
  const stamp = `${now.getMonth() + 1}월 ${now.getDate()}일 ${now.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false })}`;
  el.className = `action-status ${ok ? "is-ok" : "is-bad"}`;
  el.innerHTML = `<i class="fa-solid ${ok ? "fa-check" : "fa-circle-exclamation"}"></i><span>${escapeHtml(`${stamp} ${text}`)}</span>`;
}

function setResult(html) {
  document.getElementById("worship-result").innerHTML = html;
}

function enableActions(enabled) {
  ["card-hwp", "card-ppt-day"].forEach((id) => {
    document.getElementById(id)?.classList.toggle("disabled", !enabled);
  });
  document.getElementById("btn-hwp").disabled = !enabled;
  document.getElementById("btn-ppt-day").disabled = !enabled;
}

function showSummary(outline) {
  const box = document.getElementById("worship-outline-summary");
  const f = outline.fields;
  box.classList.remove("d-none");
  box.innerHTML = `
    <dl>
      <dt>날짜</dt><dd>${escapeHtml(f.F_날짜 || "-")}</dd>
      <dt>경배찬송</dt><dd>${escapeHtml(f.R_A_경배찬송 || "-")}</dd>
      <dt>설교</dt><dd>${escapeHtml(f.R_A_설교제목 || f.R_B_설교제목 || "-")}</dd>
      <dt>설교자</dt><dd>${escapeHtml(f.R_A_설교자 || f.R_B_인도자 || "-")}</dd>
    </dl>`;
}

async function loadOutlines() {
  const res = await fetch("/api/outlines");
  const data = await readJson(res);
  if (!res.ok) throw new Error(data.detail || "목차 목록을 불러오지 못했습니다.");
  const sel = document.getElementById("worship-outline-select");
  const cur = sel.value;
  sel.innerHTML = '<option value="">— 목차를 선택하세요 —</option>' +
    data.outlines.map((o) => `<option value="${escapeHtml(o.id)}">${escapeHtml(o.title)}</option>`).join("");
  if (cur) sel.value = cur;
}

async function selectOutline(id) {
  chosenFiles = {};
  if (!id) {
    selectedOutline = null;
    enableActions(false);
    document.getElementById("worship-outline-summary").classList.add("d-none");
    setResult('<span class="text-muted">목차를 선택한 뒤 생성 버튼을 누르세요.</span>');
    return;
  }
  const res = await fetch(`/api/outlines/${encodeURIComponent(id)}`);
  const data = await readJson(res);
  if (!res.ok) throw new Error(data.detail || "목차를 불러오지 못했습니다.");
  selectedOutline = data;
  enableActions(true);
  showSummary(selectedOutline);
  notify(`목차 선택: ${selectedOutline.title}`, { type: "info" });
}

function renderChoices(choices) {
  if (!choices?.length) return "";
  const rows = choices.map((c, i) => `
    <div class="col-md-6">
      <label class="form-label small" for="choice-${i}">${escapeHtml(c.marker)} — ${escapeHtml(c.message)}</label>
      <select class="form-select form-select-sm" id="choice-${i}" data-choice-field="${escapeHtml(c.field)}">
        <option value="">— 파일을 고르세요 —</option>
        ${c.candidates.map((name) => `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`).join("")}
      </select>
    </div>`).join("");
  return `
    <div class="mt-3" id="worship-choices">
      <p class="mb-2 text-body">같은 번호 파일이 여러 개라 아래 구역은 비워 두었습니다. 사용할 파일을 고른 뒤 다시 생성하세요.</p>
      <div class="row g-2">${rows}</div>
      <button type="button" class="btn-dark-pill mt-3" id="btn-ppt-day-rechoose">선택한 파일로 다시 생성</button>
    </div>`;
}

function renderExists(data) {
  const info = data.existing_file || {};
  const sizeKb = info.size ? `${Math.round(info.size / 1024)}KB` : "";
  return `
    <div class="mt-2" id="worship-exists">
      <p class="mb-1 text-body">${escapeHtml(data.message)}</p>
      <p class="mb-2">기존 파일: ${escapeHtml(info.name)} · 수정 ${escapeHtml(info.modified_at)} ${escapeHtml(sizeKb)}</p>
      <div class="d-flex flex-wrap gap-2">
        <button type="button" class="btn-ghost danger-outline" id="btn-hwp-overwrite">덮어쓰기 (기존 파일 백업)</button>
        <button type="button" class="btn-dark-pill" id="btn-hwp-rename">다른 이름으로 저장 (${escapeHtml(data.suggested_name)})</button>
        <button type="button" class="btn-ghost" id="btn-hwp-cancel">취소</button>
        ${renderOpenFolder(data)}
      </div>
    </div>`;
}

function renderOpenFolder(data) {
  if (!data.folder_path) return "";
  return `<button type="button" class="btn-ghost" data-open-folder="${escapeHtml(data.folder_path)}">
    <i class="fa-regular fa-folder-open"></i>폴더 열기</button>`;
}

async function openFolder(path) {
  const res = await fetch("/api/favorites/open", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  const data = await readJson(res);
  if (!res.ok) throw new Error(data.detail || "폴더를 열지 못했습니다.");
  notify(data.message, { type: "success" });
}

function bindResultButtons() {
  document.getElementById("btn-ppt-day-rechoose")?.addEventListener("click", () => {
    resubmitWithChoices().catch((e) => notify(e.message, { type: "danger" }));
  });
  document.getElementById("btn-hwp-overwrite")?.addEventListener("click", () => {
    if (!confirm("기존 주보를 백업한 뒤 덮어씁니다. 한글에서 고친 내용은 백업 파일에만 남습니다. 계속할까요?")) return;
    submitHwp("overwrite").catch((e) => notify(e.message, { type: "danger" }));
  });
  document.getElementById("btn-hwp-rename")?.addEventListener("click", () => {
    submitHwp("rename").catch((e) => notify(e.message, { type: "danger" }));
  });
  document.getElementById("btn-hwp-cancel")?.addEventListener("click", () => {
    setResult('<span class="text-muted">주보 생성을 취소했습니다. 기존 파일은 그대로입니다.</span>');
  });
  document.querySelectorAll("#worship-result [data-open-folder]").forEach((btn) => {
    btn.addEventListener("click", () => {
      openFolder(btn.dataset.openFolder).catch((e) => notify(e.message, { type: "danger" }));
    });
  });
}

function setGenerating(busy) {
  generating = busy;
  if (busy) {
    document.getElementById("btn-hwp").disabled = true;
    document.getElementById("btn-ppt-day").disabled = true;
  } else {
    enableActions(!!selectedOutline);
  }
  document.querySelectorAll("#worship-result button").forEach((btn) => {
    btn.disabled = busy;
  });
}

async function submitGeneration(endpoint, label, { files = {}, extra = {} } = {}) {
  if (!selectedOutline || generating) return;
  setGenerating(true);
  try {
    await requestGeneration(endpoint, label, files, extra);
  } catch (err) {
    setCardStatus(endpoint, false, "생성 실패");
    setResult(`<ul class="result-log">${logRow("warn", err.message)}</ul>`);
    throw err;
  } finally {
    setGenerating(false);
  }
}

async function requestGeneration(endpoint, label, files, extra) {
  notify(`${label} 생성 중...`, { type: "info" });
  const formData = new FormData();
  formData.append("fields_json", JSON.stringify(selectedOutline.fields));
  for (const [key, inputId] of Object.entries(files)) {
    const input = document.getElementById(inputId);
    if (input?.files?.[0]) formData.append(key, input.files[0]);
  }
  for (const [key, value] of Object.entries(extra)) {
    if (value !== "" && value != null) formData.append(key, value);
  }
  const res = await fetch(endpoint, { method: "POST", body: formData });
  const data = await readJson(res);
  if (!res.ok) throw new Error(data.detail || "생성 실패");

  if (data.exists) {
    setResult(renderExists(data));
    bindResultButtons();
    notify(`${label}: 같은 이름 파일이 있어 멈췄습니다.`, { type: "warning" });
    return;
  }

  // 서버가 버린 선택(파일이 없어졌거나 후보에서 빠짐)은 다음 요청에 보내지 않는다
  for (const field of data.rejected_overrides || []) delete chosenFiles[field];
  const rows = [logRow("ok", data.message)]
    .concat((data.warnings || []).map((w) => logRow("warn", w)));
  let html = `<ul class="result-log">${rows.join("")}</ul>`;
  const links = [];
  if (data.download_url) {
    links.push(`<a class="btn-ghost download-link" href="${escapeHtml(data.download_url)}" download><i class="fa-solid fa-download"></i>${escapeHtml(data.filename)}</a>`);
  }
  const folderBtn = renderOpenFolder(data);
  if (folderBtn) links.push(folderBtn);
  if (links.length) html += `<div class="result-actions">${links.join("")}</div>`;
  html += renderChoices(data.choices);
  setCardStatus(endpoint, true, data.choices?.length ? "생성 (파일 선택 필요)" : "생성");
  setResult(html);
  bindResultButtons();
  notify(`${label} 완료`, { type: data.choices?.length ? "warning" : "success" });
}

function submitHwp(onExists = "") {
  return submitGeneration("/api/bulletin/hwp", "주보", {
    extra: {
      meta_json: JSON.stringify(selectedOutline?.meta || {}),
      engine: document.getElementById("hwp-engine")?.value || "jubo",
      on_exists: onExists,
      sync_xlsx: document.getElementById("hwp-sync-xlsx")?.checked ? "true" : "",
    },
  });
}

function submitDayPpt() {
  const extra = Object.keys(chosenFiles).length ? { overrides: JSON.stringify(chosenFiles) } : {};
  return submitGeneration("/api/bulletin/ppt/day", "낮예배 PPT", { files: DAY_PPT_FILES, extra });
}

async function resubmitWithChoices() {
  const selects = document.querySelectorAll("#worship-choices [data-choice-field]");
  for (const sel of selects) {
    if (!sel.value) {
      sel.focus();
      throw new Error("모든 구역의 파일을 골라 주세요.");
    }
    chosenFiles[sel.dataset.choiceField] = sel.value;
  }
  await submitDayPpt();
}

document.getElementById("worship-outline-select")?.addEventListener("change", (e) => {
  selectOutline(e.target.value).catch((err) => notify(err.message, { type: "danger" }));
});

document.getElementById("worship-reload-outlines")?.addEventListener("click", () => {
  loadOutlines().catch((err) => notify(err.message, { type: "danger" }));
});

document.getElementById("btn-hwp")?.addEventListener("click", () => {
  submitHwp().catch((e) => notify(e.message, { type: "danger" }));
});

document.getElementById("btn-ppt-day")?.addEventListener("click", () => {
  submitDayPpt().catch((e) => notify(e.message, { type: "danger" }));
});

loadOutlines().catch((e) => notify(e.message, { type: "danger" }));
