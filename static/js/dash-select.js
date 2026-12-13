/** 대시보드 자체 셀렉트 — 기본 <select> 목록 대신 어두운 팝업 목록을 띄운다.
 *
 * 원래 <select>는 숨긴 채 그대로 두고 값·change 이벤트의 기준으로 쓴다.
 * 그래서 dashboard.js·dashboard-music.js 는 지금처럼 select.value / innerHTML / change 만 다루면 된다.
 * - 옵션이 바뀌면(MutationObserver) 단추 글자를 다시 맞춘다.
 * - select.value / selectedIndex 를 코드로 바꿔도 단추 글자를 맞춘다(인스턴스 속성으로 감쌈).
 * - hidden 옵션(자리표시 글자)은 목록에 안 보인다.
 * - 창이 작아(843×330) 아래 공간이 모자라면 위로 펼친다.
 * - 키보드: ↑↓ Enter Space Home End Esc Tab.
 * 대상: .dash-select-wrap 안의 select.dash-select. data-pop-width="380" 으로 목록 최소 폭.
 */
(function () {
  const MARGIN = 8;
  const MIN_LIST_HEIGHT = 120;
  const proto = HTMLSelectElement.prototype;
  const VALUE_DESC = Object.getOwnPropertyDescriptor(proto, "value");
  const INDEX_DESC = Object.getOwnPropertyDescriptor(proto, "selectedIndex");

  const pop = document.createElement("div");
  pop.className = "dash-sel-pop";
  pop.setAttribute("role", "listbox");
  pop.hidden = true;
  document.body.appendChild(pop);

  let openState = null; // { select, btn, items: [{el, index}], active }

  function esc(v) {
    return String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function currentText(select) {
    const idx = INDEX_DESC.get.call(select);
    const opt = idx >= 0 ? select.options[idx] : select.options[0];
    return opt ? opt.textContent.trim() : "";
  }

  function syncButton(select) {
    const btn = select._dashSelBtn;
    if (!btn) return;
    const text = currentText(select);
    btn.querySelector(".dash-sel-value").textContent = text;
    btn.title = text;
    btn.disabled = select.disabled;
    if (openState?.select === select) renderList();
  }

  function renderList() {
    const { select } = openState;
    const selected = INDEX_DESC.get.call(select);
    const parts = [];
    const items = [];
    const addOption = (opt) => {
      if (opt.hidden) return;
      const index = opt.index;
      const isSel = index === selected;
      parts.push(`<button type="button" class="dash-sel-opt${isSel ? " is-selected" : ""}" role="option"
        aria-selected="${isSel}" data-index="${index}" tabindex="-1" ${opt.disabled ? "disabled" : ""}
        title="${esc(opt.textContent.trim())}"><span class="dash-sel-opt-text">${esc(opt.textContent.trim())}</span>${
        isSel ? '<i class="fa-solid fa-check" aria-hidden="true"></i>' : ""}</button>`);
      items.push(index);
    };
    Array.from(select.children).forEach((child) => {
      if (child.tagName === "OPTGROUP") {
        parts.push(`<div class="dash-sel-group" role="presentation">${esc(child.label)}</div>`);
        Array.from(child.children).forEach((o) => o.tagName === "OPTION" && addOption(o));
      } else if (child.tagName === "OPTION") {
        addOption(child);
      }
    });
    if (!items.length) parts.push('<div class="dash-sel-empty">항목이 없습니다</div>');
    pop.innerHTML = parts.join("");
    openState.items = Array.from(pop.querySelectorAll(".dash-sel-opt"));
    const selIdx = openState.items.findIndex((el) => Number(el.dataset.index) === selected);
    if (openState.active == null || openState.active >= openState.items.length) {
      openState.active = selIdx >= 0 ? selIdx : 0;
    }
    paintActive();
  }

  function paintActive() {
    openState.items.forEach((el, i) => el.classList.toggle("is-active", i === openState.active));
    openState.items[openState.active]?.scrollIntoView({ block: "nearest" });
  }

  function place() {
    const { select, btn } = openState;
    const rect = btn.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const minWidth = Number(select.dataset.popWidth || 0);
    const width = Math.min(Math.max(rect.width, minWidth), vw - MARGIN * 2);
    const left = Math.min(Math.max(rect.left, MARGIN), vw - width - MARGIN);
    pop.style.width = `${width}px`;
    pop.style.left = `${left}px`;
    pop.style.top = "";
    pop.style.bottom = "";
    pop.style.maxHeight = "none";
    const natural = pop.scrollHeight;
    const below = vh - rect.bottom - MARGIN - 4;
    const above = rect.top - MARGIN - 4;
    const downward = below >= Math.min(natural, MIN_LIST_HEIGHT) || below >= above;
    if (downward) {
      pop.style.top = `${rect.bottom + 4}px`;
      pop.style.maxHeight = `${Math.max(below, 60)}px`;
    } else {
      pop.style.bottom = `${vh - rect.top + 4}px`;
      pop.style.maxHeight = `${Math.max(above, 60)}px`;
    }
    pop.classList.toggle("is-up", !downward);
  }

  function open(select) {
    if (select.disabled) return;
    if (openState) close(false);
    const btn = select._dashSelBtn;
    openState = { select, btn, items: [], active: null };
    pop.setAttribute("aria-label", select.getAttribute("aria-label") || "");
    btn.setAttribute("aria-expanded", "true");
    btn.closest(".dash-select-wrap")?.classList.add("is-open");
    pop.hidden = false;
    renderList();
    place();
    paintActive();
  }

  function close(focusBtn = true) {
    if (!openState) return;
    const { btn } = openState;
    btn.setAttribute("aria-expanded", "false");
    btn.closest(".dash-select-wrap")?.classList.remove("is-open");
    pop.hidden = true;
    pop.innerHTML = "";
    openState = null;
    if (focusBtn) btn.focus();
  }

  function choose(index) {
    const { select } = openState;
    close();
    if (INDEX_DESC.get.call(select) !== index) {
      INDEX_DESC.set.call(select, index);
      syncButton(select);
      select.dispatchEvent(new Event("input", { bubbles: true }));
      select.dispatchEvent(new Event("change", { bubbles: true }));
    } else if (select.dataset.alwaysChange !== undefined) {
      select.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }

  function move(delta) {
    const n = openState.items.length;
    if (!n) return;
    let i = openState.active;
    for (let step = 0; step < n; step += 1) {
      i = Math.min(Math.max(i + delta, 0), n - 1);
      if (!openState.items[i].disabled) break;
    }
    openState.active = i;
    paintActive();
  }

  pop.addEventListener("mousedown", (e) => e.preventDefault()); // 단추 포커스 유지
  pop.addEventListener("click", (e) => {
    const opt = e.target.closest(".dash-sel-opt");
    if (opt && !opt.disabled && openState) choose(Number(opt.dataset.index));
  });
  pop.addEventListener("mousemove", (e) => {
    const opt = e.target.closest(".dash-sel-opt");
    if (!opt || !openState) return;
    const i = openState.items.indexOf(opt);
    if (i >= 0 && i !== openState.active) {
      openState.active = i;
      openState.items.forEach((el, k) => el.classList.toggle("is-active", k === i));
    }
  });

  document.addEventListener("pointerdown", (e) => {
    if (!openState) return;
    if (pop.contains(e.target) || openState.btn.contains(e.target)) return;
    close(false);
  }, true);
  window.addEventListener("resize", () => close(false));
  window.addEventListener("blur", () => close(false));

  function onKey(e) {
    const select = e.currentTarget._dashSelect;
    if (!openState || openState.select !== select) {
      if (["ArrowDown", "ArrowUp", "Enter", " "].includes(e.key)) {
        e.preventDefault();
        open(select);
      }
      return;
    }
    switch (e.key) {
      case "ArrowDown": e.preventDefault(); move(1); break;
      case "ArrowUp": e.preventDefault(); move(-1); break;
      case "Home": e.preventDefault(); openState.active = 0; move(0); break;
      case "End": e.preventDefault(); openState.active = openState.items.length - 1; move(0); break;
      case "Enter":
      case " ": {
        e.preventDefault();
        const el = openState.items[openState.active];
        if (el && !el.disabled) choose(Number(el.dataset.index));
        break;
      }
      case "Escape": e.preventDefault(); e.stopPropagation(); close(); break;
      case "Tab": close(false); break;
      default: break;
    }
  }

  function enhance(select) {
    if (select._dashSelBtn) return;
    const wrap = select.closest(".dash-select-wrap");
    if (!wrap) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `${select.className} dash-sel-btn`;
    btn.setAttribute("aria-haspopup", "listbox");
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-label", select.getAttribute("aria-label") || "");
    btn.innerHTML = '<span class="dash-sel-value"></span>';
    btn._dashSelect = select;
    select._dashSelBtn = btn;
    select.classList.add("dash-sel-native");
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");
    select.insertAdjacentElement("afterend", btn);
    wrap.classList.add("is-custom");

    btn.addEventListener("click", () => {
      if (openState?.select === select) close();
      else open(select);
    });
    btn.addEventListener("keydown", onKey);

    // 코드에서 value / selectedIndex 를 바꿔도 단추 글자가 따라오게
    Object.defineProperty(select, "value", {
      configurable: true,
      get() { return VALUE_DESC.get.call(this); },
      set(v) { VALUE_DESC.set.call(this, v); syncButton(this); },
    });
    Object.defineProperty(select, "selectedIndex", {
      configurable: true,
      get() { return INDEX_DESC.get.call(this); },
      set(v) { INDEX_DESC.set.call(this, v); syncButton(this); },
    });
    new MutationObserver(() => syncButton(select))
      .observe(select, { childList: true, subtree: true, characterData: true, attributes: true });
    select.addEventListener("change", () => syncButton(select));
    syncButton(select);
  }

  document.querySelectorAll(".dash-select-wrap > select.dash-select").forEach(enhance);
  window.DashSelect = { enhance, close: () => close(false) };
})();
