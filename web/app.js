/* SPDX-License-Identifier: GPL-3.0-only | Copyright (C) 2026 toilaluongg */
"use strict";
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
// Địa chỉ chỉ chứa mã dùng một lần; token thật nằm trong bộ nhớ của riêng cửa sổ này
const code = location.hash.slice(1);
let token = sessionStorage.getItem("token") ?? "";
if (code) history.replaceState(null, "", location.pathname + location.search);
async function login() {
  const r = await fetch("/api/session", { method: "POST", headers: { "X-Code": code } });
  if (r.ok) sessionStorage.setItem("token", token = (await r.json()).token);
}
const BANDS = ["100", "200", "400", "800", "1.6k", "3.2k", "6.4k", "12.8k"];
const ACTIONS = ["Tăng âm lượng", "Giảm âm lượng", "Bài trước", "Bài tiếp", "Đổi chế độ âm thanh", "Trợ lý giọng nói", "Phát / dừng"];
const CUSTOM = 0xfefe;
const ACCENTS = { mode: "Theo chế độ", blue: "Xanh dương", teal: "Xanh ngọc", green: "Xanh lá", orange: "Cam", rose: "Hồng", violet: "Tím" };
const mini = location.search === "?mini";
if (mini) document.documentElement.dataset.mini = "";

let view = "sound", listening = null;
let data = null, presets = [], wearing = "both", eqDirty = 0, eqTimer, levelTimer, levelDirty = 0;

function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k in n ? (n[k] = v) : n.setAttribute(k, v);
  n.append(...kids);
  return n;
}

async function api(path, body) {
  const r = await fetch("/api/" + path, {
    method: body ? "POST" : "GET", headers: { "X-Token": token }, body: body && JSON.stringify(body),
  });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error);
  return j;
}

let toastTimer;
function toast(text) {
  const t = $("#toast");
  t.textContent = text; t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 4500);
}

async function act(name, body = {}) {
  try {
    render(await api("do/" + name, body));
    return true;
  } catch (e) {
    toast(e.message === "Failed to fetch" ? "Ứng dụng đã dừng. Hãy mở lại Liberty Control." : e.message);
    if (data) render(data); // trả công tắc về đúng trạng thái thật
    return false;
  }
}

function ask(text) {
  const d = $("#confirm");
  $("p", d).textContent = text;
  d.returnValue = "no";
  d.showModal();
  return new Promise(ok => d.addEventListener("close", () => ok(d.returnValue === "yes"), { once: true }));
}

/* ---------- vẽ ---------- */
// Đường cong mượt đi qua 8 điểm, khớp vị trí 8 thanh trượt
function path(gains, w, h, max = 60) {
  const p = gains.map((g, i) => [(i + .5) * w / 8, h / 2 - Math.max(-max, Math.min(max, g)) / max * h / 2]);
  let d = `M0 ${p[0][1]}L${p[0]}`;
  for (let i = 1; i < 8; i++) {
    const mx = (p[i - 1][0] + p[i][0]) / 2;
    d += `C${mx} ${p[i - 1][1]} ${mx} ${p[i][1]} ${p[i]}`;
  }
  return d + `L${w} ${p[7][1]}`;
}

const SVG = "http://www.w3.org/2000/svg";
function chip(name, gains, pressed, onclick) {
  const svg = document.createElementNS(SVG, "svg"), line = document.createElementNS(SVG, "path");
  svg.setAttribute("viewBox", "0 0 120 26"); svg.setAttribute("preserveAspectRatio", "none");
  line.setAttribute("d", path(gains, 120, 24)); svg.append(line);
  const b = el("button", { type: "button", className: "chip", onclick }, name, svg);
  b.setAttribute("aria-pressed", pressed);
  return b;
}

const db = g => (g > 0 ? "+" : "") + (g / 10).toFixed(1);
const readBands = () => $$("#bands input").map(i => +i.value);
function drawEq(gains) {
  $$("#bands .band").forEach((b, i) => { $("output", b).textContent = db(gains[i]); });
  const d = path(gains, 800, 240);
  $("#curve .line").setAttribute("d", d);
  $("#curve .fill").setAttribute("d", d + "V120H0Z");
}

