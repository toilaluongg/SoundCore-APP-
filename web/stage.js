/* SPDX-License-Identifier: GPL-3.0-only | Copyright (C) 2026 toilaluongg */
"use strict";
/* Phổ của âm thanh Windows đang phát, và Sân khấu 3D vẽ theo phổ đó (WebGL2, không thư viện) */

/* ---------- đọc và phân tích phổ ---------- */
const FFT = 2048, BARS = 64;
const LOW = 40, HIGH = 14000;

function fft(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) [re[i], re[j]] = [re[j], re[i]];
  }
  for (let len = 2; len <= n; len <<= 1) {
    const half = len / 2, step = n / len;
    for (let k = 0; k < half; k++) {
      const wr = COS[k * step], wi = SIN[k * step];
      for (let a = k; a < n; a += len) {
        const b = a + half, xr = re[b] * wr - im[b] * wi, xi = re[b] * wi + im[b] * wr;
        re[b] = re[a] - xr; im[b] = im[a] - xi;
        re[a] += xr; im[a] += xi;
      }
    }
  }
}
const COS = Float64Array.from({ length: FFT / 2 }, (_, i) => Math.cos(2 * Math.PI * i / FFT));
const SIN = Float64Array.from({ length: FFT / 2 }, (_, i) => -Math.sin(2 * Math.PI * i / FFT));
const HANN = Float64Array.from({ length: FFT }, (_, i) => .5 - .5 * Math.cos(2 * Math.PI * i / FFT));

// Năng lượng trung bình trên mỗi Hz của từng khoảng [edges[i], edges[i+1]]
function energies(ring, at, rate, edges) {
  const re = new Float64Array(FFT), im = new Float64Array(FFT);
  for (let i = 0; i < FFT; i++) re[i] = ring[(at + i) % FFT] * HANN[i];
  fft(re, im);
  return edges.slice(0, -1).map((lo, i) => {
    const a = lo * FFT / rate, b = Math.max(a + 1, edges[i + 1] * FFT / rate);
    let sum = 0;
    for (let k = Math.max(1, Math.floor(a)); k < b && k < FFT / 2; k++) sum += (re[k] ** 2 + im[k] ** 2) * (Math.min(b, k + 1) - Math.max(a, k));
    return sum / (b - a);
  });
}
const logEdges = (n, lo, hi) => Array.from({ length: n + 1 }, (_, i) => lo * (hi / lo) ** (i / n));

/* Nhận mẫu thô từ ứng dụng; mọi phân tích diễn ra trong trang, không lưu lại gì */
class Listener {
  constructor() { this.ring = new Float32Array(FFT); this.at = 0; this.rate = 48000; this.last = 0; this.stop = new AbortController(); }
  async run() {
    while (!this.stop.signal.aborted) {
      try {
        const r = await fetch("/api/pcm", { headers: { "X-Token": token }, signal: this.stop.signal });
        if (!r.ok) throw new Error();
        const reader = r.body.getReader();
        let rest = new Uint8Array(0), channels = 0;
        for (let c; !(c = await reader.read()).done;) {
          const buf = new Uint8Array(rest.length + c.value.length);
          buf.set(rest); buf.set(c.value, rest.length);
          let from = 0;
          if (!channels) {
            if (buf.length < 8) { rest = buf; continue; }
            [this.rate, channels] = new Uint32Array(buf.buffer, 0, 2);
            from = 8;
          }
          const size = channels * 4, frames = Math.floor((buf.length - from) / size);
          const x = new Float32Array(buf.slice(from, from + frames * size).buffer);
          for (let i = 0; i < x.length; i += channels) {
            this.ring[this.at] = channels > 1 ? (x[i] + x[i + 1]) / 2 : x[i];
            this.at = (this.at + 1) % FFT;
          }
          if (frames) this.last = performance.now();
          rest = buf.slice(from + frames * size);
        }
      } catch { /* mất kết nối hoặc đã dừng */ }
      if (!this.stop.signal.aborted) await new Promise(r => setTimeout(r, 1000));
    }
  }
  close() { this.stop.abort(); }
  get silent() { return performance.now() - this.last > 250; }
  measure(edges) { return this.silent ? null : energies(this.ring, this.at, this.rate, edges); }
}

