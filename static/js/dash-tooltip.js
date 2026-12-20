/** 예배 대시보드 자체 툴팁.
 *  Chrome 기본 title 툴팁은 창이 포커스를 잃으면(PowerPoint 등을 보는 중) 뜨지 않고, disabled 버튼에서도 잘 안 뜬다.
 *  그래서 마우스 위치의 요소를 직접 찾아(pointermove + elementFromPoint) title 내용을 바로 띄운다.
 *  title 은 처음 가리킬 때 data-tip 으로 옮긴다 — 코드가 나중에 title 을 다시 넣어도 다음에 가리킬 때 다시 옮긴다. */
(function () {
  const SHOW_DELAY_MS = 250;
  const GAP = 6;
  const tip = document.createElement("div");
  tip.className = "dash-tip";
  tip.setAttribute("role", "tooltip");
  tip.hidden = true;
  document.body.appendChild(tip);

  let current = null;
  let timer = null;

  function tipTarget(el) {
    const found = el?.closest?.("[title], [data-tip]");
    if (!found || found === document.body) return null;
    if (found.hasAttribute("title")) {
      const t = found.getAttribute("title");
      found.removeAttribute("title");
      if (t) found.dataset.tip = t;
    }
    return found.dataset.tip ? found : null;
  }

  function place(el) {
    const r = el.getBoundingClientRect();
    const w = tip.offsetWidth;
    const h = tip.offsetHeight;
    const vw = document.documentElement.clientWidth;
    const vh = document.documentElement.clientHeight;
    let top = r.bottom + GAP;
    if (top + h > vh - 4) top = Math.max(4, r.top - GAP - h);
    const left = Math.min(Math.max(4, r.left + r.width / 2 - w / 2), vw - w - 4);
    tip.style.left = `${Math.round(left)}px`;
    tip.style.top = `${Math.round(top)}px`;
  }

  function show(el) {
    tip.textContent = el.dataset.tip;
    tip.hidden = false;
    place(el);
    requestAnimationFrame(() => tip.classList.add("is-show"));
  }

  function hide() {
    clearTimeout(timer);
    current = null;
    tip.classList.remove("is-show");
    tip.hidden = true;
  }

  document.addEventListener("pointermove", (e) => {
    const el = tipTarget(document.elementFromPoint(e.clientX, e.clientY));
    if (el === current) {
      // 내용이 바뀌었으면(실행 결과 등) 그 자리에서 갱신
      if (el && !tip.hidden && tip.textContent !== el.dataset.tip) show(el);
      return;
    }
    hide();
    if (!el) return;
    current = el;
    timer = setTimeout(() => { if (current === el) show(el); }, SHOW_DELAY_MS);
  }, { passive: true });

  document.addEventListener("pointerleave", hide);
  document.addEventListener("pointerdown", hide, true);
  document.addEventListener("keydown", hide, true);
  window.addEventListener("blur", () => { if (!current) hide(); });
  document.addEventListener("scroll", hide, true);
})();