/* Sóng minh họa: càng chống ồn càng lặng, càng xuyên âm càng lớn */
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const wave = { size: 0, target: 0, last: 0, peak: 0, heard: 0 };
const drawWave = level => {
  wave.target = [0, 1, .88, .76, .64, .54, .4, .26, .2, .14, .09, .05][level];
  if (calm.matches) { wave.size = wave.target; requestAnimationFrame(() => paintWave(0)); }
};
function paintWave(t) {
  const c = $("#wave"), dpr = devicePixelRatio, w = c.clientWidth, h = c.clientHeight;
  if (!w) return;
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
  const g = c.getContext("2d"), mid = h / 2;
  // Có nhạc thì biên độ theo nhạc, chế độ chỉ chỉnh độ cao; không có thì giữ hình minh họa
  const size = listening ? Math.min(1, wave.size * .2 + wave.peak ** .6 * (.5 + .5 * wave.size)) : wave.size;
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  g.strokeStyle = g.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--mode");
  g.lineCap = "round";
  const style = data?.wave ?? "bars";
  if (style === "bars") {
    const n = Math.floor(w / 11);
    g.lineWidth = 5;
    for (let i = 0; i < n; i++) {
      const x = (i - (n - 1) / 2) / (n / 2);
      const y = Math.exp(-x * x * 2.4) * (.6 + .4 * Math.sin(i * 1.7 + t * 2.1) * Math.cos(i * .6 - t * 1.3)) * size * (mid - 4);
      g.beginPath(); g.moveTo(w / 2 + x * w / 2, mid - Math.max(.5, y)); g.lineTo(w / 2 + x * w / 2, mid + Math.max(.5, y)); g.stroke();
    }
  } else if (style === "lines") {
    for (let k = 0; k < 4; k++) {
      g.globalAlpha = 1 - k * .22; g.lineWidth = k ? 1.5 : 3;
      g.beginPath();
      for (let x = 0; x <= w; x += 4) {
        const u = x / w * 2 - 1;
        const y = (1 - u * u) ** 2 * Math.sin(u * (7 + k * 1.5) + t * (1.6 + k * .35) + k) * size * (mid - 6) * (1 - k * .16);
        x ? g.lineTo(x, mid + y) : g.moveTo(x, mid + y);
      }
      g.stroke();
    }
  } else {
    const core = 12, reach = (mid - core - 4) * size;
    g.beginPath(); g.arc(w / 2, mid, core, 0, 7); g.fill();
    g.lineWidth = 2.5;
    for (let k = 0; k < 4; k++) {
      const p = (t * .22 + k / 4) % 1;
      g.globalAlpha = (1 - p) * .9;
      g.beginPath(); g.arc(w / 2, mid, core + 3 + p * reach, 0, 7); g.stroke();
    }
  }
  g.globalAlpha = 1;
}
(function tick(now) {
  if (!calm.matches && now - wave.last > 32 && view === "sound" && data?.state) { // 30 hình/giây, chỉ khi đang nhìn thấy
    wave.last = now;
    wave.size += (wave.target - wave.size) * .12;
    wave.peak = Math.max(wave.heard, wave.peak * .88); // lên nhanh, xuống từ từ
    document.documentElement.style.setProperty("--peak", listening ? wave.peak.toFixed(2) : 0);
    paintWave(now / 1000);
  }
  requestAnimationFrame(tick);
})(0);

function describe(mode, level) {
  if (mode === 3) return ["Máy bay", "Chống ồn tối ưu cho khoang máy bay"];
  if (mode === 0) return ["Chống ồn", `Mức ${level - 6} trên 5`];
  if (mode === 1) return ["Xuyên âm", `Mức ${6 - level} trên 5`];
  return ["Bình thường", "Không xử lý âm thanh xung quanh"];
}

function showAmbient(mode, level) {
  document.documentElement.dataset.mode = mode;
  [$("#modeTitle").textContent, $("#modeHint").textContent] = describe(mode, level);
  drawWave(mode === 3 ? 11 : level);
  $("#level").value = level;
  $("#level").setAttribute("aria-valuetext", describe(mode, level).join(", "));
  $("#level").disabled = mode === 3;
  $$("#modes button").forEach(b => {
    const on = +b.dataset.mode === mode;
    b.setAttribute("aria-checked", on); b.tabIndex = on ? 0 : -1;
  });
}

// Chỉ nghe mức âm lượng khi trang Âm thanh đang hiện trên màn hình
async function syncPeak() {
  const want = !!data?.state && data.react && view === "sound" && !document.hidden && !calm.matches;
  if (want === !!listening) return;
  if (!want) { listening.abort(); listening = null; wave.heard = 0; return; }
  const mine = listening = new AbortController();
  try {
    const r = await fetch("/api/peak", { headers: { "X-Token": token }, signal: mine.signal });
    const reader = r.ok && r.body.getReader();
    for (let c; reader && !(c = await reader.read()).done;) wave.heard = c.value.at(-1) / 255;
  } catch { /* đã ngắt */ }
  if (listening === mine) { wave.heard = 0; setTimeout(() => { if (listening === mine) { listening = null; syncPeak(); } }, 2000); }
}
document.addEventListener("visibilitychange", syncPeak);

/* ---------- cập nhật từ trạng thái thật ---------- */
const EMPTY = {
  searching: ["Đang tìm tai nghe", ""],
  connecting: ["Đang kết nối", "Đang đọc cài đặt từ tai nghe."],
  offline: ["Tai nghe chưa kết nối", "Lấy tai nghe ra khỏi hộp hoặc kết nối trong cài đặt Bluetooth của Windows. Ứng dụng sẽ tự nhận."],
  unpaired: ["Chưa ghép Liberty 4 Pro", "Ghép tai nghe trong Cài đặt > Bluetooth và thiết bị của Windows rồi quay lại đây."],
  error: ["Không điều khiển được tai nghe", ""],
};

