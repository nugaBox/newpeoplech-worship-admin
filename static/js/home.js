/** 홈 — 빠른 시작, 즐겨찾기 */

const SCRIPTURE_DIVIDER_VALUES = new Set(["__ot__", "__nt__"]);
const scriptureStructureCache = new Map();

function resetQuickInput(inputId) {
  const input = document.getElementById(inputId);
  if (!input) return;
  input.value = "";
  input.focus();
}

function resetSelect(selectId, placeholder) {
  const select = document.getElementById(selectId);
  if (!select) return;
  select.innerHTML = `<option value="" disabled selected hidden>${placeholder}</option>`;
  select.disabled = true;
}

function resetScriptureForm() {
  const book = document.getElementById("quick-scripture-book");
  if (book) book.selectedIndex = 0;
  resetSelect("quick-scripture-chapter", "장");
  resetSelect("quick-scripture-verse", "절");
  book?.focus();
}

function fillSelectOptions(select, placeholder, values) {
  if (!select) return;
  const options = [`<option value="" disabled selected hidden>${placeholder}</option>`];
  values.forEach((value) => {
    options.push(`<option value="${value}">${value}</option>`);
  });
  select.innerHTML = options.join("");
  if (values.length > 0) {
    select.disabled = false;
    select.removeAttribute("disabled");
  } else {
    select.disabled = true;
  }
}

function getScriptureStructureFromPage() {
  if (window.__scriptureStructure) return window.__scriptureStructure;
  const el = document.getElementById("scripture-structure-data");
  if (!el?.textContent?.trim()) {
    window.__scriptureStructure = {};
    return window.__scriptureStructure;
  }
  try {
    window.__scriptureStructure = JSON.parse(el.textContent);
  } catch {
    window.__scriptureStructure = {};
  }
  return window.__scriptureStructure;
}

function getBookChapters(bookAbbr) {
  if (scriptureStructureCache.has(bookAbbr)) {
    return scriptureStructureCache.get(bookAbbr);
  }
  const all = getScriptureStructureFromPage();
  const chapters = all?.[bookAbbr];
  if (chapters?.length) {
    scriptureStructureCache.set(bookAbbr, chapters);
    return chapters;
  }
  return null;
}

async function loadBookStructure(bookAbbr) {
  const cached = getBookChapters(bookAbbr);
  if (cached) return cached;

  const res = await fetch(`/api/scripture/structure?book=${encodeURIComponent(bookAbbr)}`);
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.detail || "성경 구조를 불러오지 못했습니다.");
  }
  scriptureStructureCache.set(bookAbbr, data.chapters);
  return data.chapters;
}

async function onScriptureBookChange() {
  const book = document.getElementById("quick-scripture-book");
  const chapterSelect = document.getElementById("quick-scripture-chapter");
  const bookValue = book?.value || "";

  resetSelect("quick-scripture-chapter", "장");
  resetSelect("quick-scripture-verse", "절");

  if (!bookValue || SCRIPTURE_DIVIDER_VALUES.has(bookValue)) return;

  try {
    let chapters = getBookChapters(bookValue);
    if (!chapters) {
      chapters = await loadBookStructure(bookValue);
    }
    if (!chapters?.length) {
      notify("성경 장·절 정보가 없습니다. 서버를 재시작해 주세요.", { type: "danger" });
      return;
    }
    fillSelectOptions(
      chapterSelect,
      "장",
      chapters.map((item) => item.chapter),
    );
  } catch (err) {
    notify(err.message, { type: "danger" });
  }
}

function onScriptureChapterChange() {
  const book = document.getElementById("quick-scripture-book")?.value;
  const chapter = Number(document.getElementById("quick-scripture-chapter")?.value);
  const verseSelect = document.getElementById("quick-scripture-verse");
  resetSelect("quick-scripture-verse", "절");

  if (!book || !chapter || SCRIPTURE_DIVIDER_VALUES.has(book)) return;
  const chapters = getBookChapters(book) || scriptureStructureCache.get(book) || [];
  const found = chapters.find((item) => Number(item.chapter) === chapter);
  if (!found) return;

  const verses = Array.from({ length: found.max_verse }, (_, i) => i + 1);
  fillSelectOptions(verseSelect, "절", verses);
}

async function runQuickStart(endpoint, inputId, emptyMessage) {
  const input = document.getElementById(inputId);
  const number = Number(input?.value);
  if (!number || number < 1) {
    notify(emptyMessage, { type: "warning" });
    input?.focus();
    return;
  }

  notify(`${number}장 화면출력 중...`, { type: "info" });
  try {
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ number }),
    });
    const data = await res.json();
    if (!res.ok) {
      if (res.status === 404) {
        notify("해당 파일이 없습니다.", { type: "danger" });
        return;
      }
      notify(data.detail || "실행 실패", { type: "danger" });
      return;
    }
    notify(`${data.message} (${data.file_name})`, { type: "success" });
    input?.select();
  } catch {
    notify("실행 중 오류가 발생했습니다.", { type: "danger" });
  }
}

