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
      <dt>날짜</dt><dd>${f.F_날짜 || "-"}</dd>
      <dt>경배찬송</dt><dd>${f.R_A_경배찬송 || "-"}</dd>
      <dt>설교</dt><dd>${f.R_A_설교제목 || f.R_B_설교제목 || "-"}</dd>
      <dt>설교자</dt><dd>${f.R_A_설교자 || f.R_B_인도자 || "-"}</dd>
    </dl>`;
}

async function loadOutlines() {
  const res = await fetch("/api/outlines");
  if (!res.ok) throw new Error("목차 목록을 불러오지 못했습니다.");
  const data = await res.json();
  const sel = document.getElementById("worship-outline-select");
  const cur = sel.value;
  sel.innerHTML = '<option value="">— 목차를 선택하세요 —</option>' +
    data.outlines.map((o) => `<option value="${o.id}">${o.title}</option>`).join("");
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
  const res = await fetch(`/api/outlines/${id}`);
  if (!res.ok) throw new Error("목차를 불러오지 못했습니다.");
  selectedOutline = await res.json();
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

function setGenerating(busy) {
  generating = busy;
  if (busy) {
    document.getElementById("btn-hwp").disabled = true;
    document.getElementById("btn-ppt-day").disabled = true;
  } else {
    enableActions(!!selectedOutline);
  }
  const rechoose = document.getElementById("btn-ppt-day-rechoose");
  if (rechoose) rechoose.disabled = busy;
}

async function submitGeneration(endpoint, label, extraFiles = {}, overrides = null) {
  if (!selectedOutline || generating) return;
  setGenerating(true);
  try {
    await requestGeneration(endpoint, label, extraFiles, overrides);
  } finally {
    setGenerating(false);
  }
}

async function requestGeneration(endpoint, label, extraFiles, overrides) {
  notify(`${label} 생성 중...`, { type: "info" });
  const formData = new FormData();
  formData.append("fields_json", JSON.stringify(selectedOutline.fields));
  for (const [key, inputId] of Object.entries(extraFiles)) {
    const input = document.getElementById(inputId);
    if (input?.files?.[0]) formData.append(key, input.files[0]);
  }
  if (overrides && Object.keys(overrides).length) {
    formData.append("overrides", JSON.stringify(overrides));
  }
  const res = await fetch(endpoint, { method: "POST", body: formData });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "생성 실패");
  // 서버가 버린 선택(파일이 없어졌거나 후보에서 빠짐)은 다음 요청에 보내지 않는다
  for (const field of data.rejected_overrides || []) delete chosenFiles[field];
  let html = `<p class="mb-2">${escapeHtml(data.message)}</p>`;
  if (data.download_url) {
    html += `<a class="download-link" href="${data.download_url}" download><i class="fa-solid fa-download me-1"></i>${escapeHtml(data.filename)}</a>`;
  }
  if (data.warnings?.length) {
    html += `<ul class="mt-2 mb-0">${data.warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}</ul>`;
  }
  html += renderChoices(data.choices);
  setResult(html);
  document.getElementById("btn-ppt-day-rechoose")?.addEventListener("click", () => {
    resubmitWithChoices().catch((e) => notify(e.message, { type: "danger" }));
  });
  notify(`${label} 완료`, { type: data.choices?.length ? "warning" : "success" });
}

function submitDayPpt() {
  return submitGeneration("/api/bulletin/ppt/day", "낮예배 PPT", DAY_PPT_FILES, chosenFiles);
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
  submitGeneration("/api/bulletin/hwp", "주보").catch((e) => notify(e.message, { type: "danger" }));
});

document.getElementById("btn-ppt-day")?.addEventListener("click", () => {
  submitDayPpt().catch((e) => notify(e.message, { type: "danger" }));
});

loadOutlines().catch((e) => notify(e.message, { type: "danger" }));