function applyTheme() {
  const t = data?.theme ?? "auto";
  const dark = t === "dark" || (t !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  document.documentElement.dataset.accent = data?.accent ?? "mode";
  document.documentElement.dataset.back = data?.back ?? "glow";
  if (calm.matches) paintWave(0);
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);

function set(sel, value) { const n = $(sel); if (document.activeElement !== n || n.type === "checkbox") n[n.type === "checkbox" ? "checked" : "value"] = value; }

function render(d) {
  if (data && d.v < data.v) return; // phản hồi cũ đến muộn
  data = d;
  applyTheme();
  const s = d.state;
  $("#name").textContent = (d.name || "Liberty 4 Pro").replace(/^soundcore /i, "");
  $("#status").textContent = s ? "Đã kết nối" : EMPTY[d.status]?.[0] ?? "";
  $("#empty").hidden = !!s;
  $$("main > section").forEach(p => (p.hidden = !s || p.dataset.page !== view));
  $("#theme").value = d.theme;
  $("#waveStyle").value = d.wave;
  $("#back").value = d.back;
  $$("[data-flag]").forEach(i => (i.checked = d[i.dataset.flag]));
  renderRules(d);
  renderSmart(d);
  syncPeak();
  $$("#accents button").forEach(b => { const on = b.dataset.accent === d.accent; b.setAttribute("aria-checked", on); b.tabIndex = on ? 0 : -1; });
  if (!s) {
    const [title, text] = EMPTY[d.status] ?? EMPTY.connecting;
    $("#empty h2").textContent = title;
    $("#empty p").textContent = d.status === "error" ? `${d.message}. Hãy đóng app soundcore trên điện thoại; ứng dụng sẽ tự thử lại.` : text;
    $("#battery").replaceChildren();
    $("#forecast").textContent = "";
    return;
  }

  const b = s.battery;
  $("#battery").replaceChildren(...[["Tai trái", b.left, b.leftCharging], ["Tai phải", b.right, b.rightCharging], ["Hộp sạc", b.case]].map(([n, v, c]) => {
    const known = v !== null && v <= 100;
    const row = el("div", {}, el("dt", {}, n), el("dd", {}, known ? `${v}%${c ? ", đang sạc" : ""}` : "Không rõ"));
    if (known) row.append(el("meter", { min: 0, max: 100, low: 21, high: 22, optimum: 100, value: v, ariaLabel: n }));
    return row;
  }));

  $("#forecast").textContent = d.smart.minutesLeft === null ? "" : `Nghe được khoảng ${span(d.smart.minutesLeft * 60)} nữa`;
  $("#miniInfo").textContent = `Pin: trái ${b.left}%, phải ${b.right}%${b.case === null ? "" : `, hộp ${b.case}%`}`;

  lastLevel[s.mode] = s.level;
  if (Date.now() > levelDirty) showAmbient(s.mode, s.level);
  const scenes = Object.entries(d.scenes);
  $("#scenesHint").hidden = scenes.length > 0;
  $("#scenes").replaceChildren(...scenes.map(([n, c]) => {
    const on = c.mode === s.mode && c.level === s.level && c.wind === s.wind && c.preset === s.eq.preset && c.gains.every((x, i) => x === s.eq.gains[i])
      && c.hearId === s.hearId.on && c.spatial === s.spatial.on && c.tracking === s.spatial.tracking && c.content === s.spatial.mode;
    const eq = c.preset === CUSTOM ? "EQ tùy chỉnh" : presets[c.preset]?.name ?? "EQ khác";
    const go = el("button", { type: "button", className: "chip", onclick: () => act("scene", { name: n }) }, n,
      el("small", {}, `${describe(c.mode, c.level)[0]}, ${eq}${c.spatial ? ", không gian" : ""}`));
    go.setAttribute("aria-pressed", on);
    return el("div", { className: "own" }, go, el("button", { type: "button", className: "del", ariaLabel: `Xóa cảnh ${n}`,
      onclick: async () => await ask(`Xóa cảnh “${n}”?`) && act("deleteScene", { name: n }) }, "Xóa"));
  }));
  $$("[data-bool]").forEach(i => (i.checked = s[i.dataset.bool]));
  set("#spatialOn", s.spatial.on); set("#spatialTracking", s.spatial.tracking); set("#spatialMode", s.spatial.mode);

  if (Date.now() > eqDirty) {
    $$("#bands input").forEach((i, n) => (i.value = s.eq.gains[n]));
    drawEq(s.eq.gains);
  }
  const same = g => g.every((x, i) => x === s.eq.gains[i]);
  const own = Object.entries(d.profiles);
  const ownActive = s.eq.preset === CUSTOM ? own.find(([, g]) => same(g))?.[0] : undefined;
  $("#eqName").textContent = (s.eq.preset === CUSTOM ? ownActive ?? "Tùy chỉnh" : presets[s.eq.preset]?.name ?? "Không rõ") + (s.hearId.on ? ", đang dùng HearID" : "");
  $("#presets").replaceChildren(...presets.map((p, i) => chip(p.name, p.gains, s.eq.preset === i, () => pickEq({ preset: i }))));
  $("#profilesBox").hidden = !own.length;
  $("#profiles").replaceChildren(...own.map(([n, g]) => el("div", { className: "own" },
    chip(n, g, n === ownActive, () => pickEq({ gains: g })),
    el("button", { type: "button", className: "del", ariaLabel: `Xóa ${n}`, onclick: async () => await ask(`Xóa cấu hình “${n}”?`) && act("deleteProfile", { name: n }) }, "Xóa"))));
  set("#hearId", s.hearId.on);
  $("#hearId").disabled = !s.hearId.available;
  $("#hearHint").textContent = s.hearId.available ? "Áp dụng kết quả đã đo bằng app điện thoại, đang lưu trong tai nghe" : "Tai nghe chưa lưu kết quả đo. Cần đo một lần bằng app điện thoại.";

  $$("#wearing button").forEach(x => { const on = x.dataset.w === wearing; x.setAttribute("aria-checked", on); x.tabIndex = on ? 0 : -1; });
  $$("#buttons select").forEach(x => {
    x.closest("tr").hidden = !s.buttons[x.dataset.i]; // firmware cũ không báo thao tác vuốt
    if (!s.buttons[x.dataset.i]) return;
    const v = String(s.buttons[x.dataset.i][wearing]);
    if (![...x.options].some(o => o.value === v)) x.append(new Option("Không rõ", v));
    if (document.activeElement !== x) x.value = v;
  });
  $$("#cycle input").forEach(i => (i.checked = !!(s.cycle[wearing] & i.value)));

  $("#hosts").replaceChildren(...(d.hosts.length ? d.hosts.map(h => {
    const row = el("div", { className: "row" }, el("span", {}, h.name || "Thiết bị không tên", el("small", {}, h.self ? "Máy tính này, đang kết nối" : h.connected ? "Đang kết nối" : "Đã ghép")));
    if (!h.self) {
      const go = (what, q) => async () => (!q || await ask(q)) && act("host", { do: what, mac: h.mac });
      row.append(
        h.connected ? el("button", { onclick: go("disconnect", `Ngắt “${h.name}” khỏi tai nghe?`) }, "Ngắt") : el("button", { onclick: go("connect", `Kết nối “${h.name}”? Nếu đã có hai thiết bị, tai nghe có thể ngắt một thiết bị.`) }, "Kết nối"),
        el("button", { onclick: go("forget", `Quên “${h.name}”? Muốn dùng lại bạn phải ghép từ đầu.`) }, "Quên"));
    }
    return row;
  }) : [el("div", { className: "row" }, el("span", {}, "Chưa đọc được danh sách thiết bị."))]));

  set("#easyOn", s.easyChat.on); set("#easyWait", s.easyChat.wait);
  set("#offOn", s.autoOff.on); set("#offIndex", s.autoOff.index);
  set("#limitOn", s.limit.on); set("#limitDb", s.limit.db); set("#limitRefresh", s.limit.refresh);
  $$("#caseRows input").forEach(i => (i.checked = s.case[i.dataset.key]));
  set("#caseLanguage", s.caseLanguage);
  const f = s.info;
  $("#info").replaceChildren(...[["Firmware tai trái", f.fwLeft], ["Firmware tai phải", f.fwRight], ["Firmware hộp sạc", f.fwCase], ["Số sê-ri tai nghe", secret(f.serial)], ["Số sê-ri hộp sạc", secret(f.caseSerial)], ["Tai chính", s.host === "left" ? "Trái" : "Phải"], ["Áp suất tại tai", `${f.pressure.toFixed(2)} atm`]]
    .flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]));
}

