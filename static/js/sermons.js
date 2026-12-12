/** 설교 원고 찾기 — 제목·본문 표기만 보여 주고, 원고는 이 PC에서 연다. */

(() => {
  const $ = (id) => document.getElementById(id);
  // 속성값(title·data-path)에도 쓰므로 따옴표까지 바꾼다(전역 escapeHtml은 파일마다 달라 따옴표를 안 바꾸는 것도 있다)
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
  const toast = (msg, variant) => (window.showToast ? window.showToast(msg, variant) : alert(msg));

  let searching = false;

  async function errorMessage(res, fallback) {
    try {
      const data = await res.json();
      if (typeof data.detail === "string") return data.detail;
      if (Array.isArray(data.detail) && data.detail[0]?.msg) return data.detail[0].msg;
    } catch {
      /* 본문이 JSON이 아니면 기본 문구 */
    }
    return `${fallback} (HTTP ${res.status})`;
  }

  function formatTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    const today = new Date();
    const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
    if (d.toDateString() === today.toDateString()) return hm;
    return `${d.getMonth() + 1}/${d.getDate()} ${hm}`;
  }

  function formatDate(iso) {
    if (!iso) return "";
    return iso.slice(0, 10).replaceAll("-", ".");
  }

  function renderStatus(s) {
    const n = (v) => Number(v || 0).toLocaleString("ko-KR");
    const parts = [`원고 ${n(s.total)}개`, `본문 표기 ${n(s.with_reference)}개`];
    if (s.errors) parts.push(`읽지 못함 ${n(s.errors)}개`);
    parts.push(s.last_scan ? `마지막 확인 ${formatTime(s.last_scan)}` : "아직 훑지 않음");
    if (s.scanning) parts.push("지금 읽는 중");
    $("sermon-status-text").textContent = parts.join(" · ");
    $("sermon-status-text").title = s.root ? `원고 폴더: ${s.root}` : "";
  }

  async function loadStatus() {
    try {
      const res = await fetch("/api/sermons/status");
      if (!res.ok) throw new Error(await errorMessage(res, "색인 상태를 불러오지 못했습니다."));
      renderStatus(await res.json());
    } catch (err) {
      $("sermon-status-text").textContent = err.message || "색인 상태를 불러오지 못했습니다.";
    }
  }

  async function refreshIndex() {
    const btn = $("sermon-btn-refresh");
    const icon = $("sermon-refresh-icon");
    btn.disabled = true;
    icon.classList.add("fa-spin");
    $("sermon-status-text").textContent = "원고 폴더를 다시 읽는 중…";
    try {
      const res = await fetch("/api/sermons/refresh", { method: "POST" });
      if (!res.ok) throw new Error(await errorMessage(res, "원고 폴더를 다시 읽지 못했습니다."));
      const r = await res.json();
      const changed = r.added + r.updated + r.removed;
      toast(changed
        ? `다시 읽었습니다: 새 원고 ${r.added}개, 바뀜 ${r.updated}개, 없어짐 ${r.removed}개`
        : "다시 읽었습니다. 바뀐 원고가 없습니다.", "success");
    } catch (err) {
      toast(err.message, "danger");
    } finally {
      btn.disabled = false;
      icon.classList.remove("fa-spin");
      loadStatus();
    }
  }

  function showEmpty(message, isError = false) {
    $("sermon-list").innerHTML = "";
    const box = $("sermon-empty");
    box.classList.remove("d-none");
    box.classList.toggle("is-error", isError);
    box.querySelector("i").className = isError ? "fa-solid fa-circle-exclamation" : "fa-regular fa-file-lines";
    box.querySelector("p").textContent = message;
  }

  function renderResults(data, q) {
    const understood = $("sermon-understood");
    let line = "";
    if (data.note) line = data.note;
    else if (data.reference) line = `본문: ${data.reference}로 찾았습니다.`;
    else if (data.query) line = `제목: '${data.query}'(으)로 찾았습니다.`;
    understood.textContent = line;
    understood.classList.toggle("d-none", !line);

    const items = data.results || [];
    $("sermon-count").textContent = data.total > items.length
      ? `${data.total.toLocaleString("ko-KR")}개 중 ${items.length}개`
      : `${items.length}개`;

    if (!items.length) {
      showEmpty(data.note ? "찾은 원고가 없습니다." : `'${q}'에 맞는 원고가 없습니다. 제목 일부나 본문 표기(예: 요 3:16)로 다시 찾아 보세요.`);
      return;
    }
    $("sermon-empty").classList.add("d-none");
    $("sermon-list").innerHTML = items.map((it) => {
      const ref = it.reference ? `<span class="sermon-chip"><i class="fa-solid fa-book-bible"></i>${esc(it.reference)}</span>` : "";
      const warn = it.error ? `<span class="sermon-chip is-warn" title="${esc(it.error)}">파일명으로만 색인</span>` : "";
      const meta = [it.folder || "(원고 폴더 맨 위)", formatDate(it.modified)].filter(Boolean).map(esc).join(" · ");
      return `<li class="sermon-row" data-path="${esc(it.path)}">
        <div class="sermon-main">
          <div class="sermon-title-line">
            <span class="sermon-title">${esc(it.title || it.name)}</span>${ref}${warn}
          </div>
          <div class="sermon-meta" title="${esc(it.path)}"><i class="fa-regular fa-folder"></i>${meta}</div>
        </div>
        <div class="sermon-actions">
          <button type="button" class="btn-accent btn-sm sermon-open" data-target="file"><i class="fa-solid fa-arrow-up-right-from-square"></i>열기</button>
          <button type="button" class="btn-ghost btn-sm sermon-open" data-target="folder"><i class="fa-regular fa-folder-open"></i>폴더</button>
        </div>
      </li>`;
    }).join("");
  }

  async function runSearch(pushUrl = true) {
    const q = $("sermon-q").value.trim();
    const folder = $("sermon-folder").value.trim();
    if (!q) {
      toast("찾을 제목이나 본문을 입력해 주세요.", "warning");
      $("sermon-q").focus();
      return;
    }
    if (searching) return;
    searching = true;
    const btn = $("sermon-btn-search");
    btn.disabled = true;

    const params = new URLSearchParams({ q });
    if (folder) params.set("folder", folder);
    if (pushUrl) history.replaceState(null, "", `/sermons?${params}`);

    try {
      params.set("limit", "50");
      const res = await fetch(`/api/sermons/search?${params}`);
      if (!res.ok) throw new Error(await errorMessage(res, "원고를 찾지 못했습니다."));
      renderResults(await res.json(), q);
    } catch (err) {
      $("sermon-understood").classList.add("d-none");
      $("sermon-count").textContent = "";
      showEmpty(err.message || "원고를 찾는 중 오류가 났습니다.", true);
    } finally {
      searching = false;
      btn.disabled = false;
    }
  }

  async function openItem(button) {
    const row = button.closest(".sermon-row");
    if (!row) return;
    button.disabled = true;
    try {
      const res = await fetch("/api/sermons/open", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: row.dataset.path, target: button.dataset.target }),
      });
      if (!res.ok) throw new Error(await errorMessage(res, "원고를 열지 못했습니다."));
      const data = await res.json();
      toast(data.message, "success");
    } catch (err) {
      toast(err.message, "danger");
    } finally {
      button.disabled = false;
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    $("sermon-form").addEventListener("submit", (e) => {
      e.preventDefault();
      runSearch();
    });
    $("sermon-btn-refresh").addEventListener("click", refreshIndex);
    $("sermon-list").addEventListener("click", (e) => {
      const btn = e.target.closest(".sermon-open");
      if (btn) openItem(btn);
    });

    const params = new URLSearchParams(location.search);
    $("sermon-q").value = params.get("q") || "";
    $("sermon-folder").value = params.get("folder") || "";
    loadStatus();
    if ($("sermon-q").value.trim()) runSearch(false);
    else $("sermon-q").focus();
  });
})();
