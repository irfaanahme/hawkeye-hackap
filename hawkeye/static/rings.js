// Hero graphic: two recorder clocks drawn in a WebGL fragment shader (no libraries, works offline).
// Outer solid ring = camera A. Inner dashed ring = camera B, behind by the measured offset.
// Both CCTV feeds play inside a separate camera to the right of the dial.
// On load the clocks lock by themselves; afterwards scrolling, or dragging B's hand, locks them.
const canvas = document.getElementById("rings");
const hero = document.getElementById("top");
const pin = hero?.querySelector(".hero-pin");
const stateText = document.getElementById("rings-state");
const hint = document.getElementById("rings-hint");
const toast = document.getElementById("rings-toast");
const reduced = matchMedia("(prefers-reduced-motion: reduce)");
const gl = canvas?.getContext("webgl", { antialias: false, alpha: false, powerPreference: "high-performance" });

const scene = { offset: 46.985, resolved: true, elapsed: null, urlA: null, urlB: null, anchorsA: [], anchorsB: [], title: "", version: 0 };
function takeScene(detail) {
  if (!detail) return;
  scene.offset = Number.isFinite(detail.offset) ? Math.abs(detail.offset) : 46.985;
  scene.resolved = !!detail.aligned;
  scene.elapsed = detail.elapsed;
  scene.anchorsA = detail.anchorsA ?? [];
  scene.anchorsB = detail.anchorsB ?? [];
  scene.title = detail.caseTitle ?? "";
  scene.version++;
  setVideo(videos.a, detail.urlA);
  setVideo(videos.b, detail.urlB);
}
const videos = { a: makeVideo(), b: makeVideo() };
function makeVideo() {
  const v = document.createElement("video");
  v.muted = true; v.loop = true; v.playsInline = true; v.preload = "auto"; v.crossOrigin = "anonymous";
  return v;
}
function setVideo(v, url) {
  if (!url || v.dataset.src === url) return;
  v.dataset.src = url; v.src = url; v.play().catch(() => {});
}
document.addEventListener("hawkeye:scene", e => takeScene(e.detail));
window.hawkeyeVideos = videos; // lets the film recorder keep the dial's footage in step with its frame clock
takeScene(window.hawkeyeScene);

