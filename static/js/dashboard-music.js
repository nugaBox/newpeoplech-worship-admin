/** 대시보드 음악 플레이어 — 예배 준비 음악 폴더 + 유튜브 주소(서버가 yt-dlp로 받아 둠).
 *  소리는 이 창(예배 준비실)에서 나온다. 고른 곡·음량·반복 방식은 localStorage에 기억. */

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
  const ytForm = $("music-yt-form");
  const ytUrl = $("music-yt-url");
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
    const yt = tracks.filter((t) => t.source === "youtube");
    const folder = tracks.filter((t) => t.source !== "youtube");
    const opt = (t) => `<option value="${esc(t.id)}">${t.source === "youtube" ? "▶ " : ""}${esc(t.title)}</option>`;
    listEl.innerHTML = (yt.length ? `<optgroup label="유튜브">${yt.map(opt).join("")}</optgroup>` : "")
      + `<optgroup label="예배 준비 음악 폴더">${folder.map(opt).join("")}</optgroup>`;
    if (current >= 0) listEl.value = tracks[current].id;
  }

  async function load(keepId) {
    try {
      const res = await fetch("/api/music/tracks");
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "음악 목록을 불러오지 못했습니다.");
      tracks = data.tracks || [];
      const want = keepId || saved.id;
      current = Math.max(0, tracks.findIndex((t) => t.id === want));
      if (!tracks.length) current = -1;
      renderList();
      if (current >= 0 && !audio.src) select(current, false);
      ytUrl.disabled = !data.youtube_ready;
      ytUrl.placeholder = data.youtube_ready ? "유튜브 주소 붙여넣기" : "유튜브: yt-dlp 설치 필요";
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

  ytForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const url = ytUrl.value.trim();
    if (!url) return;
    ytForm.classList.add("is-busy");
    say("유튜브에서 소리를 받는 중입니다(곡 길이에 따라 수십 초)...");
    try {
      const res = await fetch("/api/music/youtube", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "유튜브에서 받지 못했습니다.");
      ytUrl.value = "";
      await load(data.id);
      select(tracks.findIndex((t) => t.id === data.id), true);
      say(`추가했습니다: ${data.title}`, "success");
    } catch (err) {
      say(err.message, "danger");
    } finally {
      ytForm.classList.remove("is-busy");
    }
  });

  renderModes();
  renderPlay();
  load();
})();
