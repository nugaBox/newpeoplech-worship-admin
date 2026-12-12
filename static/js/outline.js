/** 목차 관리 — 주보 필드 65개 + 지난주/1분 묵상/xlsx 불러오기 + 검증 */

let schema = null;
let currentFields = {};
let currentMeta = {};
const openGroups = new Set();

const LEVEL_LABEL = { error: "오류", warn: "확인 필요", info: "참고" };
const PASTOR = "장 실 목사";

function esc(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fieldSpec(name) {
  return schema?.fields.find((f) => f.field === name);
}

const GROUP_SHORT = { 기본: "기본", 인용글: "인용글", 주일낮예배: "낮예배", 주일찬양예배: "찬양예배",
  수요예배: "수요예배", 성경문제: "성경문제", "1분묵상": "1분 묵상", 월행사: "월 행사" };
// 지난주 값을 승계하지만 실제로는 자주 바뀌는 그룹 — 화면에서 "원고로 확인"을 강조한다
const CHECK_GROUPS = { 수요예배: "원고로 확인 · 1~3주마다 바뀜" };

/** '찬양예배 · 찬송' 처럼 그룹을 붙인 필드 이름 */
function fieldLabel(name) {
  const s = fieldSpec(name);
  return s ? `${GROUP_SHORT[s.group] || s.group} · ${s.label}` : name;
}

function needsTextarea(spec, val) {
  return spec.multiline || spec.multipara || /[\^\\\n]/.test(val) || val.length > 60;
}

/* ── 렌더링 ─────────────────────────────────────────── */

function groupCount(group) {
  const usable = group.fields.filter((n) => fieldSpec(n)?.in_template);
  const filled = usable.filter((n) => (currentFields[n] || "").trim()).length;
  return `${filled}/${usable.length}`;
}

/** 그룹 머리의 개수 배지 — 필수 칸이 다 차면 초록 체크, 비면 빨간 글자 */
function countBadge(group) {
  const usable = group.fields.filter((n) => fieldSpec(n)?.in_template);
  const isFilled = (n) => (currentFields[n] || "").trim();
  const filled = usable.filter(isFilled).length;
  const required = usable.filter((n) => fieldSpec(n)?.required);
  const ok = '<i class="fa-solid fa-check"></i>';
  if (required.length) {
    const missing = required.filter((n) => !isFilled(n)).length;
    return missing
      ? { cls: "is-missing", html: `필수 ${missing}개 비어 있음` }
      : { cls: "is-complete", html: `${ok}${required.length}/${required.length} 필수` };
  }
  return filled === usable.length
    ? { cls: "is-complete", html: `${ok}${filled}/${usable.length}` }
    : { cls: "", html: `${filled}/${usable.length}` };
}

function paintCount(el, group) {
  const { cls, html } = countBadge(group);
  el.className = `group-count${cls ? ` ${cls}` : ""}`;
  el.innerHTML = html;
  el.title = `입력 ${groupCount(group)}`;
}

function renderField(spec) {
  const val = currentFields[spec.field] || "";
  const id = `of-${spec.field}`;
  const notes = [];
  if (!spec.in_template && !spec.birthday_only) notes.push("템플릿에 자리가 없어 출력되지 않습니다");
  if (spec.birthday_only) notes.push("생일 템플릿에서만 출력됩니다");
  if (spec.multipara) notes.push("\\ 로 문단 나눔");
  else if (spec.multiline) notes.push("^ 로 줄바꿈");
  const req = spec.required && spec.in_template ? '<span class="req">*</span>' : "";
  const ph = spec.sample ? `예) ${spec.sample}`.slice(0, 80) : "";
  const control = needsTextarea(spec, val)
    ? `<textarea class="form-control form-control-sm" id="${id}" rows="${spec.multipara ? 6 : 3}" data-field="${spec.field}" placeholder="${esc(ph)}">${esc(val)}</textarea>`
    : `<input type="text" class="form-control form-control-sm" id="${id}" data-field="${spec.field}" value="${esc(val)}" placeholder="${esc(ph)}">`;
  const wide = spec.multipara || spec.field.startsWith("F_광고") || spec.field.startsWith("R_문제") && spec.field !== "R_문제호수";
  return `<div class="outline-field${wide ? " wide" : ""}${spec.in_template ? "" : " is-unused"}" data-wrap="${spec.field}">
    <label for="${id}"><span class="flabel">${esc(spec.label)} ${req}</span><span class="fname">${esc(spec.field)}</span></label>
    ${control}
    ${notes.length ? `<div class="fnote">${esc(notes.join(" · "))}</div>` : ""}
    <div class="fissue" data-issue="${spec.field}"></div>
  </div>`;
}

function renderFields() {
  const acc = document.getElementById("outline-accordion");
  if (!schema) return;
  if (!openGroups.size && schema.group_list.length) openGroups.add(schema.group_list[0].key);
  acc.innerHTML = schema.group_list.map((g, i) => {
    const open = openGroups.has(g.key);
    const specs = g.fields.map(fieldSpec).filter(Boolean);
    const check = CHECK_GROUPS[g.key];
    return `<div class="accordion-item${check ? " is-check" : ""}" data-group="${esc(g.key)}">
      <h2 class="accordion-header">
        <button class="accordion-button${open ? "" : " collapsed"}" type="button" data-bs-toggle="collapse"
          data-bs-target="#og-${i}" aria-expanded="${open}">
          <span>${esc(g.label)}</span>
          ${check ? `<span class="group-check-badge">${esc(check)}</span>` : ""}
          <span class="group-count" data-count="${esc(g.key)}"></span>
        </button>
      </h2>
      <div id="og-${i}" class="accordion-collapse collapse${open ? " show" : ""}" data-group-key="${esc(g.key)}">
        <div class="accordion-body">
          ${check ? `<p class="group-check-note">지난주 값을 그대로 가져옵니다. 수요예배 찬송·본문·설교는 1~3주마다 바뀌니 원고와 꼭 맞춰 보세요.</p>` : ""}
          <div class="outline-fields-grid">${specs.map(renderField).join("")}</div></div>
      </div>
    </div>`;
  }).join("");

  schema.group_list.forEach((g) => {
    const badge = acc.querySelector(`[data-count="${CSS.escape(g.key)}"]`);
    if (badge) paintCount(badge, g);
  });
  acc.querySelectorAll(".accordion-collapse").forEach((el) => {
    el.addEventListener("shown.bs.collapse", () => openGroups.add(el.dataset.groupKey));
    el.addEventListener("hidden.bs.collapse", () => openGroups.delete(el.dataset.groupKey));
  });
  acc.querySelectorAll("[data-field]").forEach((el) => {
    el.addEventListener("input", () => {
      currentFields[el.dataset.field] = el.value;
      const g = schema.group_list.find((x) => x.fields.includes(el.dataset.field));
      const badge = g && acc.querySelector(`[data-count="${CSS.escape(g.key)}"]`);
      if (badge) paintCount(badge, g);
    });
  });
  // SKILL §2: 기도자 칸에 '목양기도' → '장 실 목사', 기도 구분 맞추기
  ["R_A_기도자", "R_A_차주기도"].forEach((name) => {
    acc.querySelector(`[data-field="${name}"]`)?.addEventListener("change", (e) => {
      const el = e.target;
      const ns = el.value.replace(/\s+/g, "");
      if (ns === "목양기도" || ns === "장실목사") {
        el.value = currentFields[name] = PASTOR;
      }
      if (name === "R_A_기도자" && el.value.trim()) {
        currentFields.R_A_기도구분 = el.value.replace(/\s+/g, "") === "장실목사" ? "목양기도" : "대표기도";
        const kindEl = acc.querySelector('[data-field="R_A_기도구분"]');
        if (kindEl) kindEl.value = currentFields.R_A_기도구분;
      }
    });
  });
}

function setStatus(html, type = "info") {
  const box = document.getElementById("outline-intake-status");
  if (!html) { box.hidden = true; box.innerHTML = ""; return; }
  box.hidden = false;
  box.className = `outline-intake-status is-${type}`;
  box.innerHTML = `<button type="button" class="btn-close btn-sm float-end" aria-label="닫기"></button>${html}`;
  box.querySelector(".btn-close").addEventListener("click", () => setStatus(""));
}

/* ── 값 적용 (빈 칸 채우기, 덮어쓰기는 확인) ─────────── */

function applyValues(values, sourceLabel) {
  const fill = [];
  const conflicts = [];
  Object.entries(values || {}).forEach(([k, v]) => {
    if (!fieldSpec(k)) return;
    const incoming = (v ?? "").toString();
    if (!incoming.trim()) return;
    const cur = (currentFields[k] || "").trim();
    if (!cur) fill.push(k);
    else if (cur !== incoming.trim()) conflicts.push(k);
  });
  let overwrite = false;
  if (conflicts.length) {
    const preview = conflicts.slice(0, 8).map(fieldLabel).join(", ");
    overwrite = confirm(
      `${sourceLabel}: 이미 입력된 칸 ${conflicts.length}개의 값이 다릅니다.\n(${preview}${conflicts.length > 8 ? " 등" : ""})\n\n` +
      "[확인] 덮어쓰기 / [취소] 빈 칸만 채우기"
    );
  }
  [...fill, ...(overwrite ? conflicts : [])].forEach((k) => { currentFields[k] = values[k]; });
  renderFields();
  return { filled: fill.length, overwritten: overwrite ? conflicts.length : 0, kept: overwrite ? 0 : conflicts.length };
}

function applySummary(r) {
  return `빈 칸 ${r.filled}개를 채웠습니다` +
    (r.overwritten ? `, ${r.overwritten}개를 덮어썼습니다` : "") +
    (r.kept ? `, 기존 값 ${r.kept}개는 그대로 두었습니다` : "") + ".";
}

function labels(names) {
  return `<span class="field-chips">${names.map((n) =>
    `<code class="field-chip" title="${esc(n)}">${esc(fieldLabel(n))}</code>`).join('<span class="chip-sep">, </span>')}</span>`;
}

/** 비교용: 공백·줄바꿈·^·\ 를 무시한다 */
function normForCompare(text) {
  return String(text ?? "").replace(/[\s^\\]+/g, "");
}

/**
 * 지난주 불러오기의 '비움' 칸 분류 (순수 함수 — 테스트 대상).
 * - stale: 지금 칸 값이 지난주 값과 같다 → 비우기 후보
 * - kept : 이번 주에 새로 넣은 다른 값이 있다 → 그대로 둔다
 * 'not_suggested'(날짜·호수 등 제안하지 않은 칸)는 여기 넣지 않는다 — 화면은 그 칸을 절대 비우지 않는다.
 */
function planStaleClear(names, current, previous) {
  const stale = [];
  const kept = [];
  (names || []).forEach((n) => {
    const cur = normForCompare(current[n]);
    if (!cur) return;
    if (previous && n in previous && cur === normForCompare(previous[n])) stale.push(n);
    else kept.push(n);
  });
  return { stale, kept };
}

/** 비울지 묻는 창. 기본 선택(포커스·Enter·Esc·닫기)은 모두 '그대로 두기'다. */
function askClearStale(names) {
  const listHtml = names.map((n) => `<li>${esc(fieldLabel(n))}</li>`).join("");
  if (typeof bootstrap === "undefined" || !document.body) {
    // 대체 경로: [확인] = 그대로 두기 (실수로 지우지 않게)
    return Promise.resolve(!confirm(`지난주 값이 그대로 남은 칸 ${names.length}개가 있습니다.\n` +
      `${names.map(fieldLabel).join(", ")}\n\n[확인] 그대로 두기  /  [취소] 이 칸들 비우기`));
  }
  return new Promise((resolve) => {
    const el = document.createElement("div");
    el.className = "modal fade";
    el.tabIndex = -1;
    el.innerHTML = `<div class="modal-dialog"><div class="modal-content">
      <div class="modal-header"><h5 class="modal-title">지난주 값이 남은 칸</h5>
        <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="닫기"></button></div>
      <div class="modal-body">
        <p>아래 칸 ${names.length}개는 지금 값이 <strong>지난주 주보와 같습니다</strong>. 그대로 두면 지난주 내용이 인쇄될 수 있습니다.</p>
        <ul class="small">${listHtml}</ul>
        <p class="small text-muted mb-0">이번 주에 새로 넣은 값은 이 목록에 없으며 지우지 않습니다.</p>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn-ghost danger-outline" data-act="clear">이 칸들 비우기</button>
        <button type="button" class="btn-dark-pill" data-act="keep">그대로 두기</button>
      </div></div></div>`;
    document.body.appendChild(el);
    const modal = new bootstrap.Modal(el);
    let answer = false;
    el.querySelector('[data-act="clear"]').addEventListener("click", () => { answer = true; modal.hide(); });
    el.querySelector('[data-act="keep"]').addEventListener("click", () => { answer = false; modal.hide(); });
    el.addEventListener("shown.bs.modal", () => el.querySelector('[data-act="keep"]').focus());
    el.addEventListener("hidden.bs.modal", () => { el.remove(); resolve(answer); });
    modal.show();
  });
}

/** 비움 칸 처리 → { cleared: 비운 칸, declined: 비우지 않기로 한 지난주 값 칸, kept: 다른 값이라 유지한 칸 } */
async function clearStaleFields(names, previous) {
  const plan = planStaleClear(names.filter((n) => fieldSpec(n)), currentFields, previous);
  if (!plan.stale.length) return { cleared: [], declined: [], kept: plan.kept };
  const doClear = await askClearStale(plan.stale);
  if (!doClear) return { cleared: [], declined: plan.stale, kept: plan.kept };
  plan.stale.forEach((n) => { currentFields[n] = ""; });
  return { cleared: plan.stale, declined: [], kept: plan.kept };
}

function renderAlerts(alerts) {
  return (alerts || []).map((a) => `<div class="outline-alert"><i class="fa-solid fa-triangle-exclamation me-1"></i>${esc(a)}</div>`).join("");
}

/* ── 1분 묵상 그림(meta) ─────────────────────────────── */

function renderMeta(warnings = []) {
  const box = document.getElementById("outline-meta");
  if (!box) return;
  const img = currentMeta.meditation_image || "";
  box.innerHTML = `<span class="lv-tag">그림</span>
    ${img ? `<span class="path">${esc(img)}</span>
      <button type="button" class="btn-ghost btn-sm ms-2" id="outline-btn-clear-image">그림 지우기</button>`
      : '<span class="text-muted">콰이어트툰 그림 없음 (1분 묵상 불러오기에서 고릅니다)</span>'}
    ${warnings.map((w) => `<div class="outline-alert mt-1">${esc(w)}</div>`).join("")}`;
  document.getElementById("outline-btn-clear-image")?.addEventListener("click", () => {
    delete currentMeta.meditation_image;
    renderMeta();
    notify("그림을 목차에서 뺐습니다. 저장해야 반영됩니다.", { type: "info" });
  });
}

async function getJson(url, options) {
  const res = await fetch(url, options);
  let data = {};
  try { data = await res.json(); } catch { /* 본문 없음 */ }
  if (!res.ok) throw new Error(data.detail || `요청 실패 (${res.status})`);
  return data;
}

/* ── 지난주 불러오기 ─────────────────────────────────── */

async function prefillPrevious() {
  const q = currentFields.F_날짜 ? `?date=${encodeURIComponent(currentFields.F_날짜)}` : "";
  const data = await getJson(`/api/outlines/prefill/previous${q}`);
  const cl = await clearStaleFields(data.cleared || [], data.previous_values || {});
  const r = applyValues(data.fields, "지난주 불러오기");
  const notSuggested = (data.not_suggested || []).filter((n) => !(currentFields[n] || "").trim());
  const unrestoredCarry = data.unrestored.filter((n) => fieldSpec(n)?.required && !data.fields[n]
    && !data.cleared.includes(n) && !(data.not_suggested || []).includes(n));
  const otherNotes = data.notes.filter((n) => !data.alerts.includes(n));
  setStatus(`
    <strong>지난주 불러오기</strong> — <span class="path">${esc(data.source)}</span>${data.source_kind === "pdf" ? " (PDF)" : ""}<br>
    ${renderAlerts(data.alerts)}
    ${applySummary(r)}
    ${cl.cleared.length ? `<div class="mt-1">지난주 값이 남아 있던 칸을 비웠습니다: ${labels(cl.cleared)}</div>` : ""}
    ${cl.declined.length ? `<div class="mt-1"><strong>지난주 값을 그대로 두었습니다 — 지난주 내용이 인쇄되지 않게 확인하세요:</strong> ${labels(cl.declined)}</div>` : ""}
    ${cl.kept.length ? `<div class="mt-1"><span class="lv-tag">유지</span> 이미 다른 값이 있어 유지함: ${labels(cl.kept)}</div>` : ""}
    ${notSuggested.length ? `<div class="mt-1"><span class="lv-tag">직접</span> 제안하지 않은 칸(직접 입력): ${labels(notSuggested)}</div>` : ""}
    <div class="mt-1"><span class="lv-tag">승계</span> 원고에 안 적히는 값만 지난주 그대로 넣었습니다: ${data.carried.length ? labels(data.carried) : "없음"}</div>
    <div class="mt-1"><span class="lv-tag">계산</span> 날짜·주차·호수·성경문제 호수 +1, 인용글 번호 +1, 지난주 차주기도자 → 이번 주 기도자: ${data.suggested.length ? labels(data.suggested) : "없음"}</div>
    <div class="mt-1"><span class="lv-tag">비움</span> 매주 바뀌는 칸이라 지난주 값을 넘기지 않았습니다(원고로 새로 입력):${data.cleared.length ? labels(data.cleared) : "없음"}</div>
    ${unrestoredCarry.length ? `<div class="mt-1">지난주 파일에서 값이 안 나온 칸: ${labels(unrestoredCarry)}</div>` : ""}
    ${otherNotes.map((n) => `<div class="mt-1">${esc(n)}</div>`).join("")}`,
  data.alerts.length || data.source_kind === "pdf" ? "warn" : "info");
  if (data.alerts.length) notify(data.alerts[0], { type: "warning" });
}

/* ── 1분 묵상 불러오기 ───────────────────────────────── */

function renderImageChoice(cands) {
  if (!cands.length) return `<div class="mt-1">콰이어트툰 그림이 없습니다 (같은 폴더의 YYMMDD.png/jpg).</div>`;
  if (cands.length === 1) {
    currentMeta.meditation_image = cands[0];
    renderMeta();
    return `<div class="mt-1">그림: <span class="path">${esc(cands[0])}</span> (저장 시 목차에 기록)</div>`;
  }
  return `<div class="mt-1">같은 날짜 그림이 ${cands.length}개 있습니다. 쓸 그림을 고르세요:
    ${cands.map((c, i) => `<label class="d-block"><input type="radio" name="med-img" value="${esc(c)}"${currentMeta.meditation_image === c ? " checked" : ""}> <span class="path">${esc(c)}</span></label>`).join("")}</div>`;
}

async function prefillMeditation() {
  if (!currentFields.F_날짜) throw new Error("먼저 기본 정보의 발행 날짜(F_날짜)를 입력하거나 지난주를 불러오세요.");
  const data = await getJson(`/api/outlines/prefill/meditation?date=${encodeURIComponent(currentFields.F_날짜)}`);
  const preview = `<pre class="outline-preview">${esc((data.fields.R_묵상말씀 || "").replace(/\^/g, "\n"))}\n— ${esc(data.fields.R_묵상본문 || "")}</pre>`;
  let applied = null;
  if (data.status === "ok") {
    applied = applyValues(data.fields, "1분 묵상");
  } else if (data.status === "stale" || data.status === "no_header") {
    if (confirm(`${data.message}\n\n${(data.fields.R_묵상말씀 || "").replace(/\^/g, "\n")}\n${data.fields.R_묵상본문 || ""}\n\n이 말씀을 넣을까요?`)) {
      applied = applyValues(data.fields, "1분 묵상");
    }
  }
  const type = data.status === "ok" ? "info" : (data.status === "mismatch" || data.status === "empty") ? "danger" : "warn";
  setStatus(`
    <strong>1분 묵상</strong> — <span class="path">${esc(data.file)}</span><br>
    ${esc(data.message)} ${applied ? applySummary(applied) : "<em>목차에 넣지 않았습니다.</em>"}
    ${preview}
    ${applied ? renderImageChoice(data.image_candidates) : ""}`, type);
  document.querySelectorAll('input[name="med-img"]').forEach((el) => {
    el.addEventListener("change", () => { currentMeta.meditation_image = el.value; renderMeta(); });
  });
}

/* ── xlsx 가져오기 ───────────────────────────────────── */

async function prefillXlsx() {
  const data = await getJson("/api/outlines/prefill/xlsx");
  const d = data.fields.F_날짜 || "(날짜 없음)";
  if (!confirm(`주보_메일머지필드.xlsx를 가져올까요?\n\n파일: ${data.file}\n수정: ${data.file_modified}\nF_날짜: ${d} / 호수: ${data.fields.F_호수 || "-"}`)) return;
  const r = applyValues(data.fields, "xlsx 가져오기");
  setStatus(`
    <strong>xlsx 가져오기</strong> — <span class="path">${esc(data.file)}</span> (수정 ${esc(data.file_modified)})<br>
    ${esc(d)} 값. ${applySummary(r)}
    ${data.warnings.map((w) => `<div>${esc(w)}</div>`).join("")}
    ${data.unknown_columns.length ? `<div>정의에 없는 열(무시): ${data.unknown_columns.map(esc).join(", ")}</div>` : ""}`,
  data.warnings.length ? "warn" : "info");
}

/* ── 검증 ────────────────────────────────────────────── */

function clearIssues() {
  document.querySelectorAll(".outline-field.has-error, .outline-field.has-warn").forEach((el) => el.classList.remove("has-error", "has-warn"));
  document.querySelectorAll(".fissue").forEach((el) => { el.textContent = ""; });
}

function focusField(name) {
  const g = schema.group_list.find((x) => x.fields.includes(name));
  if (!g) return;
  const el = document.querySelector(`.accordion-collapse[data-group-key="${CSS.escape(g.key)}"]`);
  bootstrap.Collapse.getOrCreateInstance(el, { toggle: false }).show();
  setTimeout(() => document.getElementById(`of-${name}`)?.focus(), 250);
}

async function validateOutline() {
  const data = await getJson("/api/outlines/validate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ fields: currentFields }),
  });
  clearIssues();
  const box = document.getElementById("outline-validation");
  box.hidden = false;
  const counts = { error: 0, warn: 0, info: 0 };
  data.issues.forEach((i) => { counts[i.level] = (counts[i.level] || 0) + 1; });
  const head = !data.issues.some((i) => i.level !== "info")
    ? "검증 통과 — 문제 없습니다."
    : `오류 ${counts.error}건 · 확인 필요 ${counts.warn}건`;
  box.className = `outline-validation ${counts.error ? "is-danger" : counts.warn ? "is-warn" : "is-ok"}`;
  box.innerHTML = `<button type="button" class="btn-close btn-sm float-end" aria-label="닫기"></button>
    <strong>${esc(head)}</strong>
    ${data.prev_source ? `<div class="text-muted small">비교한 지난주 주보: <span class="path">${esc(data.prev_source)}</span></div>` : ""}
    <ul>${data.issues.map((i) => `<li class="lv-${i.level}">
      <span class="lv">${LEVEL_LABEL[i.level] || i.level}</span>
      ${fieldSpec(i.field) ? `<a href="#" data-goto="${esc(i.field)}">${esc(fieldLabel(i.field))}</a>` : esc(i.field)}
      — ${esc(i.message)}</li>`).join("")}</ul>`;
  box.querySelector(".btn-close").addEventListener("click", () => { box.hidden = true; clearIssues(); });
  box.querySelectorAll("[data-goto]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); focusField(a.dataset.goto); }));
  data.issues.forEach((i) => {
    // 'R_문제*' 오류는 비어 있는 문제 칸만 표시한다
    const names = i.field === "R_문제*"
      ? [...Array(10)].map((_, n) => `R_문제${n + 1}`).filter((n) => !(currentFields[n] || "").trim())
      : [i.field];
    names.forEach((n) => {
      const wrap = document.querySelector(`[data-wrap="${CSS.escape(n)}"]`);
      if (!wrap || i.level === "info") return;
      wrap.classList.add(i.level === "error" ? "has-error" : "has-warn");
      const slot = wrap.querySelector(".fissue");
      if (slot && !slot.textContent) slot.textContent = i.message;
    });
  });
}

/* ── 목록 / 저장 ─────────────────────────────────────── */

async function loadSchema() {
  schema = await getJson("/api/outlines/schema");
  schema.fields.forEach((f) => { if (!(f.field in currentFields)) currentFields[f.field] = ""; });
  renderFields();
}

async function loadOutlineList() {
  const data = await getJson("/api/outlines");
  const list = document.getElementById("outline-list");
  const activeId = document.getElementById("outline-id").value;
  list.innerHTML = data.outlines.length
    ? data.outlines.map((o) => `
      <div class="outline-list-item${o.id === activeId ? " active" : ""}" data-id="${esc(o.id)}">
        <i class="fa-regular fa-calendar"></i>
        <div class="outline-list-text">
          <div class="title">${esc(o.title)}</div>
          <div class="date">${esc(o.date || o.updated_at.slice(0, 10))}</div>
        </div>
        <button type="button" class="icon-btn btn-del" data-del="${esc(o.id)}" title="삭제"><i class="fa-solid fa-trash-can"></i></button>
      </div>`).join("")
    : '<p class="small text-muted p-2">저장된 목차가 없습니다.</p>';

  list.querySelectorAll(".outline-list-item").forEach((item) => {
    item.addEventListener("click", (e) => {
      if (e.target.closest(".btn-del")) return;
      loadOutline(item.dataset.id).catch((err) => notify(err.message, { type: "danger" }));
    });
  });
  list.querySelectorAll(".btn-del").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm("이 목차를 삭제할까요?")) return;
      try {
        await getJson(`/api/outlines/${btn.dataset.del}`, { method: "DELETE" });
      } catch (err) {
        notify(`삭제하지 못했습니다: ${err.message}`, { type: "danger" });
        return;
      }
      if (document.getElementById("outline-id").value === btn.dataset.del) newOutline();
      notify("삭제되었습니다.", { type: "success" });
      loadOutlineList();
    });
  });
}

