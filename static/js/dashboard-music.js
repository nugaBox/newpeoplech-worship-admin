/** 대시보드 음악 플레이어 — 목록 = 예배 준비 음악 폴더(순서는 서버 app/data/music_order.json).
 *  소리는 이 창(예배 준비실)에서 나온다. 고른 곡·음량·반복 방식은 localStorage에 기억.
 *  '목록' 버튼은 관리 팝업(/dashboard/music)을 열고, 거기서 바뀌면 BroadcastChannel로 알려 와 목록을 다시 읽는다. */

(function () {
  const $ = (id) => document.getElementById(id);
  const audio = $("music-audio");
  const listEl = $("music-list");
  const playBtn = $("music-play");
  const seekEl = $("music-seek");
  const timeEl = $("music-time");
  const volEl = $("music-vol");
  const repeatBtn = $("music-repeat");
  const shuffleBtn = $("music-shuffle");
  const manageBtn = $("music-manage");
  if (!audio || !listEl) return;

  const KEY = "dashboard.music";
  const REPEAT_MODES = [
    { key: "all", title: "반복: 목록 전체", icon: "fa-repeat", on: true },
    { key: "one", title: "반복: 한 곡", icon: "fa-1", on: true },
    { key: "off", title: "반복 안 함(목록 끝에서 멈춤)", icon: "fa-repeat", on: false },
  ];
  const saved = (() => {
    try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { return {}; }
  })();
  let tracks = [];
  let current = -1;
  let repeat = REPEAT_MODES.findIndex((m) => m.key === saved.repeat);
  if (repeat < 0) repeat = 0;
  let shuffle = !!saved.shuffle;
  let seeking = false;

  const say = (msg, type = "info") => (window.notify ? window.notify(msg, { type }) : console.log(msg));
  const save = () => localStorage.setItem(KEY, JSON.stringify({
    id: tracks[current]?.id || saved.id || "", vol: Number(volEl.value), repeat: REPEAT_MODES[repeat].key, shuffle,
  }));
  const fmt = (s) => {
    if (!Number.isFinite(s) || s < 0) return "0:00";
    s = Math.floor(s);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = String(s % 60).padStart(2, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
  };
  /** 얇은 range 의 흰 채움(--p) — 값이 코드로 바뀌면 input 이벤트가 없어서 직접 칠한다 */
  const paint = (el) => {
    const min = Number(el.min) || 0, max = Number(el.max) || 100;
    el.style.setProperty("--p", `${((Number(el.value) - min) / (max - min || 1)) * 100}%`);
  };
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function renderModes() {
    const m = REPEAT_MODES[repeat];
    repeatBtn.title = m.title;
    repeatBtn.innerHTML = `<i class="fa-solid ${m.icon}"></i>`;
    repeatBtn.classList.toggle("is-on", m.on);
    shuffleBtn.title = shuffle ? "섞어 듣기 켬" : "섞어 듣기 끔";
    shuffleBtn.classList.toggle("is-on", shuffle);
  }

  function renderPlay() {
    const playing = !audio.paused && !audio.ended;
    playBtn.innerHTML = `<i class="fa-solid ${playing ? "fa-pause" : "fa-play"}"></i>`;
    playBtn.setAttribute("aria-label", playing ? "일시정지" : "재생");
  }

  function renderList() {
    if (!tracks.length) {
      listEl.innerHTML = `<option value="">음악이 없습니다</option>`;
      return;
    }
    listEl.innerHTML = tracks.map((t) => `<option value="${esc(t.id)}">${esc(t.title)}</option>`).join("");
    if (current >= 0) listEl.value = tracks[current].id;
  }

  async function load(keepId) {
    try {
      const res = await fetch("/api/music/tracks");
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "음악 목록을 불러오지 못했습니다.");
      tracks = data.tracks || [];
      const want = keepId || saved.id;
      const found = tracks.findIndex((t) => t.id === want);
      current = tracks.length ? Math.max(0, found) : -1;
      renderList();
      // 재생 중이던 곡이 목록에서 빠졌으면(관리 창에서 빼기) 같은 자리의 다음 곡을 골라 둔다
      if (current >= 0 && (!audio.src || (keepId && found < 0))) select(current, false);
    } catch (err) {
      listEl.innerHTML = `<option value="">${esc(err.message)}</option>`;
      say(err.message, "danger");
    }
  }

  function select(index, autoplay) {
    if (index < 0 || index >= tracks.length) return;
    current = index;
    audio.src = `/api/music/file/${encodeURIComponent(tracks[index].id)}`;
    listEl.value = tracks[index].id;
    save();
    if (autoplay) play();
  }

  function play() {
    if (current < 0) return;
    audio.play().catch((err) => say(`재생하지 못했습니다: ${err.message}`, "danger"));
  }

  function step(dir, fromEnd = false) {
    if (!tracks.length) return;
    let next;
    if (shuffle && tracks.length > 1) {
      do { next = Math.floor(Math.random() * tracks.length); } while (next === current);
    } else {
      next = current + dir;
      if (next >= tracks.length || next < 0) {
        if (fromEnd && REPEAT_MODES[repeat].key === "off") { renderPlay(); return; }
        next = (next + tracks.length) % tracks.length;
      }
    }
    select(next, true);
  }

  playBtn.addEventListener("click", () => (audio.paused ? play() : audio.pause()));
  $("music-prev").addEventListener("click", () => (audio.currentTime > 3 ? (audio.currentTime = 0) : step(-1)));
  $("music-next").addEventListener("click", () => step(1));
  listEl.addEventListener("change", () => {
    const i = tracks.findIndex((t) => t.id === listEl.value);
    if (i >= 0) select(i, true);
  });
  repeatBtn.addEventListener("click", () => { repeat = (repeat + 1) % REPEAT_MODES.length; renderModes(); save(); });
  shuffleBtn.addEventListener("click", () => { shuffle = !shuffle; renderModes(); save(); });
  volEl.value = Number.isFinite(saved.vol) ? saved.vol : 80;
  audio.volume = volEl.value / 100;
  paint(volEl);
  volEl.addEventListener("input", () => { audio.volume = volEl.value / 100; paint(volEl); save(); });

  seekEl.addEventListener("input", () => { seeking = true; paint(seekEl); });
  seekEl.addEventListener("change", () => {
    if (Number.isFinite(audio.duration)) audio.currentTime = (seekEl.value / 1000) * audio.duration;
    seeking = false;
  });
  audio.addEventListener("timeupdate", () => {
    timeEl.textContent = `${fmt(audio.currentTime)} / ${fmt(audio.duration)}`;
    if (!seeking && Number.isFinite(audio.duration) && audio.duration > 0) {
      seekEl.value = Math.round((audio.currentTime / audio.duration) * 1000);
      paint(seekEl);
    }
  });
  audio.addEventListener("loadedmetadata", () => {
    timeEl.textContent = `0:00 / ${fmt(audio.duration)}`;
    seekEl.value = 0;
    paint(seekEl);
  });
  audio.addEventListener("play", renderPlay);
  audio.addEventListener("pause", renderPlay);
  audio.addEventListener("ended", () => {
    if (REPEAT_MODES[repeat].key === "one") { audio.currentTime = 0; play(); } else step(1, true);
  });
  audio.addEventListener("error", () => {
    if (audio.src) say(`이 곡을 재생할 수 없습니다: ${tracks[current]?.title || ""}`, "danger");
  });

  // ── 목록 관리 팝업 ──
  manageBtn?.addEventListener("click", () => {
    const w = 400, h = 600;
    const left = Math.max(0, (window.screenX || 0) + 40);
    const top = Math.max(0, (window.screenY || 0) - h + 120);
    const win = window.open("/dashboard/music", "dashboard-music-manager",
      `popup=yes,width=${w},height=${h},left=${left},top=${top}`);
    if (win) win.focus();
    else say("팝업 창이 막혔습니다. 브라우저에서 이 주소의 팝업을 허용해 주세요.", "warning");
  });

  if ("BroadcastChannel" in window) {
    const ch = new BroadcastChannel("dashboard-music");
    ch.addEventListener("message", (e) => {
      if (e.data?.type !== "changed") return;
      const playingId = tracks[current]?.id;
      load(playingId);
    });
  }

  renderModes();
  renderPlay();
  load();
})();
