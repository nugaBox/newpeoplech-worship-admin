/** 예배 대시보드 — 예배 중 실행용 작은 창 (843×330 기준) */

(function () {
  const QS = window.QuickStartCore;
  const OUTLINE_STORAGE_KEY = "dashboard.outline";
  const OUTLINE_REMEMBER_MS = 7 * 24 * 60 * 60 * 1000;
  const DONE_PREFIX = "dashboard.done.";

  const INPUTS = { hymn: "dash-hymn-num", responsive: "dash-responsive-num" };
  const TYPE_TO_KIND = { hymn_lib: "hymn", responsive_lib: "responsive" };

  const msgEl = document.getElementById("dash-msg");
  const candEl = document.getElementById("dash-candidates");
  const outlineSelect = document.getElementById("dash-outline");
  const orderEl = document.getElementById("dash-order");

  let orderGroups = [];
  try {
    orderGroups = JSON.parse(document.getElementById("dash-order-groups")?.textContent || "[]");
  } catch {
    orderGroups = [];
  }

  // ── 알림: 안내/성공은 우측 상태 칸에, 경고·오류는 토스트도 같이 ─────────
  const toastNotify = window.notify;
  window.notify = function dashboardNotify(message, options = {}) {
    const text = String(message ?? "").trim();
    if (!text) return;
    const type = options.type || (options.error ? "danger" : "info");
    if (msgEl) {
      msgEl.innerHTML = `<span class="dash-msg-text">${QS.escapeHtml(text)}</span>`;
      msgEl.title = text;
      msgEl.className = `dash-msg is-${type}`;
    }
    if (type === "danger" || type === "warning") toastNotify(text, options);
  };

  // ── 후보 선택 (매칭 파일이 여러 개) — '이번 주 순서' 자리를 덮는다 ──────────
  const UNITS = { hymn: "장", responsive: "번" };

  function closeCandidates() {
    QS.hideCandidates(candEl);
  }

  /** 파일 확장자로 짧은 설명: ppsx → 슬라이드쇼, pptx → 편집 파일 */
  function candidateMeta(name) {
    const ext = (String(name).match(/\.([A-Za-z0-9]+)$/)?.[1] || "").toLowerCase();
    if (ext === "ppsx" || ext === "pps" || ext === "ppsm") return "슬라이드쇼";
    if (ext === "pptx" || ext === "ppt" || ext === "pptm") return "편집 파일";
    return ext ? ext.toUpperCase() : "파일";
  }

  function openCandidates(kind, number, message, candidates, onDone) {
    const label = QS.KINDS[kind]?.label || "";
    const title = label
      ? `${label} ${number}${UNITS[kind] || ""} 파일이 ${candidates.length}개 있습니다. 띄울 파일을 고르세요.`
      : message;
    candEl.innerHTML = `
      <div class="dash-cand-head">
        <p class="dash-cand-title" title="${QS.escapeHtml(message || title)}">${QS.escapeHtml(title)}</p>
        <button type="button" class="dash-cand-cancel">취소</button>
      </div>
      <div class="dash-cand-list">
        ${candidates.map((name) => `
          <button type="button" class="dash-cand" data-file="${QS.escapeHtml(name)}" title="${QS.escapeHtml(name)}">
            <i class="fa-solid fa-display"></i>
            <span class="dash-cand-text">
              <span class="dash-cand-name">${QS.escapeHtml(name)}</span>
              <span class="dash-cand-meta">${QS.escapeHtml(candidateMeta(name))}</span>
            </span>
          </button>`).join("")}
      </div>`;
    candEl.hidden = false;
    candEl.querySelector(".dash-cand-cancel")?.addEventListener("click", () => {
      closeCandidates();
      notify("파일 고르기를 취소했습니다.", { type: "info" });
    });
    candEl.querySelectorAll(".dash-cand").forEach((btn) => {
      btn.addEventListener("click", async () => {
        closeCandidates();
        const result = await QS.runNumber(kind, number, { filename: btn.dataset.file });
        if (result.status === "success") onDone?.();
      });
    });
    candEl.querySelector(".dash-cand")?.focus();
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !candEl.hidden) closeCandidates();
  });

  // ── 번호 실행 ──────────────────────────────────────────────────────
  async function runKind(kind, number, { filename = null, fromRecent = false, onDone = null } = {}) {
    closeCandidates();
    const input = document.getElementById(INPUTS[kind]);
    if (input) input.value = number || "";
    if (!number) {
      notify(QS.KINDS[kind].emptyMessage, { type: "warning" });
      input?.focus();
      return;
    }
    const result = await QS.runNumber(kind, number, { filename, fromRecent });
    if (result.status === "candidates") {
      openCandidates(kind, result.number, result.message, result.candidates, onDone);
      return;
    }
    if (result.status === "success") onDone?.();
  }

  Object.keys(INPUTS).forEach((kind) => {
    document.getElementById(`dash-${kind}-form`)?.addEventListener("submit", (e) => {
      e.preventDefault();
      const input = document.getElementById(INPUTS[kind]);
      runKind(kind, QS.normalizeNumber(input?.value)).then(() => input?.select());
    });
  });

  // ── 성경 ──────────────────────────────────────────────────────────
  async function runScripture(reference, onDone) {
    closeCandidates();
    const result = await QS.runScripture(reference);
    if (result.status === "success") onDone?.();
  }

  document.getElementById("dash-scripture-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const input = document.getElementById("dash-scripture-ref");
    runScripture(input?.value).then(() => input?.select());
  });

  // ── OBS + Snaz ────────────────────────────────────────────────────
  const broadcastBtns = document.querySelectorAll(".dash-broadcast[data-broadcast-slot]");

  /** 이번 주일(오늘이 주일이면 오늘) YYYYMMDD — 서버 obs_scenes.this_sunday 와 같은 규칙 */
  function thisSundayYmd() {
    const d = new Date();
    d.setDate(d.getDate() + ((7 - d.getDay()) % 7));
    return `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(d.getDate()).padStart(2, "0")}`;
  }

  broadcastBtns.forEach((btn) => {
    const sub = btn.querySelector(".dash-broadcast-sub");
    if (sub?.dataset.defaultSub) sub.textContent = sub.dataset.defaultSub.replace("{ymd}", thisSundayYmd());
  });

  /** 실행 결과를 누른 버튼의 작은 글씨에 한 줄로 (전체 내용은 툴팁) */
  function showBroadcastResult(btn, programs) {
    const sub = btn.querySelector(".dash-broadcast-sub");
    if (!sub || !programs.length) return;
    const failed = programs.filter((p) => p.status === "failed");
    const shown = failed.length ? failed : programs;
    sub.textContent = shown.map((p) => p.message).join(" / ");
    sub.title = programs.map((p) => `${p.label}: ${p.message}`).join("\n");
    sub.className = `dash-broadcast-sub ${failed.length ? "is-failed" : "is-success"}`;
  }

  broadcastBtns.forEach((btn) => btn.addEventListener("click", async () => {
    broadcastBtns.forEach((b) => { b.disabled = true; });
    try {
      const result = await QS.runBroadcast(btn.dataset.broadcastSlot);
      showBroadcastResult(btn, result.programs);
    } finally {
      broadcastBtns.forEach((b) => { b.disabled = false; });
    }
  }));

  // ── 이번 주 순서 ──────────────────────────────────────────────────
  /** "2026년 6월 21일" / "2026-06-21" → Date (자정) */
  function parseOutlineDate(text) {
    const m = String(text || "").match(/(\d{4})\D+(\d{1,2})\D+(\d{1,2})/);
    if (!m) return null;
    const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    return Number.isNaN(d.getTime()) ? null : d;
  }

  /** 오늘 이후 가장 가까운 날짜(이번 주일), 없으면 가장 최근 지난 날짜 */
  function pickDefaultOutline(outlines) {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    let upcoming = null;
    let past = null;
    outlines.forEach((o) => {
      const d = parseOutlineDate(o.date || o.title || o.fields?.F_날짜);
      if (!d) return;
      if (d >= today) {
        if (!upcoming || d < upcoming.d) upcoming = { o, d };
      } else if (!past || d > past.d) {
        past = { o, d };
      }
    });
    return (upcoming || past)?.o || outlines[0] || null;
  }

  function loadRemembered() {
    try {
      const saved = JSON.parse(localStorage.getItem(OUTLINE_STORAGE_KEY) || "null");
      if (saved?.id && Date.now() - Number(saved.at || 0) < OUTLINE_REMEMBER_MS) return saved.id;
    } catch {
      // 무시
    }
    return null;
  }

  function remember(id) {
    try {
      localStorage.setItem(OUTLINE_STORAGE_KEY, JSON.stringify({ id, at: Date.now() }));
    } catch {
      // 무시
    }
  }

  function loadDone(outlineId) {
    try {
      return new Set(JSON.parse(sessionStorage.getItem(DONE_PREFIX + outlineId) || "[]"));
    } catch {
      return new Set();
    }
  }

  function markDone(outlineId, key) {
    const done = loadDone(outlineId);
    done.add(key);
    try {
      sessionStorage.setItem(DONE_PREFIX + outlineId, JSON.stringify([...done]));
    } catch {
      // 무시
    }
    orderEl.querySelector(`[data-key="${CSS.escape(key)}"]`)?.classList.add("is-done");
    markNext();
  }

  /** 아직 안 켠 첫 순서에 초록 테두리 */
  function markNext() {
    const steps = [...orderEl.querySelectorAll(".dash-step")];
    steps.forEach((el) => el.classList.remove("is-next"));
    const next = steps.find((el) => !el.classList.contains("is-done"));
    next?.classList.add("is-next");
    next?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  /**
   * 목차 값에서 실행할 번호 뽑기.
   * - "382장, 397장" → [382, 397] / "35번" → [35]
   * - 괄호 안은 무시: "382장(통 436장)" → [382]
   * - 장·번이 붙은 숫자가 있으면 그것만, 없으면 1~3자리 단독 숫자만 (4자리 "1294" 는 쪼개지 않고 버림)
   * - "35-1번" 같은 가지 번호는 앞 번호(35)로 실행한다. 실행 API가 정수 번호만 받기 때문 —
   *   화면에는 원래 표기("35-1번")를 그대로 보여 주고 툴팁에 "35번으로 찾습니다"를 적는다.
   * 반환: [{ number, text }] (text = 화면 표기)
   */
  function extractNumbers(value, suffix) {
    const text = String(value || "").replace(/[(\[（［][^)\]）］]*[)\]）］]/g, " ");
    const withSuffix = [...text.matchAll(new RegExp(`(?<!\\d)(\\d{1,3})(\\s*-\\s*\\d+)?\\s*${suffix}`, "g"))]
      .map((m) => ({ number: Number(m[1]), text: `${m[1]}${m[2] ? m[2].replace(/\s+/g, "") : ""}${suffix}` }));
    const items = withSuffix.length
      ? withSuffix
      : [...text.matchAll(/(?<![\d-])(\d{1,3})(\s*-\s*\d+)?(?![\d])/g)]
        .map((m) => ({ number: Number(m[1]), text: `${m[1]}${m[2] ? m[2].replace(/\s+/g, "") : ""}${suffix}` }));
    return items.filter((item) => item.number > 0);
  }

  /** "마태복음 6장 9~13절" → "마태복음 6:9-13" (표시용) */
  function shortReference(value) {
    return String(value || "")
      .replace(/(\d+)\s*장\s*(\d+)/g, "$1:$2")
      .replace(/\s*[~～]\s*/g, "-")
      .replace(/\s*절/g, "")
      .replace(/\s*장$/, "장")
      .trim();
  }

  function buildButtons(group, fields) {
    const buttons = [];
    group.items.forEach((item) => {
      const value = String(fields?.[item.field] ?? "").trim();
      if (!value) return;
      if (item.type === "scripture") {
        buttons.push({ key: `${group.key}:${item.field}`, type: "scripture", label: item.label, value, display: shortReference(value) });
        return;
      }
      const kind = TYPE_TO_KIND[item.type];
      if (!kind) return;
      const suffix = kind === "responsive" ? "번" : "장";
      let numbers = extractNumbers(value, suffix);
      if (kind === "responsive") numbers = numbers.slice(0, 1);
      numbers.forEach((n, i) => {
        const branch = n.text !== `${n.number}${suffix}`;
        buttons.push({
          key: `${group.key}:${item.field}:${i}`,
          type: kind,
          label: item.label,
          number: n.number,
          display: n.text,
          note: `${value}${branch ? ` — ${n.number}${suffix}으로 찾습니다` : ""}`,
        });
      });
    });
    return buttons;
  }

  function renderOrder(outline) {
    if (!outline) {
      orderEl.innerHTML = `<p class="dash-order-empty">저장된 목차가 없습니다. 관리자 화면의 목차 관리에서 이번 주 순서를 저장해 주세요.</p>`;
      return;
    }
    const done = loadDone(outline.id);
    const filled = orderGroups
      .map((group) => ({ group, buttons: buildButtons(group, outline.fields) }))
      .filter((g) => g.buttons.length);
    // 구역이 하나뿐이면 구역 이름은 생략, 둘 이상이면 칩 앞에 작게 (두 번째부터 세로선)
    const html = filled.map(({ group, buttons }, gi) => {
      const groupLabel = filled.length > 1
        ? `<span class="dash-group-label${gi ? " has-divider" : ""}">${QS.escapeHtml(group.label)}</span>`
        : "";
      return `${groupLabel}
        ${buttons.map((b) => `
          <button type="button" class="dash-step${done.has(b.key) ? " is-done" : ""}" data-key="${QS.escapeHtml(b.key)}"
            data-type="${b.type}" data-number="${b.number || ""}" data-value="${QS.escapeHtml(b.value || "")}"
            title="${QS.escapeHtml(`${group.label} ${b.label}: ${b.note || b.value || b.display}`)}">
            <span class="dash-step-label">${QS.escapeHtml(b.label)}<i class="fa-solid fa-check dash-step-done"></i></span>
            <span class="dash-step-value">${QS.escapeHtml(b.display)}</span>
          </button>`).join("")}`;
    }).join("");
    orderEl.innerHTML = html || `<p class="dash-order-empty">이 목차에는 바로 켤 찬송·교독문·본문이 비어 있습니다.</p>`;

    markNext();
    orderEl.querySelectorAll(".dash-step").forEach((btn) => {
      btn.addEventListener("click", () => {
        const onDone = () => markDone(outline.id, btn.dataset.key);
        if (btn.dataset.type === "scripture") {
          const input = document.getElementById("dash-scripture-ref");
          if (input) input.value = btn.dataset.value;
          runScripture(btn.dataset.value, onDone);
        } else {
          runKind(btn.dataset.type, Number(btn.dataset.number), { onDone });
        }
      });
    });
  }

  async function fetchJson(url) {
    const res = await fetch(url);
    let data = {};
    try {
      data = await res.json();
    } catch {
      // 무시
    }
    if (!res.ok) throw new Error(QS.apiError(data, "목차를 불러오지 못했습니다."));
    return data;
  }

  async function selectOutline(id) {
    if (!id) {
      renderOrder(null);
      return;
    }
    try {
      renderOrder(await fetchJson(`/api/outlines/${encodeURIComponent(id)}`));
    } catch (err) {
      orderEl.innerHTML = `<p class="dash-order-empty is-error">${QS.escapeHtml(err.message)}</p>`;
    }
  }

  async function loadOutlines() {
    try {
      const data = await fetchJson("/api/outlines");
      const outlines = data.outlines || [];
      if (!outlines.length) {
        outlineSelect.innerHTML = `<option value="">저장된 목차 없음</option>`;
        renderOrder(null);
        return;
      }
      const fallback = pickDefaultOutline(outlines);
      const rememberedId = loadRemembered();
      const current = outlines.find((o) => o.id === (outlineSelect.value || rememberedId)) || fallback;
      const sorted = [...outlines].sort((a, b) => {
        const da = parseOutlineDate(a.date || a.title)?.getTime() || 0;
        const db = parseOutlineDate(b.date || b.title)?.getTime() || 0;
        return db - da;
      });
      outlineSelect.innerHTML = sorted.map((o) => `
        <option value="${QS.escapeHtml(o.id)}">${QS.escapeHtml(o.title || o.date || o.id)}</option>`).join("");
      outlineSelect.value = current.id;
      await selectOutline(current.id);
    } catch (err) {
      outlineSelect.innerHTML = `<option value="">목차 불러오기 실패</option>`;
      orderEl.innerHTML = `<p class="dash-order-empty is-error">${QS.escapeHtml(err.message)}</p>`;
    }
  }

  // 칩 줄은 가로로만 넘친다 — 마우스 휠(세로)도 가로로 굴린다
  orderEl.addEventListener("wheel", (e) => {
    if (Math.abs(e.deltaY) <= Math.abs(e.deltaX) || orderEl.scrollWidth <= orderEl.clientWidth) return;
    orderEl.scrollLeft += e.deltaY;
    e.preventDefault();
  }, { passive: false });

  outlineSelect?.addEventListener("change", () => {
    remember(outlineSelect.value);
    selectOutline(outlineSelect.value);
  });

  document.getElementById("dash-outline-reload")?.addEventListener("click", () => {
    loadOutlines().then(() => notify("목차를 다시 불러왔습니다.", { type: "info" }));
  });

  loadOutlines();
  document.getElementById("dash-hymn-num")?.focus();
})();