const VERT = "attribute vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }";
const FRAG = `
precision highp float;
uniform vec2 uCenter; uniform float uRad; uniform float uTime; uniform float uSec;
uniform float uSpan; uniform float uLock; uniform float uFlash; uniform vec2 uTilt; uniform vec3 uAcc;
uniform sampler2D uTexA; uniform sampler2D uTexB; uniform float uVid; uniform float uSeam; uniform float uGrab;
uniform sampler2D uFaceA; uniform sampler2D uFaceB; uniform float uFace;
uniform float uPA[8]; uniform float uPB[8]; uniform float uN; uniform float uOff;
#define TAU 6.28318530718
float hash(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
mat3 rotX(float a){ float c = cos(a), s = sin(a); return mat3(1.0,0.0,0.0, 0.0,c,s, 0.0,-s,c); }
mat3 rotY(float a){ float c = cos(a), s = sin(a); return mat3(c,0.0,-s, 0.0,1.0,0.0, s,0.0,c); }
float line(float d, float w){ return exp(-d * d / (w * w)); }
float halo(float d, float w){ return w * w / (d * d + w * w); }
float roundedCase(vec2 p, vec2 halfSize, float corner) {
  vec2 q = abs(p) - halfSize + vec2(corner);
  return length(max(q, vec2(0.0))) + min(max(q.x, q.y), 0.0) - corner;
}
float ticks(float a, float r, float rot, float inner, float outer, float px, float count){
  float f = (a - rot) / TAU * count; float k = floor(f + 0.5);
  float major = step(mod(k, 5.0), 0.5);
  float d = abs(f - k) * TAU / count * r;
  float lo = mix(inner + (outer - inner) * 0.45, inner, major);
  float band = smoothstep(lo - px, lo + px, r) * smoothstep(outer + px, outer - px, r);
  return band * smoothstep(px * 1.6, 0.0, d - mix(0.0012, 0.003, major)) * mix(0.5, 1.0, major);
}
void main(){
  vec2 s = (gl_FragCoord.xy - uCenter) / uRad;
  vec3 ro = vec3(0.0, 0.0, -3.2); vec3 rd = normalize(vec3(s, 3.2));
  mat3 R = rotY(uTilt.x) * rotX(uTilt.y);
  vec3 n = R * vec3(0.0, 0.0, 1.0);
  float t = -dot(ro, n) / dot(rd, n);
  vec2 p = ((ro + rd * t) * R).xy;
  float px = 1.25 / uRad;
  float r = length(p);
  float a = mod(atan(p.x, p.y), TAU);
  float angA = uSec / 60.0 * TAU;
  float span = uSpan * (1.0 - uLock);
  float angB = angA - span;
  float locked = smoothstep(0.97, 1.0, uLock);
  vec3 col = vec3(0.0);

  // Background: a faint polar grid spreading out from the dial, and warm backlight.
  float far = smoothstep(1.28, 1.4, r) * smoothstep(3.6, 1.6, r);
  for (int i = 0; i < 4; i++) {
    float R0 = 1.5 + float(i) * float(i + 2) * 0.17;
    col += vec3(1.0) * line(r - R0, px) * step(0.5, fract(a / TAU * R0 * 110.0)) * (0.16 / R0) * far;
  }
  float fs = a / TAU * 24.0;
  float spoke = abs(fract(fs + 0.5) - 0.5) * TAU / 24.0 * r;
  col += vec3(1.0) * smoothstep(px * 1.3, 0.0, spoke) * step(0.45, fract(r * 5.0)) * 0.05 * far;
  col += uAcc * halo(r, 1.3) * (0.035 + 0.05 * locked);
  col += vec3(0.6, 0.7, 0.8) * halo(r - 1.0, 0.35) * 0.012;

  // The separate camera has a silver bezel, protective hood and mounting foot.
  vec2 camera = p - vec2(1.90, 0.0);
  float rear = roundedCase(camera - vec2(0.15, 0.08), vec2(0.58, 0.4), 0.11);
  float front = roundedCase(camera, vec2(0.59, 0.41), 0.095);
  float hood = roundedCase(camera - vec2(0.045, 0.42), vec2(0.65, 0.057), 0.043);
  float foot = min(roundedCase(camera + vec2(0.0, 0.54), vec2(0.09, 0.16), 0.046),
                   roundedCase(camera + vec2(0.0, 0.70), vec2(0.27, 0.045), 0.035));
  float edge = max(px, 0.004);
  vec3 housing = vec3(0.08, 0.09, 0.12) * (1.0 - smoothstep(-px, px, rear));
  housing += vec3(0.105, 0.115, 0.14) * (1.0 - smoothstep(-px, px, front));
  housing += vec3(0.32, 0.34, 0.38) * line(front, edge);
  housing += vec3(0.23, 0.25, 0.29) * line(hood, edge);
  housing += vec3(0.13, 0.14, 0.17) * (1.0 - smoothstep(-px, px, foot));
  housing += vec3(0.20, 0.22, 0.26) * line(foot, edge);
  col += housing;

  // Radar sweep trailing camera A's second hand.
  float trail = mod(angA - a, TAU);
  float sweep = exp(-trail * 3.2) * smoothstep(1.0, 0.94, r) * smoothstep(0.0, 0.25, r);
  col += (vec3(1.0) * 0.065 + uAcc * 0.05 * locked) * sweep;

  // Both feeds share the camera lens. The recorder hands stay on the adjacent clock.
  float lensR = 0.295;
  float cameraR = length(camera);
  float lens = 1.0 - smoothstep(lensR - 0.014, lensR, cameraR);
  col += vec3(0.32, 0.35, 0.39) * line(cameraR - 0.34, edge * 1.8);
  col += vec3(0.12, 0.14, 0.21) * halo(cameraR - 0.31, 0.019);
  col = mix(col, vec3(0.022, 0.025, 0.044), lens * 0.97);
  if (uVid > 0.5 && lens > 0.0) {
    vec2 q = camera / lensR;
    q *= 1.0 + 0.09 * dot(q, q);
    vec2 uv = vec2(0.5 + q.x * 0.5 * 0.5625 * 1.15, 0.5 + q.y * 0.5 * 1.0);
    vec3 ca = texture2D(uTexA, uv).rgb;
    vec3 cb = texture2D(uTexB, uv).rgb;
    float side = smoothstep(-0.006, 0.006, q.x - uSeam);
    float la = dot(ca, vec3(0.299, 0.587, 0.114));
    float lb = dot(cb, vec3(0.299, 0.587, 0.114));
    float l = mix(pow(la, 1.1) * 1.2, pow(lb, 1.1) * 0.95, side);
    float v = l * 0.62 * (1.0 - 0.55 * dot(q, q)) * (0.92 + 0.08 * sin(gl_FragCoord.y * 1.7));
    col += vec3(v) * lens + uAcc * v * 0.35 * locked * lens;
    col += vec3(0.75) * line(q.x - uSeam, 0.005) * lens * (1.0 - 0.6 * locked);
  }

  // The printed dial: numerals, rim text and the maker's mark. Camera B's print turns with its clock.
  if (uFace > 0.5) {
    vec2 uvA = 0.5 + p / 2.5;
    if (max(abs(uvA.x - 0.5), abs(uvA.y - 0.5)) < 0.5) col += texture2D(uFaceA, uvA).a * vec3(1.0);
    float rotB = -span;
    vec2 qb = vec2(cos(rotB) * p.x - sin(rotB) * p.y, sin(rotB) * p.x + cos(rotB) * p.y);
    vec2 uvB = 0.5 + qb / 2.5;
    if (max(abs(uvB.x - 0.5), abs(uvB.y - 0.5)) < 0.5) col += texture2D(uFaceB, uvB).a * vec3(0.62);
  }

  // Matched crossings: pips on both rings. When the clocks lock they line up and become spokes of light.
  for (int i = 0; i < 8; i++) {
    if (float(i) >= uN) break;
    float aPA = uPA[i] / 60.0 * TAU;
    vec2 eA = vec2(sin(aPA), cos(aPA));
    float dpa = length(p - eA);
    col += mix(vec3(1.0), uAcc, locked) * (line(dpa, 0.017) + halo(dpa, 0.02) * 0.25);
    float aPB = (uPB[i] + uOff * uLock) / 60.0 * TAU;
    vec2 eB = vec2(sin(aPB), cos(aPB));
    float dpb = length(p - eB * 0.70);
    col += mix(vec3(0.62), uAcc, locked) * (line(dpb, 0.015) + halo(dpb, 0.016) * 0.2);
    float perp = length(p - eA * clamp(dot(p, eA), 0.70, 1.0));
    col += uAcc * (line(perp, max(px, 0.0035)) * 0.95 + halo(perp, 0.012) * 0.2) * locked;
  }

  // Camera A: solid outer ring, minute ticks, sweeping hand.
  col += vec3(0.95) * (line(r - 1.0, max(px, 0.0024)) * 0.95 + halo(r - 1.0, 0.012) * 0.08);
  col += vec3(0.9) * ticks(a, r, 0.0, 0.86, 0.965, px, 60.0);
  col += vec3(1.0) * line(r - 1.13, px) * 0.12 * step(0.55, fract(a / TAU * 240.0));
  vec2 dA = vec2(sin(angA), cos(angA));
  float hA = length(p - dA * clamp(dot(p, dA), -0.07, 0.84));
  col += vec3(1.0) * (line(hA, max(px, 0.005)) + halo(hA, 0.006) * 0.18);

  // Camera B: dashed grey ring that turns with its own clock. Brighter while being dragged.
  float g = 0.52 + 0.3 * uGrab;
  float dash = step(0.42, fract((a - angB) / TAU * 96.0));
  col += vec3(g) * line(r - 0.70, max(px, 0.0022)) * dash;
  col += vec3(g) * ticks(a, r, angB, 0.615, 0.665, px, 60.0) * 0.9;
  vec2 dB = vec2(sin(angB), cos(angB));
  float along = dot(p, dB);
  float hB = length(p - dB * clamp(along, -0.05, 0.76));
  col += vec3(g) * line(hB, max(px, 0.0045 + 0.002 * uGrab)) * step(0.38, fract(along * 26.0));
  float knob = length(p - dB * 0.79);
  col += mix(vec3(g), uAcc, 0.6) * (line(knob, 0.022 + 0.01 * uGrab) * 0.9) * (1.0 - locked);

  // The disagreement: an accent arc from B round to A. It shrinks to nothing as the clocks lock.
  float rel = mod(a - angB, TAU);
  float inArc = step(rel, span) * smoothstep(0.0, 0.03, rel) * smoothstep(0.0, 0.03, span - rel);
  float dArc = r - 0.79;
  col += uAcc * (line(dArc, max(px, 0.005)) * 1.1 + halo(dArc, 0.014) * 0.35) * inArc;

  // The lock: one accent ring, a flash and warm light.
  col += uAcc * line(r - 0.79, max(px, 0.004)) * locked;
  col += uAcc * line(r - 0.79 - uFlash * 0.3, 0.01 + 0.06 * (1.0 - uFlash)) * uFlash * 0.9;
  col += uAcc * halo(r, 0.5) * (0.10 * locked + 0.25 * uFlash);

  // Hub, dust, depth.
  col += vec3(1.0) * (line(r, 0.02) + halo(r, 0.012) * 0.15);
  col += vec3(1.0) * halo(r, 0.9) * 0.035;
  vec2 cell = floor(gl_FragCoord.xy / 3.0);
  float h = hash(cell);
  col += vec3(step(0.9986, h) * (0.45 + 0.55 * sin(uTime * 1.7 + h * 80.0))) * 0.4;
  col += (hash(gl_FragCoord.xy + fract(uTime) * 100.0) - 0.5) * 0.035;
  gl_FragColor = vec4(vec3(0.024) + col, 1.0);
}`;