/* ---------- EQ theo bài đang phát ---------- */
// Độ dốc phổ quen thuộc của nhạc đã hòa âm: năng lượng mỗi Hz giảm khoảng 4,5 dB mỗi quãng tám
function songGains(power) {
  const tilt = power.map((p, i) => 10 * Math.log10(p + 1e-12) + 4.5 * i);
  const mean = tilt.reduce((a, b) => a + b) / 8;
  const raw = tilt.map(x => (mean - x) * .4); // chỉ bù 40% để giữ chất của bài
  const soft = raw.map((x, i) => ((raw[i - 1] ?? x) + 2 * x + (raw[i + 1] ?? x)) / 4);
  return soft.map(x => Math.max(-50, Math.min(50, Math.round(x * 2) * 5)));
}
const songEdges = Array.from({ length: 9 }, (_, i) => 100 * 2 ** (i - .5));
let songBusy = null;
$("#songEq").onclick = async () => {
  if (songBusy) { songBusy.close(); return; }
  const ear = songBusy = new Listener(), button = $("#songEq"), sum = Array(8).fill(0);
  ear.run();
  let heard = 0;
  for (let i = 0; i < 100 && !ear.stop.signal.aborted; i++) {
    button.textContent = `Đang nghe, còn ${Math.ceil((100 - i) / 10)} giây. Bấm để dừng`;
    await new Promise(r => setTimeout(r, 100));
    const e = ear.measure(songEdges);
    if (e && e.some(x => x > 1e-6)) { heard++; e.forEach((x, k) => (sum[k] += x)); }
  }
  const stopped = ear.stop.signal.aborted;
  ear.close(); songBusy = null; button.textContent = "EQ theo bài đang phát";
  if (stopped) return;
  if (heard < 40) return toast("Chưa nghe đủ nhạc. Hãy phát một bài trên máy này rồi thử lại.");
  const before = data.state;
  const gains = songGains(sum.map(x => x / heard));
  if (await act("eq", { gains })) toast(before.spatial.on ? "Đã chỉnh EQ theo bài. Âm thanh không gian đã tắt vì đổi EQ." : "Đã chỉnh EQ theo bài này. Lưu cấu hình nếu bạn thích.");
};

