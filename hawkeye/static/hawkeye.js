// HawkEye front end. Every number on the page comes from the reconstruction API.
import { bindFootageImport } from "./footage-import.js";

const $ = id => document.getElementById(id);
const NS = "http://www.w3.org/2000/svg";
const reduced = matchMedia("(prefers-reduced-motion: reduce)");
const finePointer = matchMedia("(hover: hover) and (pointer: fine)");
const preferred = ["service-entrance", "annex-holdout", "epfl-lab-archive", "limited-overlap"];

const state = { cases: [], current: null, result: null, clock: "raw", event: null, running: false, asking: false };
const film = { scene: null, p: 0, target: 0, drawn: -1, locked: false, order: "", caption: -1, auto: null };
const live = { stream: null, token: null, busy: false, timer: null, events: 0 };
const visible = new Set();
let scrolled = true;

/* ———————————————————————————— helpers */
const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
const lerp = (a, b, t) => a + (b - a) * t;
const easeInOut = t => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

function node(tag, text, className) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text != null) el.textContent = text;
  return el;
}
function svg(tag, attrs = {}, parent) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  parent?.append(el);
  return el;
}
async function request(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : "Request failed (" + response.status + ").");
  }
  return response.json();
}
const send = (url, body) => request(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const caseUrl = path => "/api/cases/" + encodeURIComponent(state.current.id) + "/" + path;
const footageUrl = clip => caseUrl("footage/" + encodeURIComponent(clip));
const evidenceUrl = (event, suffix = "") => caseUrl("runs/" + state.result.run + "/evidence/") + encodeURIComponent(event.id) + suffix + ".jpg";

function clockTime(seconds, ms = true) {
  if (seconds == null || !Number.isFinite(seconds)) return "Unresolved";
  const relative = state.result?.time_basis === "relative";
  const millis = Math.round(seconds * 1000);
  const total = relative ? Math.abs(millis) : ((millis % 86400000) + 86400000) % 86400000;
  const prefix = relative && millis < 0 ? "−" : "";
  const whole = Math.floor(total / 1000);
  const hms = [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60].map(v => String(v).padStart(2, "0")).join(":");
  return prefix + (ms ? hms + "." + String(total % 1000).padStart(3, "0") : hms);
}
const signed = (v, digits = 3) => (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(digits);
const action = e => ({ entered: "Person enters", exited: "Person exits", door_opened: "Door opens", seen: "Person observed" })[e.event] || e.event;
const clipInfo = name => state.result?.clips.find(c => c.clip === name);

/* ———————————————————————————— curtain */
const curtain = { start: performance.now(), done: false };
function curtainTick(now) {
  if (curtain.done) return;
  const t = (now - curtain.start) / 1000;
  $("curtain-a").textContent = clockTime(64800 + t * 7.3);
  $("curtain-b").textContent = clockTime(64753 + t * 5.1);
  requestAnimationFrame(curtainTick);
}
requestAnimationFrame(curtainTick);
async function liftCurtain() {
  if (curtain.done) return;
  await document.fonts?.ready.catch(() => {});
  const wait = Math.max(0, 900 - (performance.now() - curtain.start));
  await new Promise(r => setTimeout(r, wait));
  curtain.done = true;
  $("curtain").classList.add("lift");
  document.body.classList.add("ready");
  document.dispatchEvent(new CustomEvent("hawkeye:ready"));
  setTimeout(() => $("curtain").classList.add("gone"), reduced.matches ? 0 : 1050);
}

/* ———————————————————————————— scene model */
function buildScene(result) {
  if (!result) return null;
  const A = result.reference, B = result.target;
  const byId = new Map(result.events.map(e => [e.id, e]));
  const aligned = result.alignment.status === "aligned";
  const offset = aligned ? result.alignment.offset : 0;
  const pairs = aligned ? (result.alignment.anchors ?? []).map(a => ({ a: byId.get(a.reference), b: byId.get(a.target), residual: a.residual })).filter(p => p.a && p.b) : [];
  const first = pairs[0] ?? null;
  let order = null;
  if (first) {
    const pick = anchor => result.events
      .filter(e => e.camera === anchor.camera && !e.shared && e.zone !== anchor.zone && e.aligned != null)
      .sort((x, y) => Math.abs(x.aligned - anchor.aligned) - Math.abs(y.aligned - anchor.aligned))[0];
    const ea = pick(first.a), eb = pick(first.b);
    if (ea && eb) order = [ea, eb];
  }
  return { A, B, aligned, offset, pairs, first, order, events: result.events, residual: result.alignment.residual, reason: result.alignment.reason, review: result.alignment.review?.text };
}
const timeAt = (scene, e, p) => (e.camera === scene.B ? e.recorded + scene.offset * p : e.recorded);

/* ———————————————————————————— 01 hero */
const hero = { a: $("hero-a"), b: $("hero-b"), startA: 0, startB: 0, seam: 50, seamTarget: 50, touched: 0 };
function setHero(scene) {
  const r = state.result;
  const clipA = r?.clips.find(c => c.camera === r.reference);
  const clipB = r?.clips.find(c => c.camera === r.target);
  for (const [video, clip, key] of [[hero.a, clipA, "startA"], [hero.b, clipB, "startB"]]) {
    if (!clip) { video.removeAttribute("src"); video.load(); continue; }
    hero[key] = clip.recorded_start;
    const url = footageUrl(clip.clip);
    if (video.dataset.src !== url) { video.dataset.src = url; video.src = url; video.play().catch(() => {}); }
  }
  document.dispatchEvent(new CustomEvent("hawkeye:scene", { detail: window.hawkeyeScene = {
    offset: scene?.aligned ? scene.offset : null, aligned: !!scene?.aligned, elapsed: r?.elapsed ?? null,
    // Matched crossings as seconds on each recorder's own clock, for the pips on the hero dial.
    anchorsA: (scene?.pairs ?? []).slice(0, 8).map(p => ((p.a.recorded % 60) + 60) % 60),
    anchorsB: (scene?.pairs ?? []).slice(0, 8).map(p => ((p.b.recorded % 60) + 60) % 60),
    caseTitle: state.current?.title ?? "",
    urlA: clipA ? footageUrl(clipA.clip) : null, urlB: clipB ? footageUrl(clipB.clip) : null,
  } }));
}
function heroTick(now) {
  const { a, b } = hero;
  if (a.readyState >= 2 && b.readyState >= 2) {
    const ta = hero.startA + a.currentTime, tb = hero.startB + b.currentTime;
    $("live-a").textContent = clockTime(ta);
    $("live-b").textContent = clockTime(tb);
    $("live-delta").textContent = signed(ta - tb, 1) + " s";
    if (Math.abs(a.duration - b.duration) < 1 && Math.abs(a.currentTime - b.currentTime) > .12 && !b.seeking) b.currentTime = a.currentTime;
  }
  if (now - hero.touched > 2600 && !reduced.matches) hero.seamTarget = 50 + Math.sin(now / 1900) * 7;
  hero.seam = lerp(hero.seam, hero.seamTarget, .09);
  $("split").style.setProperty("--seam", hero.seam.toFixed(2) + "%");
}
function moveSeam(event) {
  const rect = $("footage").getBoundingClientRect();
  hero.seamTarget = clamp(100 * (event.clientX - rect.left) / rect.width, 6, 94);
  hero.touched = performance.now();
}
$("footage").addEventListener("pointermove", event => { if (event.pointerType === "mouse") moveSeam(event); });
$("split").addEventListener("pointerdown", event => { if (event.pointerType !== "mouse") moveSeam(event); });
$("split").addEventListener("pointermove", event => { if (event.pointerType !== "mouse" && event.pressure > 0) moveSeam(event); });

/* ———————————————————————————— 02 problem */
const statement = $("problem-title");
statement.innerHTML = statement.textContent.split(" ").map(w => '<span class="w' + (/backwards/.test(w) ? " hot-word" : "") + '">' + w + "</span>").join(" ");
const words = [...statement.querySelectorAll(".w")];
function setProblem(scene) {
  const rows = $("receipt-rows");
  rows.replaceChildren();
  $("stamp").hidden = true;
  if (!scene?.order) {
    $("receipt-verdict").textContent = scene ? (scene.reason ?? "No matched crossings in this archive.") : "";
    return;
  }
  const sorted = [...scene.order].sort((x, y) => x.recorded - y.recorded);
  for (const e of sorted) {
    const li = node("li");
    li.dataset.camera = e.camera;
    const what = node("div");
    what.append(node("strong", e.zone), node("small", action(e) + " · camera " + e.camera));
    li.append(node("time", clockTime(e.recorded)), what, node("span", "CAM " + e.camera, "cam-tag"));
    rows.append(li);
  }
  const [first, second] = sorted;
  const gap = Math.abs(second.recorded - first.recorded).toFixed(1);
  const alignedFirst = [...scene.order].sort((x, y) => timeAt(scene, x, 1) - timeAt(scene, y, 1))[0];
  const flips = alignedFirst.id !== first.id;
  $("receipt-verdict").innerHTML = "";
  $("receipt-verdict").append("By recorder time, ", node("b", first.zone), " comes ", node("b", gap + " s"), " before ", node("b", second.zone), ".");
  $("stamp").hidden = false;
  $("stamp").textContent = flips ? "Out of order" : "Clocks disagree";
}
function problemTick() {
  const rect = $("problem").getBoundingClientRect();
  const p = clamp(-rect.top / Math.max(1, rect.height - innerHeight));
  const lit = Math.round(clamp(p / .5) * words.length);
  words.forEach((w, i) => { w.classList.toggle("on", i < lit); w.classList.toggle("hot", i < lit && w.classList.contains("hot-word")); });
  $("receipt").classList.toggle("in", p > .18);
  [...$("receipt-rows").children].forEach((li, i) => li.classList.toggle("in", p > .28 + i * .1));
  $("receipt-verdict").classList.toggle("in", p > .5);
  $("stamp").classList.toggle("in", p > .64);
}

/* ———————————————————————————— 03 reconstruction stage */
const stage = { svg: $("stage-svg"), els: null, W: 0, H: 0, x: null };
function buildStage(scene) {
  const root = stage.svg;
  [...root.children].forEach(c => { if (c.tagName !== "desc") c.remove(); });
  stage.els = null;
  if (!scene) return;
  const times = scene.events.flatMap(e => [e.recorded, timeAt(scene, e, 1)]);
  const t0 = Math.min(...times) - 2, t1 = Math.max(...times) + 2;
  const span = t1 - t0;
  const step = [5, 10, 15, 20, 30, 60, 120, 300, 600].find(s => span / s <= 8) ?? 1200;
  const g = name => svg("g", { class: name }, root);
  const gTicks = g("ticks"), gTracks = g("tracks"), gWires = g("wires"), gPips = g("pips"), gLabels = g("labels");
  const els = { t0, t1, step, ticksA: [], ticksB: [], pips: [], wires: [], bursts: [], zones: [] };
  els.trackA = svg("line", { class: "trk-line" }, gTracks);
  els.trackB = svg("line", { class: "trk-line" }, gTracks);
  els.labelA = svg("text", { class: "trk-label a" }, gTracks); els.labelA.textContent = "CAM " + scene.A;
  els.labelB = svg("text", { class: "trk-label b" }, gTracks); els.labelB.textContent = "CAM " + scene.B;
  for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) {
    const line = svg("line", { class: "tick" }, gTicks), text = svg("text", { class: "tick-label", "text-anchor": "middle" }, gTicks);
    text.textContent = clockTime(t, false);
    els.ticksA.push({ t, line, text });
  }
  for (let t = Math.floor((t0 - Math.max(0, scene.offset)) / step) * step; t <= t1 - Math.min(0, scene.offset); t += step) {
    const line = svg("line", { class: "tick" }, gTicks), text = svg("text", { class: "tick-label b", "text-anchor": "middle" }, gTicks);
    text.textContent = clockTime(t, false);
    els.ticksB.push({ t, line, text });
  }
  for (const pair of scene.pairs) {
    els.wires.push({ pair, path: svg("path", { class: "wire" }, gWires) });
    els.bursts.push({ e: pair.a, el: svg("circle", { class: "ring-burst", r: 9 }, gWires) });
  }
  const anchors = new Set(scene.pairs.flatMap(p => [p.a.id, p.b.id]));
  for (const e of scene.events) {
    const cam = e.camera === scene.A ? "a" : "b";
    const isAnchor = anchors.has(e.id);
    const halo = isAnchor ? svg("circle", { class: "pip-halo " + cam, r: 11 }, gPips) : null;
    const dot = svg("circle", { class: "pip " + cam + (isAnchor ? "" : " solo"), r: isAnchor ? 5.5 : 4 }, gPips);
    dot.addEventListener("pointerenter", () => showTip(e, dot));
    dot.addEventListener("pointerleave", () => { $("stage-tip").hidden = true; });
    dot.addEventListener("click", () => { selectEvent(e); $("workspace").scrollIntoView({ behavior: reduced.matches ? "auto" : "smooth" }); });
    els.pips.push({ e, dot, halo, cam });
  }
  if (scene.order) for (const e of scene.order) {
    const cam = e.camera === scene.A ? "a" : "b";
    const text = svg("text", { class: "zone-label " + cam, "text-anchor": "middle" }, gLabels);
    text.textContent = e.zone;
    els.zones.push({ e, text, cam });
  }
  if (scene.first) {
    els.gap = svg("g", { class: "gap-tag" }, gLabels);
    els.gapRect = svg("rect", { rx: 8, height: 24 }, els.gap);
    els.gapText = svg("text", { "text-anchor": "middle", "dominant-baseline": "central" }, els.gap);
  }
  stage.els = els;
  layoutStage();
}
function layoutStage() {
  const els = stage.els;
  if (!els) return;
  const rect = stage.svg.getBoundingClientRect();
  stage.W = rect.width; stage.H = rect.height;
  const W = stage.W, H = Math.max(180, stage.H);
  const mL = W < 600 ? 50 : 84, mR = 14;
  const yA = Math.round(H * .26), yB = Math.round(H * .74);
  Object.assign(els, { yA, yB, mL, mR });
  stage.x = t => mL + (t - els.t0) / (els.t1 - els.t0) * (W - mL - mR);
  for (const [line, y] of [[els.trackA, yA], [els.trackB, yB]]) { line.setAttribute("x1", mL); line.setAttribute("x2", W - mR); line.setAttribute("y1", y); line.setAttribute("y2", y); }
  els.labelA.setAttribute("x", 0); els.labelA.setAttribute("y", yA + 4);
  els.labelB.setAttribute("x", 0); els.labelB.setAttribute("y", yB + 4);
  const compact = W < 600;
  els.ticksA.forEach(({ t, line, text }, i) => {
    const x = stage.x(t);
    line.setAttribute("x1", x); line.setAttribute("x2", x); line.setAttribute("y1", yA - 16); line.setAttribute("y2", yA - 9);
    text.setAttribute("x", x); text.setAttribute("y", yA - 24);
    text.style.display = compact && i % 2 ? "none" : "";
  });
  stage.drawn = -1;
  drawStage(film.p);
}
// Grey while the clocks disagree, warming into the single accent colour as they converge.
const ACCENT = (() => { const h = getComputedStyle(document.documentElement).getPropertyValue("--acc").trim().replace("#", ""); const v = parseInt(h, 16); return Number.isFinite(v) ? [v >> 16 & 255, v >> 8 & 255, v & 255] : [255, 106, 43]; })();
function hueAt(p) { const k = p * p; return "rgb(" + ACCENT.map(c => Math.round(118 + (c - 118) * k)).join(" ") + ")"; }
if (navigator.userAgentData?.brands?.some(b => /Chromium/.test(b.brand))) document.documentElement.classList.add("refract");
function drawStage(p) {
  const els = stage.els, scene = film.scene;
  if (!els || !scene || !stage.x) return;
  const { yA, yB, mL, mR } = els, W = stage.W, x = stage.x;
  const compact = W < 600;
  els.ticksB.forEach(({ t, line, text }, i) => {
    const px = x(t + scene.offset * p);
    const shown = px >= mL - 1 && px <= W - mR + 1;
    line.setAttribute("x1", px); line.setAttribute("x2", px); line.setAttribute("y1", yB + 9); line.setAttribute("y2", yB + 16);
    text.setAttribute("x", px); text.setAttribute("y", yB + 30);
    line.style.opacity = text.style.opacity = shown ? 1 : 0;
    text.style.display = compact && i % 2 ? "none" : "";
  });
  for (const pip of els.pips) {
    const px = x(timeAt(scene, pip.e, p)), py = pip.cam === "a" ? yA : yB;
    pip.dot.setAttribute("cx", px); pip.dot.setAttribute("cy", py);
    pip.halo?.setAttribute("cx", px); pip.halo?.setAttribute("cy", py);
  }
  const color = hueAt(p), mid = (yA + yB) / 2;
  for (const { pair, path } of els.wires) {
    const xa = x(pair.a.recorded), xb = x(timeAt(scene, pair.b, p));
    path.setAttribute("d", `M${xa} ${yA + 8} C${xa} ${mid} ${xb} ${mid} ${xb} ${yB - 8}`);
    path.style.stroke = color;
  }
  for (const { e, el } of els.bursts) { el.setAttribute("cx", x(e.recorded)); el.setAttribute("cy", yA); }
  for (const { e, text, cam } of els.zones) {
    text.setAttribute("x", x(timeAt(scene, e, p)));
    text.setAttribute("y", cam === "a" ? yA + 24 : yB - 18);
  }
  if (els.gap) {
    const xa = x(scene.first.a.recorded), xb = x(timeAt(scene, scene.first.b, p));
    const gap = Math.abs(scene.first.a.recorded - timeAt(scene, scene.first.b, p));
    els.gapText.textContent = "Δ " + gap.toFixed(3) + " s";
    const w = 104, cx = clamp((xa + xb) / 2, mL + w / 2, W - mR - w / 2);
    els.gapRect.setAttribute("x", cx - w / 2); els.gapRect.setAttribute("y", mid - 12); els.gapRect.setAttribute("width", w);
    els.gapText.setAttribute("x", cx); els.gapText.setAttribute("y", mid);
    $("stage-flash").style.setProperty("--fx", (100 * xa / W).toFixed(1) + "%");
  }
}
function showTip(e, dot) {
  const scene = film.scene;
  const tip = $("stage-tip");
  const box = $("stage").getBoundingClientRect(), d = dot.getBoundingClientRect();
  tip.replaceChildren(node("b", e.zone + " · camera " + e.camera), node("span", action(e)), node("br"),
    node("span", "Recorder " + clockTime(e.recorded)), node("br"), node("span", "Now " + clockTime(timeAt(scene, e, film.p))));
  tip.style.left = d.left - box.left + d.width / 2 + "px";
  tip.style.top = d.top - box.top + "px";
  tip.hidden = false;
}

const captions = scene => scene.aligned && scene.first ? [
  "Two recorders. One crossing. They disagree by " + Math.abs(scene.first.a.recorded - scene.first.b.recorded).toFixed(1) + " seconds.",
  "HawkEye finds " + scene.pairs.length + " crossings that both cameras saw.",
  "It slides camera " + scene.B + "'s clock until every one of them lines up.",
  signed(scene.offset) + " s on camera " + scene.B + ". The events fall back into order.",
] : ["Too little shared footage. HawkEye keeps the recorder clocks and refuses to guess."];

function setRecon(scene) {
  film.scene = scene;
  film.locked = false; film.order = ""; film.caption = -1; film.drawn = -1;
  $("reconstruct").classList.remove("locked");
  buildStage(scene);
  $("challenge").hidden = state.current?.source !== "synthetic";
  $("play").hidden = !scene?.aligned;
  $("reconstruct").classList.toggle("unresolved", !scene?.first);
  document.querySelector(".order").hidden = !scene?.order;
  $("order-cards").replaceChildren();
  $("order-verdict").textContent = "";
  if (scene?.order) {
    for (const e of scene.order) {
      const card = node("div", null, "order-card");
      card.dataset.camera = e.camera; card.dataset.id = e.id;
      card.append(node("span", "CAM " + e.camera, "cam-tag"), node("strong", e.zone), node("time", ""));
      $("order-cards").append(card);
    }
  }
  reconDraw(film.p, true);
}
function reconDraw(p, force = false) {
  const scene = film.scene;
  if (!scene) return;
  if (!force && Math.abs(p - film.drawn) < 1e-5) return;
  film.drawn = p;
  drawStage(p);
  $("recon-progress").style.transform = "scaleX(" + p.toFixed(4) + ")";
  const list = captions(scene);
  const phase = list.length === 1 ? 0 : p < .1 ? 0 : p < .42 ? 1 : p < .985 ? 2 : 3;
  if (phase !== film.caption) {
    film.caption = phase;
    const span = $("recon-caption");
    span.textContent = list[phase];
    span.classList.remove("swap"); void span.offsetWidth; if (!reduced.matches) span.classList.add("swap");
  }
  if (!scene.first) {
    $("gauge-value").textContent = "Unresolved"; $("gauge-unit").textContent = "";
    $("gauge-label").textContent = "Clock correction"; $("gauge-sub").textContent = scene.reason ?? "unresolved";
    $("ro-a").textContent = "—"; $("ro-b").textContent = "—"; $("ro-b-sub").textContent = "original recorder time";
    return;
  }
  const { a, b } = scene.first;
  const bt = timeAt(scene, b, p);
  const gap = Math.abs(a.recorded - bt);
  const locked = p >= .985;
  $("gauge-value").textContent = gap.toFixed(3);
  $("gauge-unit").textContent = "s";
  $("gauge-label").textContent = locked ? "Gap after alignment" : "Gap at the doorway";
  $("gauge-sub").textContent = locked ? "median mismatch over " + scene.pairs.length + " crossings: " + Math.round(scene.residual * 1000) + " ms" : "between camera " + scene.A + " and camera " + scene.B;
  $("ro-a").textContent = clockTime(a.recorded);
  $("ro-b").textContent = clockTime(bt);
  $("ro-b-sub").textContent = p < .005 ? "original recorder time" : signed(scene.offset * p) + " s applied";
  if (locked !== film.locked) {
    film.locked = locked;
    const section = $("reconstruct");
    section.classList.remove("locked"); void section.offsetWidth;
    section.classList.toggle("locked", locked);
    $("play-label").textContent = locked ? "Replay the alignment" : "Align the recordings";
    $("order-label").textContent = locked ? "Reconstructed order" : "Recorder order";
  }
  if (scene.order) {
    const sorted = [...scene.order].sort((x, y) => timeAt(scene, x, p) - timeAt(scene, y, p));
    const key = sorted.map(e => e.id).join();
    const cards = $("order-cards");
    for (const card of cards.children) {
      const e = scene.order.find(o => o.id === card.dataset.id);
      card.querySelector("time").textContent = clockTime(timeAt(scene, e, p));
    }
    if (key !== film.order) {
      const before = new Map([...cards.children].map(c => [c.dataset.id, c.getBoundingClientRect().left]));
      for (const e of sorted) cards.append(cards.querySelector('[data-id="' + e.id + '"]'));
      if (film.order && !reduced.matches) for (const card of cards.children) {
        const dx = before.get(card.dataset.id) - card.getBoundingClientRect().left;
        if (dx) card.animate([{ transform: "translateX(" + dx + "px)" }, { transform: "none" }], { duration: 700, easing: "cubic-bezier(.32,.72,0,1)" });
      }
      film.order = key;
    }
    const d = timeAt(scene, sorted[1], p) - timeAt(scene, sorted[0], p);
    $("order-verdict").textContent = locked
      ? sorted[0].zone + ", then " + sorted[1].zone + " " + d.toFixed(1) + " s later."
      : sorted[0].zone + " comes " + d.toFixed(1) + " s before " + sorted[1].zone + ".";
  }
}
function reconScroll() {
  const sec = $("reconstruct");
  const rect = sec.getBoundingClientRect();
  const scrollable = rect.height - innerHeight;
  if (reduced.matches || scrollable < 10) return;
  const raw = clamp(-rect.top / scrollable);
  film.target = clamp((raw - .1) / .72);
}
function reconBounds() {
  const sec = $("reconstruct");
  const top = sec.getBoundingClientRect().top + scrollY;
  const scrollable = sec.offsetHeight - innerHeight;
  return { start: top + scrollable * .1, end: top + scrollable * .84, top };
}
function playAlignment() {
  if (!film.scene?.aligned) return;
  if (reduced.matches || $("reconstruct").offsetHeight <= innerHeight + 10) {
    film.target = film.p = film.locked ? 0 : 1;
    reconDraw(film.p, true);
    if (film.p === 0) setTimeout(() => { film.target = film.p = 1; reconDraw(1, true); }, 300);
    return;
  }
  const { start, end, top } = reconBounds();
  const from = film.locked || scrollY < top - 4 || scrollY > end ? start : scrollY;
  window.scrollTo({ top: from, behavior: "instant" });
  film.p = film.target = clamp((from - start) / (end - start)) * 1;
  const begin = performance.now(), duration = 4200 * (1 - film.p) + 600;
  cancelAuto();
  film.auto = { begin, duration, from, end };
  const cancel = () => cancelAuto();
  addEventListener("wheel", cancel, { once: true, passive: true });
  addEventListener("touchstart", cancel, { once: true, passive: true });
}
function cancelAuto() { film.auto = null; }
function autoTick(now) {
  const a = film.auto;
  if (!a) return;
  const t = clamp((now - a.begin) / a.duration);
  window.scrollTo({ top: lerp(a.from, a.end, easeInOut(t)), behavior: "instant" });
  if (t >= 1) film.auto = null;
}
$("play").addEventListener("click", playAlignment);
$("hero-cta").addEventListener("click", event => {
  event.preventDefault();
  const { start } = reconBounds();
  window.scrollTo({ top: start, behavior: reduced.matches ? "auto" : "smooth" });
  setTimeout(playAlignment, reduced.matches ? 0 : 900);
});
addEventListener("keydown", event => {
  if (event.key.toLowerCase() !== "p" || event.metaKey || event.ctrlKey || /INPUT|TEXTAREA/.test(document.activeElement?.tagName)) return;
  const rect = $("reconstruct").getBoundingClientRect();
  if (rect.top < innerHeight && rect.bottom > 0) playAlignment();
});
for (const [input, out] of [["challenge-shift", "challenge-out"], ["shift", "shift-out"]]) {
  const update = () => { $(out).textContent = (Number($(input).value) >= 0 ? "+" : "−") + Math.abs(Number($(input).value)) + " s"; };
  $(input).addEventListener("input", update); update();
}
$("challenge").addEventListener("submit", async event => {
  event.preventDefault();
  await runCase(Number($("challenge-shift").value));
  if (film.scene?.aligned) playAlignment();
});

/* ———————————————————————————— 04 proof */
const proof = { a: $("proof-a"), b: $("proof-b"), pair: null, index: 0, start: 0, end: 0 };
function setProof(scene) {
  const pick = $("anchor-pick");
  pick.replaceChildren();
  const has = !!scene?.pairs.length;
  $("theatre").hidden = !has;
  $("proof-note").textContent = has ? "" : ([scene?.reason, scene?.review].filter(Boolean).join(" ") || "No matched crossings in this archive.");
  if (!has) { proof.pair = null; proof.a.pause(); proof.b.pause(); return; }
  scene.pairs.forEach((pair, i) => {
    const button = node("button");
    button.type = "button";
    button.append(node("b", "#" + (i + 1)), node("span", clockTime(pair.a.recorded)), node("small", "±" + Math.round(pair.residual * 1000) + " ms"));
    button.setAttribute("aria-pressed", "false");
    button.addEventListener("click", () => choosePair(i));
    pick.append(button);
  });
  choosePair(Math.min(proof.index, scene.pairs.length - 1));
}
function choosePair(i) {
  const scene = film.scene;
  proof.index = i;
  proof.pair = scene.pairs[i];
  [...$("anchor-pick").children].forEach((b, j) => b.setAttribute("aria-pressed", String(j === i)));
  const { a, b, residual } = proof.pair;
  proof.start = Math.max(0, Math.min(a.clip_seconds, b.clip_seconds) - 2);
  proof.lead = Math.min(a.clip_seconds, b.clip_seconds) - proof.start;
  proof.span = proof.lead + 1.8;
  for (const [video, e] of [[proof.a, a], [proof.b, b]]) {
    const url = footageUrl(e.clip);
    video.poster = evidenceUrl(e);
    if (video.dataset.src !== url) { video.dataset.src = url; video.src = url; }
    const seek = () => { video.currentTime = Math.max(0, e.clip_seconds - proof.lead); if (visible.has("proof")) video.play().catch(() => {}); };
    if (video.readyState >= 1) seek(); else video.addEventListener("loadedmetadata", seek, { once: true });
  }
  $("proof-dvr-a").textContent = "reference clock";
  $("proof-dvr-b").textContent = "recorder " + clockTime(b.recorded);
  $("match-delta").textContent = "±" + Math.round(residual * 1000) + " ms";
  $("proof-note").textContent = "Camera " + a.camera + ": " + a.clip + " at " + a.clip_seconds.toFixed(1) + " s · Camera " + b.camera + ": " + b.clip + " at " + b.clip_seconds.toFixed(1) + " s · " + (state.current.provenance ?? "");
  if (state.result?.alignment.method === "floor_trajectories") {
    const shifts = state.result.alignment.track_offsets.map(value => signed(value, 3) + " s");
    $("proof-note").textContent += " · The two tracked paths gave " + shifts.join(" and ") + ".";
  }
}
function placeMark(mark, video, e) {
  const info = clipInfo(e.clip);
  const box = video.getBoundingClientRect();
  if (!info || !box.width) return;
  const scale = Math.max(box.width / info.width, box.height / info.height);
  const ox = (box.width - info.width * scale) / 2, oy = (box.height - info.height * scale) / 2;
  const [l, t, r, b] = e.bbox;
  Object.assign(mark.style, { left: ox + l * scale - 6 + "px", top: oy + t * scale - 6 + "px", width: (r - l) * scale + 12 + "px", height: (b - t) * scale + 12 + "px" });
}
function proofTick() {
  const pair = proof.pair;
  if (!pair || proof.a.readyState < 2) return;
  const { a, b } = pair;
  const va = proof.a, vb = proof.b;
  const local = va.currentTime - (a.clip_seconds - proof.lead);
  if (local > proof.span || local < -0.5 || va.ended) {
    va.currentTime = Math.max(0, a.clip_seconds - proof.lead);
    vb.currentTime = Math.max(0, b.clip_seconds - proof.lead);
    return;
  }
  const want = b.clip_seconds - a.clip_seconds + va.currentTime;
  if (vb.readyState >= 2 && Math.abs(vb.currentTime - want) > .1 && !vb.seeking) vb.currentTime = want;
  const ia = clipInfo(a.clip), ib = clipInfo(b.clip);
  if (ia) $("proof-clock-a").textContent = clockTime(ia.recorded_start + va.currentTime);
  if (ib) $("proof-clock-b").textContent = clockTime(ib.recorded_start + vb.currentTime + film.scene.offset);
  const onA = Math.abs(va.currentTime - a.clip_seconds) < .3, onB = Math.abs(vb.currentTime - b.clip_seconds) < .3;
  placeMark($("mark-a"), va, a); placeMark($("mark-b"), vb, b);
  $("mark-a").classList.toggle("on", onA);
  $("mark-b").classList.toggle("on", onB);
  $("match-badge").classList.toggle("on", onA && onB);
}

/* ———————————————————————————— 05 method */
const cards = [...document.querySelectorAll(".card")];
function cardsTick() {
  if (reduced.matches) return;
  cards.forEach((card, i) => {
    const next = cards[i + 1];
    if (!next) return;
    const overlap = clamp(1 - (next.getBoundingClientRect().top - card.getBoundingClientRect().top) / card.offsetHeight);
    card.style.transform = "scale(" + (1 - overlap * .05).toFixed(4) + ")";
    card.style.filter = overlap > .01 ? "brightness(" + (1 - overlap * .45).toFixed(3) + ")" : "";
  });
}

/* ———————————————————————————— 06 workspace */
function notice(text, warning = false) {
  const box = $("notice");
  box.hidden = !text;
  box.classList.toggle("warning", warning);
  box.replaceChildren(node("span", text));
}
function showCases() {
  const tabs = $("cases");
  [...tabs.querySelectorAll("button")].forEach(b => b.remove());
  for (const item of state.cases) {
    const button = node("button", item.title);
    button.type = "button";
    button.setAttribute("role", "tab");
    button.setAttribute("aria-selected", String(item.id === state.current?.id));
    button.addEventListener("click", () => selectCase(item));
    tabs.append(button);
  }
  placeInk();
}
function placeInk() {
  const active = $("cases").querySelector('[aria-selected="true"]');
  const ink = $("tab-ink");
  if (!active) { ink.style.width = "0"; return; }
  ink.style.width = active.offsetWidth + "px";
  ink.style.transform = "translate(" + (active.offsetLeft) + "px," + (active.offsetTop - 4) + "px)";
  ink.style.left = "0";
}
function updateStatus() {
  const r = state.result;
  const verdict = $("verdict");
  if (state.running) { verdict.dataset.state = "running"; $("verdict-text").textContent = "Indexing"; }
  else if (!r) { verdict.dataset.state = ""; $("verdict-text").textContent = "Not indexed"; }
  else { verdict.dataset.state = r.alignment.status === "aligned" ? "aligned" : "unresolved"; $("verdict-text").textContent = r.alignment.status === "aligned" ? "Aligned" : "Unresolved"; }
  const ok = r?.alignment.status === "aligned";
  $("stat-offset").textContent = ok ? signed(r.alignment.offset) + " s" : "—";
  $("stat-anchors").textContent = ok ? String(r.alignment.anchors.length) : "—";
  $("stat-residual").textContent = ok ? Math.round(r.alignment.residual * 1000) + " ms" : "—";
  const source = state.current?.source;
  const relative = r?.time_basis === "relative";
  $("stat-source").textContent = ({ synthetic: "Simulated CCTV", local: "Local footage" })[source] ?? (source ? "Research footage" : "—");
  $("stat-detector").textContent = r ? (r.detector === "yolo" ? "YOLO11n + ByteTrack" : "Motion detector") : "—";
  $("run").disabled = state.running;
  $("open-import").disabled = state.running;
  $("ask").disabled = state.running || state.asking || !r;
  $("aligned").disabled = !ok;
  $("shift-run").disabled = $("challenge-run").disabled = state.running;
  $("shift-form").hidden = state.current?.source !== "synthetic";
  $("raw").setAttribute("aria-pressed", String(state.clock === "raw"));
  $("aligned").setAttribute("aria-pressed", String(state.clock === "aligned"));
  $("raw").textContent = relative ? "Clip time" : "Recorder";
  $("meta-recorded-label").textContent = relative ? "Clip time" : "Recorder time";
  const replay = $("local-replay");
  replay.hidden = source !== "local" || !ok || state.running;
  if (!replay.hidden) replay.href = caseUrl("replay");
  document.querySelector(".seg").dataset.clock = state.clock;
  $("foot-provenance").textContent = state.current?.provenance ?? "";
}
function showRows(animate = false) {
  const list = $("rows");
  const before = new Map();
  if (animate && !reduced.matches) for (const li of list.children) before.set(li.dataset.id, li.getBoundingClientRect().top);
  const key = state.clock === "aligned" ? "aligned" : "recorded";
  const events = (state.result?.events ?? []).filter(e => e[key] != null).sort((a, b) => a[key] - b[key] || a.camera.localeCompare(b.camera));
  $("rows-empty").hidden = events.length > 0;
  const relative = state.result?.time_basis === "relative";
  $("log-help").textContent = state.clock === "aligned"
    ? (relative ? "Times relative to Camera A’s first frame." : "Camera " + state.result.reference + " is the reference clock.")
    : (relative ? "Each camera starts at zero." : "Recorder times as exported.");
  const items = events.map(e => {
    const li = node("li");
    li.dataset.id = e.id;
    const button = node("button");
    button.type = "button";
    button.dataset.camera = e.camera;
    button.setAttribute("aria-current", String(e.id === state.event?.id));
    const ev = node("span", null, "ev");
    const small = node("small", e.zone);
    if (e.group) small.append(" · ", node("i", "matched"));
    ev.append(node("b", action(e)), small);
    button.append(node("time", clockTime(e[key])), ev, node("span", "CAM " + e.camera, "cam-tag"));
    button.addEventListener("click", () => selectEvent(e));
    li.append(button);
    return li;
  });
  list.replaceChildren(...items);
  if (!before.size) return;
  const box = list.getBoundingClientRect();
  items.forEach((li, i) => {
    const top = li.getBoundingClientRect().top;
    if (top > box.bottom + 40 || top < box.top - 80) return;
    const old = before.get(li.dataset.id);
    const dy = old == null ? 20 : clamp(old - top, -260, 260);
    if (Math.abs(dy) < 1) return;
    li.animate([{ transform: "translateY(" + dy + "px)" }, { transform: "none" }], { duration: 620, delay: Math.min(i * 14, 140), easing: "cubic-bezier(.32,.72,0,1)", fill: "backwards" });
  });
}
function selectEvent(e) {
  state.event = e;
  for (const b of $("rows").querySelectorAll("button")) b.setAttribute("aria-current", String(b.parentElement.dataset.id === e.id));
  showEvidence();
}
const matchedAngle = e => (e?.group ? state.result.events.find(c => c.group === e.group && c.id !== e.id) : null);
function showEvidence() {
  const e = state.event;
  const video = $("clip");
  video.pause(); video.hidden = true;
  if (video.hasAttribute("src")) { video.removeAttribute("src"); video.load(); }
  $("crop").hidden = true;
  $("toggle-crop").setAttribute("aria-pressed", "false");
  $("play-clip").textContent = "Play clip";
  setWipe(false);
  $("viewer-empty").hidden = !!e;
  $("frame").hidden = !e;
  for (const id of ["paired", "play-clip", "toggle-crop"]) $(id).disabled = !e;
  if (!e) {
    $("viewer-help").textContent = "Select a crossing from the timeline.";
    $("paired").hidden = true;
    for (const id of ["meta-recorded", "meta-aligned", "meta-source"]) $(id).textContent = "—";
    return;
  }
  $("viewer-help").textContent = action(e) + " · " + e.zone + " · camera " + e.camera;
  $("frame").src = evidenceUrl(e);
  $("frame").alt = "Source frame from camera " + e.camera + " with the detected person outlined";
  $("crop").src = evidenceUrl(e, "-crop");
  $("crop").alt = "Cropped detection from camera " + e.camera;
  $("meta-recorded").textContent = clockTime(e.evidence_recorded ?? e.recorded);
  $("meta-aligned").textContent = clockTime(e.aligned);
  $("meta-source").textContent = e.clip + " @ " + e.clip_seconds.toFixed(1) + " s";
  $("paired").hidden = !matchedAngle(e);
}
function setWipe(open) {
  const other = open ? matchedAngle(state.event) : null;
  $("wipe").hidden = !other;
  $("paired").setAttribute("aria-pressed", String(!!other));
  $("paired").textContent = other ? "Close compare" : "Compare angles";
  if (state.event) $("frame").hidden = !!other || !$("clip").hidden;
  if (!other) return;
  $("wipe-base").src = evidenceUrl(state.event); $("wipe-base").alt = "Camera " + state.event.camera + " view";
  $("wipe-top").src = evidenceUrl(other); $("wipe-top").alt = "Camera " + other.camera + " view";
  $("wipe-label-a").textContent = "CAM " + state.event.camera;
  $("wipe-label-b").textContent = "CAM " + other.camera;
  wipeTo(50);
}
function wipeTo(v) { $("wipe-range").value = v; $("wipe").style.setProperty("--split", v + "%"); }
$("wipe-range").addEventListener("input", () => wipeTo($("wipe-range").value));
$("paired").addEventListener("click", () => { const open = $("wipe").hidden; if (open && !$("clip").hidden) showEvidence(); setWipe(open); });
$("toggle-crop").addEventListener("click", () => { $("crop").hidden = !$("crop").hidden; $("toggle-crop").setAttribute("aria-pressed", String(!$("crop").hidden)); });
$("play-clip").addEventListener("click", () => {
  const video = $("clip");
  if (!video.hidden) { showEvidence(); return; }
  const e = state.event;
  setWipe(false);
  $("frame").hidden = true;
  video.hidden = false;
  video.src = footageUrl(e.clip);
  video.onloadedmetadata = () => { video.currentTime = Math.max(0, e.clip_seconds - 1.3); video.play().catch(() => {}); };
  $("play-clip").textContent = "Back to frame";
});
function switchClock(clock) {
  if (state.clock === clock) return;
  state.clock = clock;
  updateStatus();
  showRows(true);
}
$("raw").addEventListener("click", () => switchClock("raw"));
$("aligned").addEventListener("click", () => switchClock("aligned"));
$("run").addEventListener("click", () => runCase(0));
$("shift-form").addEventListener("submit", event => { event.preventDefault(); runCase(Number($("shift").value)); });

/* ———————————————————————————— data flow */
function applyResult({ animateRows = false } = {}) {
  const scene = buildScene(state.result);
  setHero(scene);
  setProblem(scene);
  setRecon(scene);
  setProof(scene);
  updateStatus();
  showRows(animateRows);
  showEvidence();
}
async function selectCase(item, quiet = true) {
  if (state.current?.id === item.id) return;
  state.current = item;
  state.result = null; state.event = null; state.clock = "raw";
  $("answer").hidden = true; $("question").value = "";
  notice("");
  showCases();
  updateStatus();
  try {
    const result = await request(caseUrl("result"));
    if (state.current !== item || state.running) return;
    if (!result) { await runCase(0, quiet); return; }
    state.result = result;
    state.event = pickEvent(result);
    applyResult();
  } catch (error) {
    if (state.current === item) { notice(error.message, true); applyResult(); }
  }
}
bindFootageImport(request, send, item => {
  state.cases.unshift(item);
  $("cases").scrollLeft = 0;
  selectCase(item, false);
});
const pickEvent = r => r.events.find(e => e.id === r.alignment.anchors?.[0]?.reference) ?? r.events[0] ?? null;
async function runCase(shift = 0, quiet = false) {
  if (state.running || !state.current) return;
  const current = state.current;
  state.running = true;
  $("answer").hidden = true;
  updateStatus();
  if (!curtain.done) $("curtain-status").textContent = "Indexing footage";
  notice(shift ? "Shifting camera B by " + signed(shift, 0) + " s and solving without being told…" : "Reading footage and matching crossings…");
  try {
    const result = await send(caseUrl("analyze"), { shift_target_seconds: shift });
    if (state.current !== current) return;
    state.result = result;
    state.event = pickEvent(result);
    if (!quiet || shift) state.clock = result.alignment.status === "aligned" ? "aligned" : "raw";
    notice(result.alignment.status === "aligned"
      ? "Indexed " + result.events.length + " crossings from " + result.clips.length + " clips in " + result.elapsed + " s" + (shift ? ". Recovered offset " + signed(result.alignment.offset) + " s." : ".")
      : [result.alignment.reason ?? "Unresolved.", result.alignment.review?.text].filter(Boolean).join(" ") + (result.time_basis === "relative"
        ? " Each clip’s original timeline is still available."
        : " Recorder times remain available."), result.alignment.status !== "aligned");
  } catch (error) {
    if (state.current === current) notice(error.message, true);
  } finally {
    state.running = false;
    if (state.current === current) applyResult({ animateRows: true });
    else { const next = state.current; state.current = null; selectCase(next); }
  }
}

/* ———————————————————————————— ask */
$("ask-form").addEventListener("submit", async event => {
  event.preventDefault();
  const question = $("question").value.trim();
  if (!question || state.asking || state.running) return;
  const current = state.current, result = state.result;
  state.asking = true; updateStatus();
  const out = $("answer");
  out.hidden = false; out.className = "answer loading"; out.textContent = "Searching the indexed crossings";
  try {
    const found = await send(caseUrl("ask"), { question });
    if (state.current !== current || state.result !== result) return;
    const links = node("div", null, "links");
    for (const item of found.anchor ? [found.anchor, ...found.events] : found.events) {
      const b = node("button", action(item) + " · CAM " + item.camera + " · " + clockTime(item.aligned, false), "chip-btn");
      b.type = "button";
      b.addEventListener("click", () => { selectEvent(item); $("viewer-title").scrollIntoView({ block: "center", behavior: reduced.matches ? "auto" : "smooth" }); });
      links.append(b);
    }
    out.className = "answer";
    out.replaceChildren(node("p", found.text), links, node("p", found.engine, "engine"));
  } catch (error) {
    if (state.current === current) { out.className = "answer"; out.textContent = error.message; }
  } finally {
    state.asking = false; updateStatus();
  }
});
for (const b of $("suggest").querySelectorAll("button")) b.addEventListener("click", () => { $("question").value = b.textContent; $("ask-form").requestSubmit(); });

/* ———————————————————————————— live webcam */
async function liveFrame(canvas) {
  const video = $("live-video");
  if (live.busy || !live.token || !video.videoWidth) return;
  const token = live.token;
  live.busy = true;
  canvas.width = 480;
  canvas.height = Math.round(video.videoHeight * 480 / video.videoWidth);
  canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
  try {
    const data = await new Promise(r => canvas.toBlob(r, "image/jpeg", .74));
    if (!data || live.token !== token) return;
    const response = await request("/api/live/" + token + "/frame", { method: "POST", body: data });
    if (live.token !== token) return;
    for (const item of response.events) {
      live.events += 1;
      const a = node("a", "Crossing " + live.events + " · " + item.observed_at.slice(11, 19));
      a.href = "/api/live/" + token + "/evidence/" + item.id + ".jpg"; a.target = "_blank"; a.rel = "noopener";
      $("live-result").append(a);
    }
  } catch (error) {
    if (live.token === token) stopLive(error.message);
  } finally { live.busy = false; }
}
function stopLive(message = "Webcam stopped.") {
  const token = live.token;
  clearInterval(live.timer);
  live.stream?.getTracks().forEach(t => t.stop());
  Object.assign(live, { stream: null, token: null, timer: null });
  if (token) fetch("/api/live/" + token, { method: "DELETE", keepalive: true }).catch(() => {});
  $("live-video").srcObject = null; $("live-video").hidden = true;
  $("live-toggle").textContent = "Start webcam";
  $("live-result").prepend(node("p", message));
}
$("live-toggle").addEventListener("click", async () => {
  if (live.stream) { stopLive(); return; }
  $("live-toggle").disabled = true;
  $("live-result").textContent = "";
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("This browser does not expose a webcam on this address.");
    live.stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 360 }, audio: false });
    live.token = (await request("/api/live", { method: "POST" })).id;
    live.events = 0;
    const video = $("live-video");
    video.srcObject = live.stream; video.hidden = false;
    await video.play();
    $("live-toggle").textContent = "Stop webcam";
    $("live-result").textContent = "Receiving frames.";
    const canvas = document.createElement("canvas");
    live.timer = setInterval(() => liveFrame(canvas), 200);
  } catch (error) { stopLive(error.message); }
  finally { $("live-toggle").disabled = false; }
});
addEventListener("pagehide", () => { if (live.stream) stopLive(); });