function resetPanels() {
  setStatus("");
  document.getElementById("outline-validation").hidden = true;
}

async function loadOutline(id) {
  const data = await getJson(`/api/outlines/${id}`);
  document.getElementById("outline-id").value = data.id;
  document.getElementById("outline-form-title").textContent = data.title;
  currentFields = {};
  schema?.fields.forEach((f) => { currentFields[f.field] = ""; });
  Object.assign(currentFields, data.fields || {});  // 예전(35필드) 목차도 그대로 열린다
  currentMeta = { ...(data.meta || {}) };
  resetPanels();
  renderFields();
  renderMeta(data.warnings || []);
  document.querySelectorAll(".outline-list-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.id === id);
  });
  notify(`"${data.title}" 불러옴`, { type: "info" });
}

function newOutline() {
  document.getElementById("outline-id").value = "";
  document.getElementById("outline-form-title").textContent = "새 목차";
  currentFields = {};
  schema?.fields.forEach((f) => { currentFields[f.field] = ""; });
  currentMeta = {};
  resetPanels();
  renderFields();
  renderMeta();
  document.querySelectorAll(".outline-list-item").forEach((el) => el.classList.remove("active"));
}

async function saveOutline() {
  const id = document.getElementById("outline-id").value || null;
  const data = await getJson("/api/outlines", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      id,
      title: currentFields.F_날짜 || "새 목차",
      date: currentFields.F_날짜 || "",
      fields: currentFields,
      meta: currentMeta,
    }),
  });
  document.getElementById("outline-id").value = data.id;
  document.getElementById("outline-form-title").textContent = data.title;
  currentMeta = { ...(data.meta || {}) };   // 서버가 정규화한 그림 경로
  renderMeta(data.warnings || []);
  notify(`저장됨: ${data.title}`, { type: "success" });
  (data.warnings || []).forEach((w) => notify(w, { type: "warning" }));
  loadOutlineList();
}