/* ---------- Sân khấu ---------- */
const COLORS = { 0: [.30, .58, 1], 1: [1, .62, .22], 2: [.72, .76, 1], 3: [.22, .88, .74], blue: [.30, .58, 1], teal: [.22, .88, .74], green: [.42, .9, .4], orange: [1, .62, .22], rose: [1, .4, .62], violet: [.62, .45, 1] };
const ROWS = 128;
const HEAD = `#version 300 es
precision highp float;
uniform sampler2D S; uniform float head, t, bass, shock, aspect; uniform vec3 tint;
float h1(float n){ return fract(sin(n*127.1)*43758.5453); }
float spec(float u, float age){ return texture(S, vec2(u, (head-age+.5)/${ROWS}.)).r; }
vec3 alt(){ return mix(tint.gbr, tint, .35); }
`;
const SHADERS = {
  galaxy: [HEAD + `out vec3 c;
float rnd(uint k){ uint n=uint(gl_VertexID)*1664525u+k*1013904223u; n=(n^(n>>16))*0x45d9f3bu; n=(n^(n>>16))*0x45d9f3bu; n^=n>>16; return float(n&0xffffffu)/16777216.; }
void main(){
  float r=pow(rnd(1u),.75), far=step(.94,rnd(2u)), sp=rnd(4u)+rnd(5u)-1., a;
  a=floor(rnd(3u)*3.)*2.0944 + r*5.4 + sp*abs(sp)*(1.5-r*.7) + t*.07; // quay đều để cánh xoắn không bị quấn chặt dần
  float s=spec(r*.9, r*46.), ring=exp(-pow((r-shock*1.5)*8.,2.))*(1.-min(shock,1.)), up=rnd(6u)+rnd(7u)-1.;
  vec3 p=vec3(cos(a)*r, up*(.03+.16*exp(-r*7.)) + up*s*s*.26 + ring*.14, sin(a)*r)*(1.45+bass*.2);
  if(far>.5) p=vec3(rnd(8u)-.5, rnd(9u)-.5, rnd(10u)-.5)*5.;
  float w=-.8+sin(t*.11)*.2, y=p.y*cos(w)-p.z*sin(w), z=p.y*sin(w)+p.z*cos(w)+2.1;
  gl_Position=vec4(p.x*1.7/aspect, y*1.7, 0., z);
  float big=step(.988,rnd(11u));
  gl_PointSize=far>.5 ? 2.5 : (2.2+s*3.4+ring*5.+big*8.)*2./max(z,.4);
  vec3 arm=mix(tint, alt(), smoothstep(.35,1.,r)*.85);
  c=far>.5 ? vec3(.35) : mix(vec3(1.,.9,.78), arm, smoothstep(.02,.32,r))*(.1+s*s*.75+ring*.6+big*.25);
}`, `#version 300 es
precision highp float; in vec3 c; out vec4 o;
void main(){ float d=length(gl_PointCoord-.5)*2.; o=vec4(c*pow(max(0.,1.-d),1.8),1.); }`],
  ridge: [HEAD + `uniform float row, fill; out vec3 c;
void main(){
  float x=float(gl_VertexID/2)/255.*2.-1., low=float(gl_VertexID&1), f=row/70.;
  float s=spec(abs(x)*.92, row*1.5), wave=exp(-pow((f-shock*1.2)*9.,2.))*(1.-min(shock,1.));
  float y=s*s*.95*exp(-x*x*1.1)+wave*.22 + .012*sin(x*9.+t+row*.6);
  float z=1.+f*3.4;
  vec2 q=vec2(x*2.6/aspect*1.25, -.78+y*1.25)/z + vec2(0., .62*f);
  q.y -= low*(fill>.5 ? 2. : (.0045+.004*s)/sqrt(z));
  gl_Position=vec4(q,0.,1.);
  c=fill>.5 ? vec3(.008,.011,.018) : mix(tint,alt(),f)*(.35+s*1.3+wave)*(1.-f*.72);
}`, `#version 300 es
precision highp float; in vec3 c; out vec4 o; void main(){ o=vec4(c,1.); }`],
  aurora: [HEAD + `out vec2 uv;
void main(){ uv=vec2(gl_VertexID&1, gl_VertexID>>1)*4.-1.; gl_Position=vec4(uv,0.,1.); }`, HEAD + `in vec2 uv; out vec4 o;
float noise(float x){ float i=floor(x), f=fract(x); f=f*f*(3.-2.*f); return mix(h1(i),h1(i+1.),f); }
void main(){
  vec3 col=mix(vec3(.006,.01,.026), tint*.05, .5-.5*uv.y);
  vec2 g=floor((uv*vec2(aspect,1.)+2.)*110.); float st=h1(g.x+g.y*317.);
  col+=step(.9972,st)*(.35+.35*sin(t*1.5+st*9000.))*smoothstep(-.4,.4,uv.y);
  for(float k=0.;k<4.;k++){
    float x=uv.x*aspect, base=-.42+k*.17+.16*sin(x*1.3+t*.22+k*1.9)+.07*sin(x*3.1-t*.31+k);
    float s=spec(abs(fract(x*.22+k*.21+t*.008)*2.-1.)*.85, k*5.), v=uv.y-base;
    float rays=.35+.65*noise(x*(16.+k*5.)+t*(.8+k*.2)+k*40.), tall=.16+s*.85;
    col+=mix(tint,alt(),clamp(v*1.4+k*.12,0.,1.))*smoothstep(-.015,.03,v)*exp(-max(v,0.)/tall*2.6)*rays*(.14+s*1.05);
  }
  float d=length(uv*vec2(aspect,1.)-vec2(0.,-.5));
  col+=tint*exp(-pow((d-shock*2.4)*7.,2.))*(1.-min(shock,1.))*.5;
  o=vec4(1.-exp(-col*1.5),1.);
}`],
};