/* ———————————————————————————— cursor follower */
const follower = { el: $("follower"), x: -100, y: -100, tx: -100, ty: -100 };
addEventListener("pointermove", event => {
  if (event.pointerType !== "mouse") return;
  follower.tx = event.clientX; follower.ty = event.clientY;
  follower.el.classList.add("on");
  const target = event.target.closest?.("[data-cursor]");
  follower.el.classList.toggle("big", !!target);
  $("follower-label").textContent = target?.dataset.cursor ?? "";
}, { passive: true });
document.addEventListener("pointerleave", () => follower.el.classList.remove("on"));

/* ———————————————————————————— chapters + visibility */
const chapterIds = ["footage", "problem", "reconstruct", "proof", "method", "workspace"];
const io = new IntersectionObserver(entries => {
  for (const entry of entries) {
    const id = entry.target.id;
    if (entry.isIntersecting) visible.add(id); else visible.delete(id);
    scrolled = true;
    if (id === "proof") {
      $("theatre").classList.toggle("in", entry.isIntersecting || $("theatre").classList.contains("in"));
      for (const v of [proof.a, proof.b]) entry.isIntersecting && proof.pair ? v.play().catch(() => {}) : v.pause();
    }
    if (id === "footage") for (const v of [hero.a, hero.b]) entry.isIntersecting ? v.play().catch(() => {}) : v.pause();
  }
}, { threshold: 0 });
chapterIds.forEach(id => io.observe($(id)));
function navTick() {
  const y = scrollY, max = document.documentElement.scrollHeight - innerHeight;
  $("page-progress").style.transform = "scaleX(" + clamp(y / Math.max(1, max)).toFixed(4) + ")";
  $("nav").classList.toggle("solid", y > innerHeight * .6);
  let current = chapterIds[0];
  for (const id of chapterIds) if ($(id).getBoundingClientRect().top <= innerHeight * .4) current = id;
  for (const a of document.querySelectorAll(".chapters a")) a.setAttribute("aria-current", String(a.dataset.chapter === current));
}