const span = sec => {
  const m = Math.round(sec / 60), h = Math.floor(m / 60);
  return h ? `${h} giờ${m % 60 ? ` ${m % 60} phút` : ""}` : `${m} phút`;
};
function barRows(box, rows) {
  const max = Math.max(...rows.map(r => r[1]), 60);
  box.replaceChildren(...rows.map(([name, sec]) => el("div", {}, el("dt", {}, name),
    el("dd", {}, el("meter", { min: 0, max, value: sec, ariaLabel: name })), el("dd", {}, sec ? span(sec) : "Không nghe"))));
}
function drawSleep() {
  const end = data?.smart.sleepEnd, left = end ? Math.max(0, Math.round((end - Date.now()) / 1000)) : 0;
  $("#sleepText").textContent = end ? `Nhạc sẽ dừng sau ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}${data.smart.fading ? ", âm lượng đang nhỏ dần" : ""}` : "Chưa hẹn giờ";
  $("#sleepStop").hidden = !end;
}
setInterval(drawSleep, 1000);
const drawPause = n => {
  const text = n ? `${n} giây sau khi nhạc dừng` : "Ngay khi nhạc dừng";
  $("#pauseText").textContent = text;
  $("#pauseAfter").setAttribute("aria-valuetext", text);
};
let pauseTimer, pauseDirty = false, scheduleKey;
function renderSmart(d) {
  const m = d.smart, scenes = Object.keys(d.scenes), plan = Object.entries(d.schedule);
  $("#nowPlaying").textContent = !m.onHeadset ? "Windows đang phát ra thiết bị khác" : m.playing ? "Đang có nhạc" : "Đang im lặng";
  drawSleep();
  if (!pauseDirty) { $("#pauseAfter").value = d.pauseAfter; drawPause(d.pauseAfter); }
  $("#pauseAfter").disabled = !d.follow;

  const days = [...Array(7)].map((_, i) => { const t = new Date(); t.setDate(t.getDate() - i); return t; }).map((t, i) => {
    const key = [t.getFullYear(), String(t.getMonth() + 1).padStart(2, "0"), String(t.getDate()).padStart(2, "0")].join("-");
    return [i === 0 ? "Hôm nay" : i === 1 ? "Hôm qua" : `${t.getDate()}/${t.getMonth() + 1}`, m.days[key] ?? [0, 0, 0, 0]];
  });
  const total = row => row.reduce((a, b) => a + b, 0);
  barRows($("#days"), days.map(([n, row]) => [n, total(row)]));
  barRows($("#byMode"), [["Chống ồn", 0], ["Xuyên âm", 1], ["Bình thường", 2], ["Máy bay", 3]].map(([n, i]) => [n, days.reduce((a, [, row]) => a + row[i], 0)]));
  $("#weekTotal").textContent = `${span(days.reduce((a, [, row]) => a + total(row), 0))} trong 7 ngày`;
  $("#clearLog").disabled = !Object.keys(m.days).length;

  const key = JSON.stringify([scenes, plan]);
  if (key === scheduleKey) return;
  scheduleKey = key;
  $("#schedule").hidden = !plan.length;
  $("#schedule").replaceChildren(...plan.map(([time, scene]) => el("div", { className: "row" },
    el("span", {}, time, el("small", {}, `Bật cảnh “${scene}” hằng ngày`)),
    el("button", { type: "button", onclick: () => act("schedule", { time, scene: null }) }, "Xóa"))));
  $("#addSchedule").hidden = !scenes.length;
  $("#scheduleScene").replaceChildren(...scenes.map(s => new Option(s, s)));
  $("#scheduleHint").textContent = scenes.length ? "Lịch chỉ chạy khi ứng dụng đang mở hoặc chạy nền." : "Lưu ít nhất một cảnh ở trang Âm thanh để dùng mục này.";
}