const stage = { on: false, style: "galaxy", bars: new Float32Array(BARS), top: 1e-4 };
const stageEdges = logEdges(BARS, LOW, HIGH);

function stageInit() {
  const gl = $("#scene").getContext("webgl2", { antialias: true, alpha: false, powerPreference: "high-performance" });
  if (!gl) return false;
  const build = ([vs, fs]) => {
    const p = gl.createProgram();
    for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
      const s = gl.createShader(type);
      gl.shaderSource(s, src); gl.compileShader(s); gl.attachShader(p, s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) console.error(gl.getShaderInfoLog(s));
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    const at = {};
    for (const n of ["S", "head", "t", "bass", "shock", "aspect", "tint", "row", "fill"]) at[n] = gl.getUniformLocation(p, n);
    return { p, at };
  };
  stage.programs = Object.fromEntries(Object.entries(SHADERS).map(([k, v]) => [k, build(v)]));
  gl.bindVertexArray(gl.createVertexArray());
  gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, BARS, ROWS, 0, gl.RED, gl.UNSIGNED_BYTE, new Uint8Array(BARS * ROWS));
  for (const [k, v] of [["MIN_FILTER", "LINEAR"], ["MAG_FILTER", "LINEAR"], ["WRAP_S", "CLAMP_TO_EDGE"], ["WRAP_T", "REPEAT"]]) gl.texParameteri(gl.TEXTURE_2D, gl["TEXTURE_" + k], gl[v]);
  stage.gl = gl;
  return true;
}

function stageFrame(now) {
  if (!stage.on) return;
  requestAnimationFrame(stageFrame);
  const { gl } = stage, c = gl.canvas, dt = Math.min(.1, (now - stage.then) / 1000);
  stage.then = now;
  const dpr = Math.min(devicePixelRatio, 1.5), w = Math.round(c.clientWidth * dpr), h = Math.round(c.clientHeight * dpr);
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }

  // phổ: thang dB tự cân theo đoạn to nhất gần đây, lên nhanh xuống chậm
  const e = stage.ear.measure(stageEdges);
  if (e) {
    const tilted = e.map((x, i) => x * stageEdges[i] ** 1.3);
    stage.top = Math.max(1e-4, stage.top * .999, ...tilted);
    tilted.forEach((x, i) => stage.target[i] = Math.max(0, 1 + 10 * Math.log10(x / stage.top + 1e-9) / 42));
  } else stage.target.forEach((_, i) => stage.target[i] = .1 + .07 * Math.sin(now / 900 + i * .35)); // im lặng: thở nhẹ
  for (let i = 0; i < BARS; i++) {
    const d = stage.target[i] - stage.bars[i];
    stage.bars[i] += d * (1 - Math.exp(-dt * (d > 0 ? 26 : 5)));
  }
  const low = stage.bars.slice(0, 12).reduce((a, b) => a + b) / 12;
  stage.bass += (low - stage.bass) * (1 - Math.exp(-dt * 9));
  stage.step += dt * 40;
  while (stage.step >= 1) {
    stage.step--;
    stage.head = (stage.head + 1) % ROWS;
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, stage.head, BARS, 1, gl.RED, gl.UNSIGNED_BYTE, Uint8Array.from(stage.bars, x => Math.min(255, x * 255)));
  }

  // đổi chế độ trên tai nghe: sóng xung kích và chuyển màu
  const s = data?.state, mode = s?.mode ?? 2;
  if (mode !== stage.mode) { stage.mode = mode; stage.shock = 0; stageHud(); }
  stage.shock += dt * .75;
  const want = COLORS[data?.accent === "mode" || !data ? mode : data.accent];
  stage.tint = stage.tint.map((x, i) => x + (want[i] - x) * (1 - Math.exp(-dt * 2.5)));

  const { p, at } = stage.programs[stage.style];
  gl.viewport(0, 0, w, h);
  gl.clearColor(.008, .011, .018, 1); gl.clear(gl.COLOR_BUFFER_BIT);
  gl.useProgram(p);
  gl.uniform1i(at.S, 0); gl.uniform1f(at.head, stage.head); gl.uniform1f(at.t, (now - stage.began) / 1000 + 20);
  gl.uniform1f(at.bass, stage.bass); gl.uniform1f(at.shock, stage.shock); gl.uniform1f(at.aspect, w / h); gl.uniform3fv(at.tint, stage.tint);
  if (stage.style === "galaxy") {
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE);
    gl.drawArrays(gl.POINTS, 0, 45000);
    gl.disable(gl.BLEND);
  } else if (stage.style === "ridge") {
    for (let r = 69; r >= 0; r--) { // từ xa tới gần, mặt trước che nét phía sau
      gl.uniform1f(at.row, r);
      for (const fill of [1, 0]) { gl.uniform1f(at.fill, fill); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 512); }
    }
  } else gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
}