function buildScriptureReference() {
  const book = document.getElementById("quick-scripture-book");
  const chapterSelect = document.getElementById("quick-scripture-chapter");
  const verseSelect = document.getElementById("quick-scripture-verse");
  const bookValue = book?.value || "";
  const chapter = Number(chapterSelect?.value);
  const verse = Number(verseSelect?.value);

  if (!bookValue || SCRIPTURE_DIVIDER_VALUES.has(bookValue)) {
    notify("성경을 다시 선택해주세요.", { type: "warning" });
    book?.focus();
    return null;
  }
  if (!chapter) {
    notify("장을 선택하세요.", { type: "warning" });
    chapterSelect?.focus();
    return null;
  }
  if (!verse) {
    notify("절을 선택하세요.", { type: "warning" });
    verseSelect?.focus();
    return null;
  }

  return `${bookValue} ${chapter}:${verse}`;
}

async function runScriptureQuickStart() {
  const reference = buildScriptureReference();
  if (!reference) return;

  notify(`${reference} 성경 PPT 생성 중...`, { type: "info" });
  try {
    const res = await fetch("/api/quick-start/scripture", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reference }),
    });
    const data = await res.json();
    if (!res.ok) {
      notify(data.detail || "실행 실패", { type: "danger" });
      return;
    }
    notify(`${data.message} (${data.file_name})`, { type: "success" });
    document.getElementById("quick-scripture-verse")?.focus();
  } catch {
    notify("실행 중 오류가 발생했습니다.", { type: "danger" });
  }
}

function setupQuickStart() {
  document.getElementById("quick-hymn-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    runQuickStart("/api/quick-start/hymn", "quick-hymn-num", "찬송가 장 번호를 입력하세요.");
  });

  document.getElementById("quick-responsive-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    runQuickStart("/api/quick-start/responsive", "quick-responsive-num", "교독문 장 번호를 입력하세요.");
  });

  document.getElementById("quick-scripture-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    runScriptureQuickStart();
  });

  document.getElementById("quick-hymn-reset")?.addEventListener("click", () => {
    resetQuickInput("quick-hymn-num");
  });

  document.getElementById("quick-responsive-reset")?.addEventListener("click", () => {
    resetQuickInput("quick-responsive-num");
  });

  document.getElementById("quick-scripture-reset")?.addEventListener("click", () => {
    resetScriptureForm();
  });

  document.getElementById("quick-scripture-book")?.addEventListener("change", () => {
    onScriptureBookChange();
  });

  document.getElementById("quick-scripture-chapter")?.addEventListener("change", () => {
    onScriptureChapterChange();
  });
}

async function openItem(id) {
  notify("열고 있습니다...", { type: "info" });
  try {
    const res = await fetch("/api/favorites/open", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "열기 실패");
    notify(data.message, { type: "success" });
  } catch (err) {
    notify(err.message, { type: "danger" });
  }
}

function normalizeItem(item) {
  const normalized = { ...item };
  if (normalized.type === "separator") {
    normalized.type = "heading";
    normalized.name = normalized.name === "-" ? "" : normalized.name;
  }
  if (!normalized.category) {
    normalized.category = normalized.type === "file" ? "file" : "folder";
  }
  return normalized;
}

function renderSection(containerId, items, icon) {
  const el = document.getElementById(containerId);
  if (!el) return;

  if (!items.length) {
    el.innerHTML = '<p class="small text-muted mb-0">등록된 항목이 없습니다.</p>';
    return;
  }

  el.innerHTML = items.map((item) => {
    if (item.type === "heading") {
      const label = item.name || "—";
      return `<div class="quick-heading">${label}</div>`;
    }
    return `
      <button type="button" class="quick-btn" data-id="${item.id}" title="${item.path}">
        <span class="ic"><i class="fa-solid fa-${icon}"></i></span>
        <span>${item.name}</span>
      </button>`;
  }).join("");

  el.querySelectorAll(".quick-btn").forEach((btn) => {
    btn.addEventListener("click", () => openItem(btn.dataset.id));
  });
}

async function loadHome() {
  const res = await fetch("/api/favorites");
  if (!res.ok) throw new Error("즐겨찾기를 불러오지 못했습니다.");
  const data = await res.json();
  const items = data.items.map(normalizeItem);
  const folders = items.filter((i) => i.category === "folder");
  const files = items.filter((i) => i.category === "file");
  renderSection("home-folders", folders, "folder");
  renderSection("home-files", files, "file");
}

setupQuickStart();
loadHome().catch((err) => notify(err.message, { type: "danger" }));