/* ---------- nghe thử mù A/B ---------- */
const blind = { rounds: 5 };
/* Dò gu: mỗi lượt so thêm với bớt một vùng âm, rồi dịch EQ về phía được chọn; vòng hai bước nhỏ bằng nửa */
const TASTE = [[40, 30, 15, 0, 0, 0, 0, 0], [0, 0, 0, 10, 30, 30, 10, 0], [0, 0, 0, 0, 0, 15, 30, 40], [0, 15, 30, 25, 0, 0, 0, 0]];
const TASTE_NAME = "Gu của tôi";
function tasteMix(base, shape, k) {
  const g = base.map((x, i) => x + shape[i] * k), mean = g.reduce((a, b) => a + b) / 8; // trừ trung bình để bản to hơn không được lợi
  return g.map(x => Math.max(-60, Math.min(60, Math.round((x - mean) / 5) * 5)));
}
function tasteRound() {
  const n = blind.wins[0] + blind.wins[1], k = n < TASTE.length ? 1 : .5;
  blind.move = [TASTE[n % TASTE.length], k];
  blind.pair = [k, -k].map(x => ["", { gains: tasteMix(blind.base, blind.move[0], x) }]);
}
function blindStep(name) { for (const id of ["blindSetup", "tasteSetup", "blindRun", "blindDone"]) $("#" + id).hidden = id !== name; }
function blindRound() {
  if (blind.taste) tasteRound();
  blind.order = Math.random() < .5 ? [0, 1] : [1, 0];
  blind.heard = new Set();
  $("#blindRound").textContent = `Lượt ${blind.wins[0] + blind.wins[1] + 1} trên ${blind.rounds}. Nghe cả hai bản rồi chọn.`;
  $$("[data-hear]").forEach(b => b.setAttribute("aria-pressed", false));
  $$("[data-like]").forEach(b => (b.disabled = true));
}
// Trả lại đúng EQ, HearID và âm thanh không gian như trước khi thử
async function blindRestore() {
  const o = blind.before;
  blind.before = null;
  if (!o) return;
  const ok = await act("eq", o.eq.preset !== CUSTOM && presets[o.eq.preset] ? { preset: o.eq.preset } : { gains: o.eq.gains })
    && (!o.hearId.on || await act("hearId", { on: true })) && (!o.spatial.on || await act("spatial", o.spatial));
  if (!ok) toast("Chưa trả được EQ cũ. Hãy chọn lại ở trang Equalizer.");
}
function blindStart(taste) {
  Object.assign(blind, { taste, rounds: taste ? 8 : 5, base: Array(8).fill(0), before: structuredClone(data.state), wins: [0, 0] });
  blindStep("blindRun");
  blindRound();
}
$("#openTaste").onclick = () => { $("#blindTitle").textContent = "Dò EQ hợp gu"; blindStep("tasteSetup"); $("#blind").showModal(); };
$("#tasteStart").onclick = () => blindStart(true);
$("#openBlind").onclick = () => {
  $("#blindTitle").textContent = "Nghe thử mù A/B";
  blind.choices = [...Object.entries(data.profiles).map(([n, gains]) => [n, { gains }]), ...presets.map((p, preset) => [p.name, { preset }])];
  for (const id of ["#blindA", "#blindB"]) $(id).replaceChildren(...blind.choices.map(([n], i) => new Option(n, i)));
  const now = blind.choices.findIndex(([, c]) => c.preset === data.state.eq.preset);
  $("#blindA").value = Math.max(0, now);
  $("#blindB").value = now === 0 ? 1 : 0;
  blindStep("blindSetup");
  $("#blind").showModal();
};
$("#blindSetup").onsubmit = e => {
  e.preventDefault();
  if ($("#blindA").value === $("#blindB").value) return toast("Hãy chọn hai EQ khác nhau.");
  blind.pair = [blind.choices[$("#blindA").value], blind.choices[$("#blindB").value]];
  blindStart(false);
};
$$("[data-hear]").forEach(b => (b.onclick = async () => {
  const n = +b.dataset.hear;
  $$("[data-hear], [data-like]").forEach(x => (x.disabled = true));
  const ok = await act("eq", blind.pair[blind.order[n]][1]);
  if (ok) blind.heard.add(n);
  $$("[data-hear]").forEach(x => { x.disabled = false; if (ok) x.setAttribute("aria-pressed", x === b); });
  $$("[data-like]").forEach(x => (x.disabled = blind.heard.size < 2));
}));
$$("[data-like]").forEach(b => (b.onclick = async () => {
  const liked = blind.order[+b.dataset.like];
  blind.wins[liked]++;
  if (blind.taste) blind.base = blind.base.map((x, i) => x + blind.move[0][i] * blind.move[1] * (liked ? -.5 : .5));
  if (blind.wins[0] + blind.wins[1] < blind.rounds) return blindRound();
  if (blind.taste) {
    const gains = tasteMix(blind.base, TASTE[0], 0), part = (a, z) => gains.slice(a, z).reduce((x, y) => x + y) / (z - a);
    blind.best = 0;
    blind.pair = [[TASTE_NAME, { gains }]];
    $("#blindResult").textContent = `Gu của bạn: âm trầm ${db(part(0, 2))} dB, giọng hát ${db(part(3, 6))} dB, âm cao ${db(part(6, 8))} dB. Lưu thành cấu hình “${TASTE_NAME}”${TASTE_NAME in data.profiles ? " và thay bản cũ" : ""}?`;
    $("#blindUse").textContent = "Lưu và dùng";
    return blindStep("blindDone");
  }
  const best = blind.wins[0] > blind.wins[1] ? 0 : 1, [name] = blind.pair[best];
  blind.best = best;
  $("#blindResult").textContent = `Bạn chọn ${name} ${blind.wins[best]} trên ${blind.rounds} lượt.${blind.wins[best] === 3 ? " Kết quả sát nhau, có thể hai EQ nghe gần như nhau với bạn." : ""}`;
  $("#blindUse").textContent = `Dùng ${name}`;
  blindStep("blindDone");
}));
$("#blindUse").onclick = async () => { if ((!blind.taste || await act("saveProfile", { name: TASTE_NAME, ...blind.pair[0][1] })) && await act("eq", blind.pair[blind.best][1])) { blind.before = null; $("#blind").close(); } };
$$("#blind [data-close]").forEach(b => (b.onclick = () => $("#blind").close()));
$("#blind").onclose = blindRestore;