/* ———————————————————————————— frame loop */
let last = performance.now();
addEventListener("scroll", () => { scrolled = true; }, { passive: true });
addEventListener("resize", () => { scrolled = true; layoutStage(); placeInk(); });
new ResizeObserver(() => layoutStage()).observe($("stage"));
function frame(now) {
  const dt = Math.min(.05, (now - last) / 1000);
  last = now;
  autoTick(now);
  if (scrolled) {
    scrolled = false;
    navTick();
    if (visible.has("problem")) problemTick();
    if (visible.has("reconstruct")) reconScroll();
    if (visible.has("method")) cardsTick();
  }
  if (visible.has("footage")) heroTick(now);
  if (film.scene) {
    const k = reduced.matches ? 1 : 1 - Math.exp(-dt * 9);
    film.p += (film.target - film.p) * k;
    if (Math.abs(film.target - film.p) < 4e-4) film.p = film.target;
    reconDraw(film.p);
  }
  if (visible.has("proof")) proofTick();
  if (finePointer.matches) {
    follower.x = lerp(follower.x, follower.tx, .2);
    follower.y = lerp(follower.y, follower.ty, .2);
    follower.el.style.transform = "translate3d(" + follower.x.toFixed(1) + "px," + follower.y.toFixed(1) + "px,0)";
  }
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

/* ———————————————————————————— boot */
try {
  state.cases = await request("/api/cases");
  state.cases.sort((a, b) => (preferred.indexOf(a.id) + 1 || 9) - (preferred.indexOf(b.id) + 1 || 9));
  if (state.cases.length) await selectCase(state.cases[0]);
  else notice("No cases are available.", true);
} catch (error) {
  notice(error.message, true);
}
liftCurtain();