function compile(type, source) {
  const shader = gl.createShader(type);
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
  return shader;
}
function accent() {
  const hex = getComputedStyle(document.documentElement).getPropertyValue("--acc").trim().replace("#", "");
  const v = parseInt(hex.length === 3 ? hex.replace(/./g, c => c + c) : hex, 16);
  return Number.isFinite(v) ? [(v >> 16 & 255) / 255, (v >> 8 & 255) / 255, (v & 255) / 255] : [1, .42, .17];
}
const ease = t => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
const TAU = Math.PI * 2;

function start() {
  const program = gl.createProgram();
  gl.attachShader(program, compile(gl.VERTEX_SHADER, VERT));
  gl.attachShader(program, compile(gl.FRAGMENT_SHADER, FRAG));
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(program, "p");
  gl.enableVertexAttribArray(loc);
  gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const names = ["uCenter", "uRad", "uTime", "uSec", "uSpan", "uLock", "uFlash", "uTilt", "uAcc", "uTexA", "uTexB", "uVid", "uSeam", "uGrab",
    "uFaceA", "uFaceB", "uFace", "uPA", "uPB", "uN", "uOff"];
  const U = Object.fromEntries(names.map(n => [n, gl.getUniformLocation(program, n)]));
  gl.uniform3fv(U.uAcc, accent());

  // Video textures
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
  const textures = [0, 1].map(unit => {
    const tex = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0 + unit);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([0, 0, 0, 255]));
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
    return tex;
  });
  gl.uniform1i(U.uTexA, 0);
  gl.uniform1i(U.uTexB, 1);
  function upload() {
    let ok = 0;
    [videos.a, videos.b].forEach((v, i) => {
      if (v.readyState < 2) return;
      gl.activeTexture(gl.TEXTURE0 + i);
      gl.bindTexture(gl.TEXTURE_2D, textures[i]);
      try { gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, v); ok++; } catch { /* not decodable yet */ }
    });
    if (videos.a.readyState >= 2 && videos.b.readyState >= 2 && Math.abs(videos.a.currentTime - videos.b.currentTime) > 0.15 && !videos.b.seeking) videos.b.currentTime = videos.a.currentTime;
    return ok === 2;
  }

  // The printed dial faces, painted once with Canvas 2D in the site's own fonts, then sampled by the shader.
  const FACE = 2048, K = FACE / 2.5;
  const faceTex = [2, 3].map(unit => {
    const tex = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0 + unit);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([0, 0, 0, 0]));
    return tex;
  });
  gl.uniform1i(U.uFaceA, 2);
  gl.uniform1i(U.uFaceB, 3);
  function ringText(ctx, text, r, size, alpha) {
    ctx.font = "400 " + size + "px 'Geist Mono', Menlo, monospace";
    ctx.fillStyle = "rgba(255,255,255," + alpha + ")";
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    const circ = TAU * r * K, gap = size * 0.28;
    let full = "", ang = 0;
    while (ctx.measureText(full + text).width + (full + text).length * gap < circ) full += text;
    const step = (circ - ctx.measureText(full).width - full.length * gap) / Math.max(1, full.length);
    for (const ch of full) {
      const w = ctx.measureText(ch).width + gap + step;
      ctx.save(); ctx.rotate(ang + w / 2 / (r * K)); ctx.fillText(ch, 0, -r * K); ctx.restore();
      ang += w / (r * K);
    }
  }
  function paintFaces() {
    const a = document.createElement("canvas"), b = document.createElement("canvas");
    a.width = a.height = b.width = b.height = FACE;
    const ca = a.getContext("2d"), cb = b.getContext("2d");
    ca.translate(FACE / 2, FACE / 2); cb.translate(FACE / 2, FACE / 2);
    // Numerals outside camera A's ring
    ca.fillStyle = "rgba(255,255,255,.62)";
    ca.font = "400 " + Math.round(0.046 * K) + "px 'Geist Mono', Menlo, monospace";
    ca.textAlign = "center"; ca.textBaseline = "middle";
    for (let i = 0; i < 12; i++) {
      const ang = i / 12 * TAU;
      ca.fillText(String(i * 5).padStart(2, "0"), Math.sin(ang) * 1.075 * K, -Math.cos(ang) * 1.075 * K);
    }
    // Fine degree ruler
    for (let i = 0; i < 360; i++) {
      const ang = i / 360 * TAU, long = i % 10 === 0;
      ca.strokeStyle = "rgba(255,255,255," + (long ? .34 : .16) + ")";
      ca.lineWidth = long ? 2 : 1.2;
      ca.beginPath();
      ca.moveTo(Math.sin(ang) * 1.165 * K, -Math.cos(ang) * 1.165 * K);
      ca.lineTo(Math.sin(ang) * (long ? 1.19 : 1.176) * K, -Math.cos(ang) * (long ? 1.19 : 1.176) * K);
      ca.stroke();
    }
    const where = scene.title ? scene.title.toUpperCase() + "  ·  " : "";
    ringText(ca, "CAMERA A  ·  REFERENCE CLOCK  ·  " + where + "RECORDER 01  ·  ", 1.225, Math.round(0.028 * K), .34);
    ca.font = "500 " + Math.round(0.03 * K) + "px 'Geist Mono', Menlo, monospace";
    ca.fillStyle = "rgba(255,255,255,.7)"; ca.fillText("A", -0.47 * K, 0);
    ca.fillStyle = "rgba(255,255,255,.42)"; ca.fillText("B", 0.47 * K, 0);
    // The maker's mark under the hub
    ca.fillStyle = "rgba(255,255,255,.88)";
    ca.font = "italic 400 " + Math.round(0.09 * K) + "px 'Instrument Serif', Georgia, serif";
    ca.fillText("HawkEye", 0, 0.24 * K);
    ca.fillStyle = "rgba(255,255,255,.5)";
    ca.font = "400 " + Math.round(0.021 * K) + "px 'Geist Mono', Menlo, monospace";
    ca.fillText("CLOCK RECONCILIATION  ·  OFFLINE", 0, 0.315 * K);
    // Camera B's rim text, which turns with B's clock
    ringText(cb, "CAMERA B  ·  RECORDER 02  ·  CLOCK DRIFT  ·  ", 0.745, Math.round(0.024 * K), .55);
    [[a, 2], [b, 3]].forEach(([c, unit], i) => {
      gl.activeTexture(gl.TEXTURE0 + unit);
      gl.bindTexture(gl.TEXTURE_2D, faceTex[i]);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c);
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    });
    gl.uniform1f(U.uFace, 1);
  }
  let paintedVersion = -1;
  const fontsReady = Promise.all([
    document.fonts.load("400 40px 'Geist Mono'"), document.fonts.load("italic 400 40px 'Instrument Serif'"),
  ]).catch(() => {});
  function syncScene() {
    if (paintedVersion === scene.version) return;
    paintedVersion = scene.version;
    fontsReady.then(paintFaces);
    const pa = new Float32Array(8), pb = new Float32Array(8);
    scene.anchorsA.slice(0, 8).forEach((v, i) => { pa[i] = v; });
    scene.anchorsB.slice(0, 8).forEach((v, i) => { pb[i] = v; });
    gl.uniform1fv(U.uPA, pa);
    gl.uniform1fv(U.uPB, pb);
    gl.uniform1f(U.uN, scene.resolved ? Math.min(8, scene.anchorsA.length) : 0);
  }

  const view = { w: 0, h: 0, dpr: 1, cx: 0, cy: 0, rad: 1 };
  function resize() {
    view.dpr = Math.min(devicePixelRatio || 1, 1.75);
    const rect = canvas.getBoundingClientRect();
    view.w = Math.max(1, Math.round(rect.width * view.dpr));
    view.h = Math.max(1, Math.round(rect.height * view.dpr));
    canvas.width = view.w; canvas.height = view.h;
    gl.viewport(0, 0, view.w, view.h);
    const narrow = rect.width < 760;
    view.cx = narrow ? view.w * 0.33 : view.w * 0.64;
    view.cy = narrow ? view.h * 0.745 : view.h * 0.5;
    view.rad = narrow ? Math.min(view.w * 0.21, view.h * 0.15) : Math.min(view.h * 0.26, view.w * 0.122);
    // CSS position of the dial, for the hint and the toast
    const cssX = view.cx / view.dpr, cssY = (view.h - view.cy) / view.dpr, cssR = view.rad / view.dpr;
    pin.style.setProperty("--dial-x", cssX + "px");
    pin.style.setProperty("--dial-y", cssY + "px");
    pin.style.setProperty("--dial-r", cssR + "px");
  }
  new ResizeObserver(resize).observe(canvas);
  resize();

  let visible = true;
  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    for (const v of [videos.a, videos.b]) visible ? v.play().catch(() => {}) : v.pause();
  }).observe(hero);

  const tilt = { x: 0, y: 0, tx: 0, ty: 0, touched: -1e9 };
  addEventListener("pointermove", event => {
    if (event.pointerType !== "mouse" || drag.active) return;
    tilt.tx = (event.clientX / innerWidth - 0.66) * 0.5;
    tilt.ty = (event.clientY / innerHeight - 0.5) * -0.38;
    tilt.touched = performance.now();
  }, { passive: true });

  // Modes: intro (locks itself), scroll (scroll drives it), drag (visitor turns B), won (celebration).
  const t0 = performance.now();
  let mode = "wait", modeAt = t0, lock = 0, flash = 0, wasLocked = false, label = "", last = t0, angA = 0, grab = 0;
  const drag = { active: false, lock: 0, id: null };
  const setMode = m => { mode = m; modeAt = performance.now(); pin.dataset.mode = m; };
  setMode("wait");
  const begin = () => { if (mode === "wait") setMode(reduced.matches ? "scroll" : "intro"); };
  document.addEventListener("hawkeye:ready", () => setTimeout(begin, 250));
  if (document.body.classList.contains("ready")) setTimeout(begin, 250);
  setTimeout(begin, 4000);

  function pointerLock(event) {
    const rect = canvas.getBoundingClientRect();
    const x = (event.clientX - rect.left) * view.dpr - view.cx;
    const y = (view.h - (event.clientY - rect.top) * view.dpr) - view.cy;   // GL space: y up
    const angPointer = (Math.atan2(x, y) + TAU) % TAU;                      // clockwise from 12 o'clock
    const span = scene.offset / 60 * TAU;
    const rel = ((angA - angPointer) % TAU + TAU) % TAU; // how far B is behind A
    return { dist: Math.hypot(x, y) / view.rad, lock: rel > span ? (rel - span < (TAU - span) / 2 ? 0 : 1) : 1 - rel / span };
  }
  canvas.addEventListener("pointerdown", event => {
    if (!scene.resolved || mode === "won") return;
    const hit = pointerLock(event);
    if (hit.dist < 0.45 || hit.dist > 1.25) return;
    drag.active = true; drag.id = event.pointerId; drag.lock = hit.lock;
    try { canvas.setPointerCapture(event.pointerId); } catch { /* synthetic or already released */ }
    setMode("drag");
  });
  canvas.addEventListener("pointermove", event => {
    if (!drag.active || event.pointerId !== drag.id) {
      if (event.pointerType === "mouse") { const h = pointerLock(event); canvas.style.cursor = scene.resolved && h.dist > 0.45 && h.dist < 1.25 ? "grab" : ""; }
      return;
    }
    canvas.style.cursor = "grabbing";
    let l = pointerLock(event).lock;
    if (l > 0.965) l = 1;                       // the sticky last stretch
    drag.lock = l;
    if (l === 1) win();
  });
  const release = event => {
    if (!drag.active || event.pointerId !== drag.id) return;
    drag.active = false; canvas.style.cursor = "";
    if (mode === "drag") setMode("scroll");
  };
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);

  function win() {
    drag.active = false;
    setMode("won");
    const took = Number.isFinite(scene.elapsed) ? scene.elapsed.toFixed(1) + " s" : "a few seconds";
    toast.querySelector("b").textContent = "You found it: +" + scene.offset.toFixed(3) + " s.";
    toast.querySelector("span").textContent = "HawkEye found the same shift on its own in " + took + ", from the video alone.";
    toast.classList.remove("show"); void toast.offsetWidth; toast.classList.add("show");
  }

  function frame(now) {
    requestAnimationFrame(frame);
    const dt = Math.min(0.05, (now - last) / 1000); last = now;
    const time = (now - t0) / 1000;
    const travel = Math.max(1, (hero.offsetHeight - innerHeight) * 0.8);
    const scrolled = clamp(scrollY / travel);
    const elapsed = (performance.now() - modeAt) / 1000;

    // Pick the lock target for the current mode.
    let target = 0, follow = 7;
    if (mode === "intro") {
      if (scrollY > 40) setMode("scroll");
      // 0–0.5 s hold, 0.5–2.1 s sweep to lock, hold to 3.6 s, drift back by 5.8 s.
      target = elapsed < 0.5 ? 0 : elapsed < 2.1 ? ease((elapsed - 0.5) / 1.6) : elapsed < 3.6 ? 1 : elapsed < 5.8 ? 1 - ease((elapsed - 3.6) / 2.2) : 0;
      follow = 40;
      if (elapsed >= 5.8) setMode("scroll");
    } else if (mode === "drag") {
      target = drag.lock; follow = 30;
    } else if (mode === "won") {
      target = 1; follow = 30;
      if (elapsed > 3.4) { setMode("scroll"); toast.classList.remove("show"); }
    } else {
      target = scrolled;
    }
    if (!scene.resolved) target = Math.min(target, 0.3);
    lock += (target - lock) * (reduced.matches ? 1 : 1 - Math.exp(-dt * follow));
    if (Math.abs(target - lock) < 1e-4) lock = target;
    hero.style.setProperty("--lock", (mode === "scroll" ? lock : scrolled).toFixed(3));

    const isLocked = lock >= 0.985;
    if (isLocked && !wasLocked) {
      flash = 1;
      if (!reduced.matches) { pin.classList.remove("jolt"); void pin.offsetWidth; pin.classList.add("jolt"); }
    }
    wasLocked = isLocked;
    flash = Math.max(0, flash - dt * 1.1);
    grab += ((drag.active ? 1 : 0) - grab) * 0.15;
    hint.classList.toggle("show", scene.resolved && mode === "scroll" && scrolled < 0.05 && !isLocked);

    const text = !scene.resolved ? "Clocks unresolved · not enough shared footage"
      : isLocked ? "Clocks locked · +" + scene.offset.toFixed(3) + " s on camera B"
      : "Clocks " + (scene.offset * (1 - lock)).toFixed(3) + " s apart";
    if (text !== label) { label = text; stateText.textContent = text; }

    if (!visible) return;
    if (now - tilt.touched > 3000 && !reduced.matches) { tilt.tx = Math.sin(now / 4200) * 0.16; tilt.ty = Math.cos(now / 5200) * 0.1; }
    if (drag.active) { tilt.tx *= 0.9; tilt.ty *= 0.9; }
    tilt.x += (tilt.tx - tilt.x) * 0.06; tilt.y += (tilt.ty - tilt.y) * 0.06;
    const sec = reduced.matches ? 6 : 5.995 + time * (drag.active ? 0.15 : 1);
    angA = (sec / 60 * TAU) % TAU;
    const vid = upload();
    syncScene();
    gl.uniform1f(U.uOff, scene.offset);
    gl.uniform2f(U.uCenter, view.cx, view.cy);
    gl.uniform1f(U.uRad, view.rad);
    gl.uniform1f(U.uTime, time);
    gl.uniform1f(U.uSec, sec);
    gl.uniform1f(U.uSpan, scene.offset / 60 * TAU);
    gl.uniform1f(U.uLock, lock);
    gl.uniform1f(U.uFlash, flash);
    gl.uniform2f(U.uTilt, tilt.x, tilt.y);
    gl.uniform1f(U.uVid, vid ? 1 : 0);
    gl.uniform1f(U.uSeam, reduced.matches ? 0 : Math.sin(time * 0.35) * 0.22);
    gl.uniform1f(U.uGrab, grab);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  requestAnimationFrame(frame);
}

try {
  if (!gl) throw new Error("WebGL unavailable");
  start();
} catch (error) {
  hero?.classList.add("no-gl");
  console.warn("HawkEye rings:", error.message);
}
