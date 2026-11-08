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

function needsTextarea(spec, val) {
  return spec.multiline || spec.multipara || /[\^\\\n]/.test(val) || val.length > 60;
}

/* ── 렌더링 ─────────────────────────────────────────── */

function groupCount(group) {
  const usable = group.fields.filter((n) => fieldSpec(n)?.in_template);
  const filled = usable.filter((n) => (currentFields[n] || "").trim()).length;
  return `${filled}/${usable.length}`;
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
    <label for="${id}">${esc(spec.label)} ${req}<span class="fname">${esc(spec.field)}</span></label>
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
    return `<div class="accordion-item" data-group="${esc(g.key)}">
      <h2 class="accordion-header">
        <button class="accordion-button${open ? "" : " collapsed"}" type="button" data-bs-toggle="collapse"
          data-bs-target="#og-${i}" aria-expanded="${open}">
          <span>${esc(g.label)}</span><span class="group-count" data-count="${esc(g.key)}">${groupCount(g)}</span>
        </button>
      </h2>
      <div id="og-${i}" class="accordion-collapse collapse${open ? " show" : ""}" data-group-key="${esc(g.key)}">
        <div class="accordion-body"><div class="outline-fields-grid">${specs.map(renderField).join("")}</div></div>
      </div>
    </div>`;
  }).join("");

  acc.querySelectorAll(".accordion-collapse").forEach((el) => {
    el.addEventListener("shown.bs.collapse", () => openGroups.add(el.dataset.groupKey));
    el.addEventListener("hidden.bs.collapse", () => openGroups.delete(el.dataset.groupKey));
  });
  acc.querySelectorAll("[data-field]").forEach((el) => {
    el.addEventListener("input", () => {
      currentFields[el.dataset.field] = el.value;
      const g = schema.group_list.find((x) => x.fields.includes(el.dataset.field));
      const badge = g && acc.querySelector(`[data-count="${CSS.escape(g.key)}"]`);
      if (badge) badge.textContent = groupCount(g);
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
    const preview = conflicts.slice(0, 8).map((k) => fieldSpec(k)?.label || k).join(", ");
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
  return names.map((n) => `<code title="${esc(n)}">${esc(fieldSpec(n)?.label || n)}</code>`).join(" ");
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
  const r = applyValues(data.fields, "지난주 불러오기");
  const unrestoredCarry = data.unrestored.filter((n) => fieldSpec(n)?.required && !data.fields[n]
    && !data.cleared.includes(n));
  setStatus(`
    <strong>지난주 불러오기</strong> — <span class="path">${esc(data.source)}</span>${data.source_kind === "pdf" ? " (PDF)" : ""}<br>
    ${applySummary(r)}
    <div class="mt-1"><span class="lv-tag">승계</span> 원고에 안 적히는 값만 지난주 그대로 넣었습니다: ${data.carried.length ? labels(data.carried) : "없음"}</div>
    <div class="mt-1"><span class="lv-tag">계산</span> 날짜·주차·호수·성경문제 호수 +1, 인용글 번호 +1, 지난주 차주기도자 → 이번 주 기도자: ${data.suggested.length ? labels(data.suggested) : "없음"}</div>
    <div class="mt-1"><span class="lv-tag">비움</span> 매주 바뀌는 값은 원고로 새로 넣도록 비웠습니다: ${data.cleared.length ? labels(data.cleared) : "없음"}</div>
    ${unrestoredCarry.length ? `<div class="mt-1">지난주 파일에서 값이 안 나온 칸: ${labels(unrestoredCarry)}</div>` : ""}
    ${data.notes.map((n) => `<div class="mt-1">${esc(n)}</div>`).join("")}`,
  data.skipped.length || data.source_kind === "pdf" ? "warn" : "info");
}

/* ── 1분 묵상 불러오기 ───────────────────────────────── */

function renderImageChoice(cands) {
  if (!cands.length) return `<div class="mt-1">콰이어트툰 그림이 없습니다 (같은 폴더의 YYMMDD.png/jpg).</div>`;
  if (cands.length === 1) {
    currentMeta.meditation_image = cands[0];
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
    el.addEventListener("change", () => { currentMeta.meditation_image = el.value; });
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
      ${fieldSpec(i.field) ? `<a href="#" data-goto="${esc(i.field)}">${esc(fieldSpec(i.field).label)}</a>` : esc(i.field)}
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
        <div>
          <div>${esc(o.title)}</div>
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
  notify(`저장됨: ${data.title}`, { type: "success" });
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

Promise.all([loadSchema(), loadOutlineList()]).catch((e) => notify(e.message, { type: "danger" }));