/* ---------- âm nền ---------- */
const sound = { player: new Audio(), urls: {}, kind: null };
sound.player.loop = true;
const drawSounds = () => $$("#sounds button").forEach(b => b.setAttribute("aria-pressed", b.dataset.kind === sound.kind && !sound.player.paused));
sound.player.onplay = drawSounds;
// Đã dừng (nút, phím media, hẹn giờ ngủ) thì gỡ hẳn, để chạm tai nghe hay phím phát không tự bật lại
sound.player.onpause = () => {
  if (!sound.player.paused) return;
  sound.kind = null;
  sound.player.removeAttribute("src");
  sound.player.load();
  drawSounds();
};
async function playSound(kind) {
  if (sound.kind === kind && !sound.player.paused) return sound.player.pause();
  sound.kind = kind;
  try {
    if (!sound.urls[kind]) {
      const r = await fetch("/api/sound?" + kind, { headers: { "X-Token": token } });
      if (!r.ok) throw new Error();
      sound.urls[kind] = URL.createObjectURL(await r.blob());
    }
    if (sound.kind !== kind) return; // đã bấm loại khác trong lúc tải
    if (sound.player.src !== sound.urls[kind]) sound.player.src = sound.urls[kind];
    await sound.player.play();
  } catch (e) { if (e.name !== "AbortError") toast("Không phát được âm nền."); }
}
$("#sounds").append(...[["rain", "Mưa"], ["ocean", "Sóng biển"], ["brown", "Ồn nâu"], ["white", "Ồn trắng"]].map(([kind, n]) =>
  el("button", { type: "button", "data-kind": kind, "aria-pressed": false, onclick: () => playSound(kind) }, n)));
$("#soundVolume").oninput = e => (sound.player.volume = (e.target.value / 100) ** 2);
sound.player.volume = .25;

let showSerial = false;
const secret = text => showSerial ? text : el("button", { type: "button", onclick: () => { showSerial = true; render(data); } }, "Hiện");
const appName = exe => exe.replace(/\.exe$/, "");
let rulesKey;
function renderRules(d) {
  const scenes = Object.keys(d.scenes), rules = Object.entries(d.rules);
  $("#hotkeyHint").textContent = d.blockedKeys.length
    ? `Ứng dụng khác đang dùng Ctrl+Alt+${d.blockedKeys.join(", ")}; các phím còn lại vẫn chạy`
    : `Ctrl+Alt+1 đến 4 đổi chế độ${scenes.length ? `, từ 5: ${scenes.slice(0, 5).join(", ")}` : ", 5 đến 9 bật các cảnh đã lưu"}`;
  const key = JSON.stringify([scenes, rules, d.recent]);
  if (key === rulesKey || $("#addRule").contains(document.activeElement)) return; // không đóng danh sách đang mở
  rulesKey = key;
  const free = d.recent.filter(e => !(e in d.rules));
  $("#rules").hidden = !rules.length;
  $("#rules").replaceChildren(...rules.map(([exe, scene]) => el("div", { className: "row" },
    el("span", {}, appName(exe), el("small", {}, `Bật cảnh “${scene}”`)),
    el("button", { type: "button", onclick: () => act("rule", { exe, scene: null }) }, "Xóa"))));
  $("#addRule").hidden = !scenes.length || !free.length;
  $("#ruleApp").replaceChildren(...free.map(e => new Option(appName(e), e)));
  $("#ruleScene").replaceChildren(...scenes.map(s => new Option(s, s)));
  $("#rulesHint").textContent = !scenes.length ? "Lưu ít nhất một cảnh ở trang Âm thanh để dùng mục này."
    : !free.length ? "Mở ứng dụng bạn muốn chọn vài giây rồi quay lại đây."
    : "Danh sách gồm các ứng dụng bạn vừa dùng. Cảnh được giữ nguyên khi rời ứng dụng, tới khi một quy tắc khác chạy.";
}