/* ── 버튼 연결 ───────────────────────────────────────── */

function bind(id, fn, busyText) {
  const btn = document.getElementById(id);
  if (!btn) return;
  btn.addEventListener("click", async () => {
    const html = btn.innerHTML;
    btn.disabled = true;
    if (busyText) btn.innerHTML = `<span class="spinner-border spinner-border-sm me-1"></span>${busyText}`;
    try { await fn(); } catch (e) { notify(e.message, { type: "danger" }); }
    finally { btn.disabled = false; btn.innerHTML = html; }
  });
}

bind("outline-btn-new", async () => newOutline());
bind("outline-btn-save", saveOutline);
bind("outline-btn-prev", prefillPrevious, "읽는 중…");
bind("outline-btn-meditation", prefillMeditation, "읽는 중…");
bind("outline-btn-xlsx", prefillXlsx, "읽는 중…");
bind("outline-btn-validate", validateOutline, "검증 중…");
bind("outline-btn-load-sample", async () => {
  if (!schema) return;
  const samples = Object.fromEntries(schema.fields.filter((f) => f.sample).map((f) => [f.field, f.sample]));
  notify(applySummary(applyValues(samples, "샘플 불러오기")), { type: "info" });
});

renderMeta();
Promise.all([loadSchema(), loadOutlineList()]).catch((e) => notify(e.message, { type: "danger" }));