function stageHud() {
  const s = data?.state;
  if (s) [$("#stageMode").textContent, $("#stageLevel").textContent] = describe(s.mode, s.level);
  $$("#stageStyles button").forEach(b => { const on = b.dataset.style === stage.style; b.setAttribute("aria-checked", on); b.tabIndex = on ? 0 : -1; });
  $$("#stageModes button").forEach(b => { const on = +b.dataset.mode === s?.mode; b.setAttribute("aria-checked", on); b.tabIndex = on ? 0 : -1; });
  stageWake();
}
function stageWake() {
  $("#stage").classList.remove("idle");
  clearTimeout(stage.idle);
  stage.idle = setTimeout(() => $("#stage").classList.add("idle"), 3500);
}
const STYLES = ["galaxy", "ridge", "aurora"];
function stageStyle(name) { stage.style = name; stageHud(); }

async function openStage() {
  if (stage.on || !data?.state) return;
  $("#stage").showModal();
  if (!stage.gl && !stageInit()) { $("#stage").close(); return toast("Máy này chưa bật tăng tốc đồ họa nên không mở được Sân khấu."); }
  const now = performance.now();
  Object.assign(stage, { on: true, ear: new Listener(), target: new Float32Array(BARS), bass: 0, step: 0, head: stage.head ?? 0, mode: data.state.mode, shock: 0,
    then: now, began: stage.began ?? now, tint: COLORS[data.accent === "mode" ? data.state.mode : data.accent] });
  stage.ear.run();
  stageHud();
  requestAnimationFrame(stageFrame);
  try { await document.documentElement.requestFullscreen(); } catch { /* vẫn dùng được trong cửa sổ */ }
  try { stage.lock = await navigator.wakeLock.request("screen"); } catch { /* không bắt buộc */ }
  if (!stage.on) stage.lock?.release();
}
$("#stage").onclose = () => {
  stage.on = false;
  stage.ear?.close();
  stage.lock?.release(); stage.lock = null;
  clearTimeout(stage.idle);
  if (document.fullscreenElement) document.exitFullscreen();
};
document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement && stage.on) $("#stage").close(); });
$("#stage").onpointermove = $("#stage").onpointerdown = $("#stage").onkeydown = stageWake;
$("#stageClose").onclick = () => $("#stage").close();
$("#openStage").onclick = openStage;
$$("#stageStyles button").forEach(b => (b.onclick = () => stageStyle(b.dataset.style)));
$("#stageModes").append(...[[0, "Chống ồn"], [2, "Bình thường"], [1, "Xuyên âm"], [3, "Máy bay"]].map(([m, n]) =>
  el("button", { role: "radio", "data-mode": m, onclick: () => pickMode(m) }, n)));
document.addEventListener("keydown", e => {
  if (e.ctrlKey || e.altKey || e.metaKey || e.repeat || e.target.matches("select, input:not([type=range], [type=checkbox])")) return;
  const key = e.key.toLowerCase();
  if (stage.on && key === "s") stageStyle(STYLES[(STYLES.indexOf(stage.style) + 1) % STYLES.length]);
  else if (key === "f" && !mini) stage.on ? $("#stage").close() : $("dialog[open]") || openStage();
});