/* Hiện kết quả ngay khi bấm, rồi lấy trạng thái thật khi tai nghe trả lời */
const lastLevel = { 0: 11, 1: 1, 2: 6, 3: 11 };
let modeTurn = 0;
async function pickAmbient(name, body, mode, level) {
  const turn = ++modeTurn;
  levelDirty = Date.now() + 3000;
  showAmbient(mode, level);
  await act(name, body);
  if (turn !== modeTurn) return; // đã bấm tiếp, chờ lần bấm mới nhất
  levelDirty = 0;
  render(data);
}
const pickMode = mode => { clearTimeout(levelTimer); return pickAmbient("mode", { mode }, mode, lastLevel[mode]); };

/* ---------- dựng phần tĩnh và gắn sự kiện ---------- */
$("#sleepPick").append(...[15, 30, 45, 60, 90].map(n => el("button", { type: "button", onclick: () => act("sleep", { minutes: n }) }, `${n} phút`)));
$("#pauseAfter").oninput = e => {
  const seconds = +e.target.value;
  pauseDirty = true;
  drawPause(seconds);
  clearTimeout(pauseTimer);
  pauseTimer = setTimeout(() => { pauseDirty = false; act("pauseAfter", { seconds }); }, 250);
};
$("#sleepStop").onclick = () => act("sleep", { minutes: 0 });
$("#addSchedule").onsubmit = e => { e.preventDefault(); act("schedule", { time: $("#scheduleTime").value, scene: $("#scheduleScene").value }); };
$("#clearLog").onclick = async () => await ask("Xóa toàn bộ nhật ký nghe? Không khôi phục lại được.") && act("clearHistory");
$("#addRule").onsubmit = e => { e.preventDefault(); document.activeElement.blur(); act("rule", { exe: $("#ruleApp").value, scene: $("#ruleScene").value }); };
$$("[data-flag]").forEach(i => (i.onchange = () => act("flag", { key: i.dataset.flag, on: i.checked })));
$("#back").onchange = e => act("look", { key: "back", value: e.target.value });
$("#quit").onclick = async () => { if (await ask("Thoát hẳn Liberty Control? Phím tắt và tự đổi cảnh sẽ dừng.") && await act("quit")) window.close(); };
function show(name) {
  view = name;
  $$("nav button").forEach(b => b.dataset.view === name ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  $$("main > section").forEach(p => (p.hidden = !data?.state || p.dataset.page !== name));
  $("main").scrollTop = 0;
  syncPeak();
}
$$("nav button").forEach(b => (b.onclick = () => show(b.dataset.view)));

$("#accents").append(...Object.entries(ACCENTS).map(([id, n]) => el("button", {
  type: "button", role: "radio", "data-accent": id, ariaLabel: n, title: n, onclick: () => act("look", { key: "accent", value: id }) })));
$("#waveStyle").onchange = e => act("look", { key: "wave", value: e.target.value });
$("#saveScene").onsubmit = async e => {
  e.preventDefault();
  const name = $("#sceneName").value.trim().replace(/\s+/g, " ");
  if (name in data.scenes && !await ask(`Thay cảnh “${name}” đang có?`)) return;
  if (await act("saveScene", { name })) $("#sceneName").value = "";
};
const openMini = () => mini || window.open("/?mini", "liberty-mini", "popup,width=420,height=560");
$("#openMini").onclick = openMini;
document.addEventListener("keydown", e => {
  if (e.ctrlKey || e.altKey || e.metaKey || e.repeat || $("dialog[open]:not(#stage)") || !data?.state) return;
  if (e.target.matches("select, input:not([type=range], [type=checkbox])")) return;
  const mode = { 1: 0, 2: 2, 3: 1, 4: 3 }[e.key];
  if (mode !== undefined) pickMode(mode);
  else if (e.key.toLowerCase() === "m") openMini();
});
$("#modes").append(...[[0, "Chống ồn"], [2, "Bình thường"], [1, "Xuyên âm"], [3, "Máy bay"]].map(([m, n]) =>
  el("button", { role: "radio", "data-mode": m, onclick: () => pickMode(m) }, n)));
$("#level").oninput = e => {
  const level = +e.target.value, mode = level < 6 ? 1 : level === 6 ? 2 : 0;
  levelDirty = Date.now() + 3000;
  showAmbient(mode, level);
  clearTimeout(levelTimer);
  levelTimer = setTimeout(() => pickAmbient("level", { level }, mode, level), 70);
};
// Phím mũi tên trong nhóm nút chọn
$$('[role="radiogroup"]').forEach(g => g.addEventListener("keydown", e => {
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
  if (!step) return;
  e.preventDefault();
  const all = $$("button", g), next = all[(all.indexOf(document.activeElement) + step + all.length) % all.length];
  next.focus(); next.click();
}));

$$("[data-bool]").forEach(i => (i.onchange = async () => {
  const on = i.checked;
  if (i.dataset.confirm && !await ask(i.dataset.confirm)) { i.checked = !on; return; }
  act(i.dataset.bool, { on });
}));

const spatial = () => act("spatial", { on: $("#spatialOn").checked, tracking: +$("#spatialTracking").value, mode: +$("#spatialMode").value });
["#spatialOn", "#spatialTracking", "#spatialMode"].forEach(s => ($(s).onchange = spatial));

function pickEq(body) { clearTimeout(eqTimer); eqDirty = 0; act("eq", body); }
$("#bands").append(...BANDS.map(n => el("label", { className: "band" }, el("output"),
  el("input", { type: "range", min: -60, max: 60, step: 5, ariaLabel: `${n} Hz`, oninput: () => {
    const gains = readBands();
    drawEq(gains);
    eqDirty = Date.now() + 1500;
    clearTimeout(eqTimer);
    eqTimer = setTimeout(() => { eqDirty = 0; act("eq", { gains }); }, 90);
  } }), el("span", {}, n))));
$("#flat").onclick = () => pickEq({ gains: Array(8).fill(0) });
$("#save").onsubmit = async e => {
  e.preventDefault();
  const name = $("#profileName").value.trim().replace(/\s+/g, " "), gains = readBands();
  if (name in data.profiles && !await ask(`Thay cấu hình “${name}” đang có?`)) return;
  if (await act("saveProfile", { name, gains })) { $("#profileName").value = ""; pickEq({ gains }); }
};
$("#hearId").onchange = e => act("hearId", { on: e.target.checked });

$$("#wearing button").forEach(b => (b.onclick = () => { wearing = b.dataset.w; if (data) render(data); }));
$("#buttons tbody").append(...["Chạm 1 lần", "Chạm 2 lần", "Chạm 3 lần", "Nhấn giữ", "Vuốt lên", "Vuốt xuống"].map((name, row) =>
  el("tr", {}, el("th", { scope: "row" }, name), ...["trái", "phải"].map((side, col) => {
    const i = row * 2 + col, ids = row < 4 ? [6, 3, 2, 0, 1, 4, 5] : [row - 4];
    const sel = el("select", { "data-i": i, ariaLabel: `${name}, tai ${side}`, onchange: e => act("button", { index: i, wearing, action: +e.target.value }) },
      ...ids.map(id => new Option(ACTIONS[id], id)), new Option("Tắt", 15));
    return el("td", {}, sel);
  }))));
$("#cycle").append(...[[1, "Chống ồn"], [2, "Xuyên âm"], [4, "Bình thường"]].map(([bit, n]) =>
  el("label", { className: "row" }, el("span", {}, n), el("input", { type: "checkbox", className: "switch", value: bit, onchange: e => {
    const mask = $$("#cycle input").reduce((m, i) => m | (i.checked ? +i.value : 0), 0);
    if ([3, 5, 6, 7].includes(mask)) act("cycle", { wearing, mask });
    else { e.target.checked = true; toast("Cần chọn ít nhất hai chế độ."); }
  } }))));
$("#reset").onclick = async () => await ask("Đặt lại mọi thao tác chạm về mặc định của soundcore?") && act("resetButtons");

$("#easyOn").onchange = $("#easyWait").onchange = () => act("easyChat", { on: $("#easyOn").checked, wait: +$("#easyWait").value });
$("#offOn").onchange = $("#offIndex").onchange = () => act("autoOff", { on: $("#offOn").checked, index: +$("#offIndex").value });
$("#limitDb").append(...[75, 80, 85, 90, 95, 100].map(v => new Option(`${v} dB`, v)));
$("#limitOn").onchange = $("#limitDb").onchange = $("#limitRefresh").onchange = () =>
  act("limit", { on: $("#limitOn").checked, db: +$("#limitDb").value, refresh: +$("#limitRefresh").value });
$("#caseRows").append(...[["spatial", "Âm thanh không gian", 3], ["camera", "Chụp ảnh từ xa", 1], ["find", "Tìm thiết bị", 2], ["atmospheric", "Áp suất không khí", 0]].map(([key, n, index]) =>
  el("label", { className: "row" }, el("span", {}, n, el("small", {}, "Hiện mục này trên hộp sạc")), el("input", { type: "checkbox", className: "switch", "data-key": key, onchange: e => act("caseFeature", { index, on: e.target.checked }) }))),
  el("label", { className: "row" }, el("span", {}, "Ngôn ngữ hộp sạc"), el("select", { id: "caseLanguage", onchange: e => act("caseLanguage", { value: +e.target.value }) }, new Option("English", 1), new Option("日本語", 0), new Option("中文", 2))));
$("#theme").onchange = e => act("look", { key: "theme", value: e.target.value });

/* ---------- theo dõi trạng thái ---------- */
(async function watch() {
  applyTheme(); show(view);
  let failures = 0;
  if (code) await login().catch(() => {});
  for (;;) {
    try {
      if (!presets.length) presets = await api("presets");
      render(await api("state?" + (data?.v ?? "")));
      failures = 0;
    } catch (e) {
      if (++failures === 3) {
        $$("main > section").forEach(p => (p.hidden = true));
        $("#empty").hidden = false;
        $("#empty h2").textContent = "Ứng dụng đã dừng";
        $("#empty p").textContent = "Đóng cửa sổ này rồi mở lại Liberty Control.";
        $("#status").textContent = "Đã dừng";
      }
      await new Promise(r => setTimeout(r, 1000));
    }
  }
})();
