import { chronograph } from "./instrument.js";
const $ = id => document.getElementById(id);
const state = { cases: [], current: null, result: null, clock: "raw", event: null, running: false, asking: false };
const preferred = ["service-entrance", "annex-holdout", "limited-overlap"];
const liveStatus = { stream: null, token: null, busy: false, timer: null, events: 0 };
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== null && text !== undefined) element.textContent = text;
  return element;
}

async function request(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const message = typeof body.detail === "string" ? body.detail : "Request failed (" + response.status + ").";
    throw new Error(message);
  }
  return response.json();
}

function send(url, body) {
  return request(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

function caseUrl(path) {
  return "/api/cases/" + encodeURIComponent(state.current.id) + "/" + path;
}

function notice(text, warning = false) {
  $("notice").hidden = !text;
  $("notice").classList.toggle("warning", warning);
  $("notice").textContent = text;
}

function clockTime(seconds, precision = false) {
  if (seconds === null || seconds === undefined) return "Unresolved";
  const millis = ((Math.round(seconds * 1000) % 86400000) + 86400000) % 86400000;
  const whole = Math.floor(millis / 1000);
  const display = [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60]
    .map(value => String(value).padStart(2, "0")).join(":");
  return precision ? display + "." + String(millis % 1000).padStart(3, "0") : display;
}

const instrument = chronograph($("chronograph"));
let currentScene = null, progress = 0, animation = 0, destination = 0;

function createScene(result) {
  const anchor = result?.alignment.anchors?.[0];
  if (!anchor) return null;
  const a = result.events.find(e => e.id === anchor.reference);
  const b = result.events.find(e => e.id === anchor.target);
  const offset = result.alignment.offset;
  const times = result.events.flatMap(e => [e.recorded, e.aligned]).filter(Number.isFinite);
  const start = Math.min(...times) - 2, end = Math.max(...times) + 2;
  const tracks = [result.reference, result.target].map(camera => {
    const rail = node("div", null, "rail");
    for (const e of result.events.filter(e => e.camera === camera)) {
      const mark = node("i", null, e.group ? "anchor" : "");
      mark.style.left = (100 * (e.recorded-start)/(end-start)) + "%";
      rail.append(mark);
    }
    return rail;
  });
  $("rails").replaceChildren(...tracks);
  $("track-count").textContent = result.alignment.anchors.length + " shared crossings";
  $("label-a").textContent = "Camera " + a.camera;
  $("label-b").textContent = "Camera " + b.camera;
  instrument.frame(evidencePath(a) + ".jpg", a.bbox);
  return { a, b, offset, span: end-start, target: tracks[1] };
}

function paintScene(p) {
  progress = p;
  if (!currentScene) { instrument.paint(0,0,false); return; }
  const {a,b,offset,span,target} = currentScene;
  const second = b.recorded + offset*p;
  const gap = Math.abs(a.recorded - second);
  const useMs = p === 1 && gap >= .0005 && gap < .5;
  $("gap").textContent = Math.round(gap * (useMs ? 1000 : 1));
  $("gap-unit").textContent = useMs ? "ms" : "s";
  $("clock-a").textContent = clockTime(a.recorded, true);
  $("clock-b").textContent = clockTime(second, true);
  target.style.transform = "translateX(" + (100 * offset/span*p) + "%)";
  instrument.paint(a.recorded, second, true);
}

// Keep two nearby, camera-specific observations on screen as their order changes.
function renderOrder(scene, animate) {
  const rail = $("order-items");
  const old = new Map([...rail.children].map(el => [el.dataset.id,el.getBoundingClientRect().left]));
  const events = scene ? [scene.a,scene.b].map(anchor => state.result.events
    .filter(e => e.camera === anchor.camera && !e.shared && e.zone !== anchor.zone && e.aligned != null)
    .sort((a,b) => Math.abs(a.aligned-anchor.aligned)-Math.abs(b.aligned-anchor.aligned))[0]) : [];
  $("order-strip").hidden = events.length !== 2 || events.some(e=>!e);
  if($("order-strip").hidden){rail.replaceChildren();return;}
  const key = state.clock === "raw" ? "recorded" : "aligned";
  const items = events.sort((a,b)=>a[key]-b[key]).map(e=>{
    const item=node("button");item.type="button";item.dataset.camera=e.camera;item.dataset.id=e.id;
    item.append(node("small","CAM "+e.camera),node("strong",e.zone),node("time",clockTime(e[key],true)));
    item.addEventListener("click",()=>{selectEvent(e);$("review").scrollIntoView({block:"start"});});
    return item;
  });
  rail.replaceChildren(...items);
  if(animate && !reducedMotion.matches) for(const item of items){
    const dx=old.get(item.dataset.id)-item.getBoundingClientRect().left;
    if(dx)item.animate([{transform:"translateX("+dx+"px)"},{transform:"translateX(0)"}],{duration:680,easing:"cubic-bezier(.23,1,.32,1)"});
  }
}

let screeningToken=0,screenTimer;
function stopScreening(){
  screeningToken++;clearTimeout(screenTimer);
  for(const video of $("paired-cameras").querySelectorAll("video"))video.pause();
}
async function screenPair(){
  stopScreening();
  const token=screeningToken;
  const events=[currentScene.a,currentScene.b];
  const videos=[...$("paired-cameras").querySelectorAll("video")];
  $("screen-status").textContent="Loading the original clips…";
  try{
    await Promise.all(videos.map(async(v,i)=>{
      if(v.readyState<1)await new Promise((ok,fail)=>{v.addEventListener("loadedmetadata",ok,{once:true});v.addEventListener("error",fail,{once:true});});
      if(token!==screeningToken)return;
      const start=Math.max(0,events[i].clip_seconds-1.45);
      if(Math.abs(v.currentTime-start)>.025)await new Promise(ok=>{v.addEventListener("seeked",ok,{once:true});v.currentTime=start;});
    }));
    if(token!==screeningToken)return;
    await Promise.all(videos.map(v=>v.play()));
    if(token!==screeningToken)return;
    $("screen-status").textContent="Playing a matched excerpt from each original.";
    screenTimer=setTimeout(()=>{if(token===screeningToken){stopScreening();$("screen-status").textContent="Replay to follow the crossing again.";}},2900);
  }catch{if(token===screeningToken){stopScreening();$("screen-status").textContent="The clips could not play. The source frames are available below.";}}
}
$("watch").addEventListener("click",()=>{
  if(!currentScene)return;
  $("screening-case").textContent=$("source").textContent+" / "+state.current.title;
  const figures=[currentScene.a,currentScene.b].map(e=>{
    const figure=node("figure");figure.dataset.camera=e.camera;
    const video=node("video"); video.muted=true;video.playsInline=true;video.preload="auto";video.poster=evidencePath(e)+".jpg";
    video.src=caseUrl("footage/"+encodeURIComponent(e.clip));
    const cap=node("figcaption");cap.append(node("strong","Camera "+e.camera),node("span","Crossing at "+clockTime(e.recorded,true)+" DVR"));
    figure.append(video,cap);return figure;
  });
  $("paired-cameras").replaceChildren(...figures);$("screening").showModal();screenPair();
});
$("close-screen").onclick=()=>$("screening").close();
$("screening").addEventListener("close",stopScreening);
$("replay-pair").onclick=screenPair;

function renderInstrument(animate) {
  const result = state.result;
  const changed = $("observatory").dataset.run !== (result?.run ?? "");
  if(changed || !result){
    cancelAnimationFrame(animation);
    currentScene = createScene(result);
    if(!currentScene) instrument.frame(null);
    $("observatory").dataset.run = result?.run ?? "";
  }
  const cover = $("title-scene");
  cover.hidden = state.current?.id !== "service-entrance" || !currentScene;
  if(!cover.hidden){
    $("film-number").textContent=Math.round(Math.abs(currentScene.a.recorded-currentScene.b.recorded));
    $("slate-a").textContent=clockTime(currentScene.a.recorded,true);
    $("slate-b").textContent=clockTime(currentScene.b.recorded,true);
  }
  renderOrder(currentScene,animate);
  $("watch").hidden=!currentScene;
  const aligned = state.clock === "aligned";
  $("observatory").dataset.mode = state.clock;
  $("readouts").hidden = $("signal").hidden = !currentScene;
  $("reveal").disabled = state.running || (!currentScene && !!result);
  $("reveal-label").textContent = result ? (currentScene ? (aligned ? "Replay the clock gap" : "Align the recordings") : "Insufficient overlap") : "Analyze recordings";
  $("hero-label").textContent = currentScene ? (aligned ? "Gap after alignment" : "Between the clocks") : (result ? "Clocks unresolved" : "Recorder clock gap");
  $("gap-unit").hidden = !currentScene;
  if(!currentScene){
    $("gap").textContent = "—";
    $("description").textContent = result?.alignment.reason ?? state.current?.description ?? "";
    paintScene(0);return;
  }
  const {a,b,offset} = currentScene;
  $("description").textContent = aligned
    ? "HawkEye added " + offset.toFixed(3) + " s to camera " + b.camera + " on the shared timeline."
    : "Both cameras saw the same crossing. Their recorder timestamps disagree.";
  $("clock-kind").textContent = aligned ? "DVR " + clockTime(b.recorded,true) : "Original recorder time";
  $("track-state").textContent = aligned ? "Aligned timeline" : "Recorder timeline";
  const to = aligned ? 1 : 0;
  if(!changed && animate && !reducedMotion.matches && progress !== to) {
    cancelAnimationFrame(animation);
    destination = to;
    const from = progress, start = performance.now(), duration = 1370*Math.abs(to-from);
    function step(now){
      const t=Math.min(1,(now-start)/Math.max(1,duration));
      const ease=t*t*(3-2*t);
      paintScene(from+(to-from)*ease);
      if(t<1) animation=requestAnimationFrame(step);
    }
    animation=requestAnimationFrame(step);
  } else if(changed || !animation || destination !== to || reducedMotion.matches){
    cancelAnimationFrame(animation);animation=0;destination=to;paintScene(to);
  }
}

function updateButtons() {
  document.body.dataset.clock = state.clock;
  $("run").disabled = state.running;
  $("ask").disabled = state.running || state.asking || !state.result;
  $("aligned").disabled = state.result?.alignment.status !== "aligned";
  $("raw").setAttribute("aria-pressed", String(state.clock === "raw"));
  $("aligned").setAttribute("aria-pressed", String(state.clock === "aligned"));
  $("shift-form").querySelector("button").disabled = state.running;
}

function showCases() {
  $("cases").replaceChildren(...state.cases.map(item => {
    const button = node("button", item.title, "case-button");
    button.type = "button";
    button.setAttribute("aria-current", String(item.id === state.current?.id));
    button.addEventListener("click", () => selectCase(item));
    return button;
  }));
}

async function selectCase(item) {
  if (state.current?.id === item.id) return;
  state.current = item;
  state.result = null;
  state.event = null;
  state.clock = "raw";
  $("title").textContent = item.title;
  $("source").textContent = ({ synthetic: "Simulated CCTV", research: "Research footage", local: "Local recordings" })[item.source] || "Recordings";
  $("source").title = item.provenance;
  $("description").textContent = item.description;
  $("test-tools").hidden = item.source !== "synthetic";
  $("answer").hidden = true;
  $("question").value = "";
  notice("");
  showCases();
  render();
  try {
    const result = await request(caseUrl("result"));
    if (state.current !== item || state.running) return;
    if(!result && item.id === "service-entrance"){ await runCase(0,true);return; }
    state.result = result;
    state.event = result?.events.find(e => e.id === result.alignment.anchors?.[0]?.reference) ?? result?.events[0] ?? null;
    render();
  } catch (error) {
    if (state.current === item) notice(error.message, true);
  }
}

function render({ timelineMotion = false, preserveEvidence = false } = {}) {
  updateButtons();
  renderInstrument(timelineMotion);
  const result = state.result;
  $("summary").hidden = !result;
  if (result) {
    const alignment = result.alignment;
    const ready = alignment.status === "aligned";
    const offset = alignment.offset;
    $("offset").textContent = ready ? (offset >= 0 ? "+" : "−") + Math.abs(offset).toFixed(3) + " s" : "Unresolved";
    $("anchors").textContent = ready ? String(alignment.anchors.length) : "—";
    $("residual").textContent = ready ? alignment.residual.toFixed(3) + " s" : "—";
    $("timeline-help").textContent = state.clock === "aligned"
      ? "Camera " + result.reference + " is the reference clock."
      : "Times reported by the individual recorders.";
  } else {
    $("timeline-help").textContent = "Analyze the recordings to index their crossings.";
  }
  showTimeline(timelineMotion);
  if (!preserveEvidence) showEvidence();
}

function showTimeline(animate = false) {
  const list = $("timeline");
  const viewport = list.getBoundingClientRect();
  const previous = new Map();
  if (animate && !reducedMotion.matches && viewport.height) {
    for (const row of list.children) {
      const top = row.getBoundingClientRect().top;
      if (top >= viewport.top - 60 && top <= viewport.bottom + 60) previous.set(row.dataset.event, top);
    }
  }
  const active = state.result?.events ?? [];
  const property = state.clock === "aligned" ? "aligned" : "recorded";
  const ordered = active.filter(event => event[property] !== null).slice()
    .sort((a, b) => a[property] - b[property] || a.camera.localeCompare(b.camera));
  $("timeline-empty").hidden = ordered.length > 0;
  $("timeline-empty").textContent = state.result ? "This archive has no detected crossings." : "Analyze the recordings to inspect their crossings.";
  const children = ordered.map(event => {
    const line = node("li");
    line.dataset.event = event.id;
    const button = node("button");
    button.type = "button";
    button.dataset.event = event.id;
    button.setAttribute("aria-current", String(event.id === state.event?.id));
    const summary = node("span");
    summary.append(node("span", event.event === "entered" ? "Person enters" : "Person exits", "event-name"),
      node("span", event.zone + (event.group ? " · matched" : ""), "event-site"));
    const camera = node("span", "CAM " + event.camera, "event-camera");
    camera.dataset.camera = event.camera;
    button.append(node("span", clockTime(event[property]), "event-time"), summary, camera);
    button.addEventListener("click", () => selectEvent(event));
    line.append(button);
    return line;
  });
  list.replaceChildren(...children);
  if (previous.size) moveRows(list, children, previous);
}

function moveRows(list, rows, previous) {
  const bounds = list.getBoundingClientRect();
  const visible = rows.map(row => ({ row, top: row.getBoundingClientRect().top }))
    .filter(({ top }) => top >= bounds.top - 54 && top <= bounds.bottom);
  for (const [index, { row, top }] of visible.entries()) {
    const lastTop = previous.get(row.dataset.event);
    const distance = lastTop === undefined ? (state.clock === "aligned" ? 24 : -24) : lastTop - top;
    if (Math.abs(distance) < 2 && lastTop !== undefined) continue;
    row.animate([
      { transform: "translateY(" + Math.max(-190, Math.min(190, distance)) + "px)", opacity: lastTop === undefined ? 0 : .7 },
      { transform: "translateY(0)", opacity: 1 },
    ], { duration: 455, delay: Math.min(index * 17, 125), easing: "cubic-bezier(.22,.68,.13,1)", fill: "backwards" });
  }
}

function selectEvent(event) {
  state.event = event;
  for (const button of $("timeline").querySelectorAll("button")) {
    button.setAttribute("aria-current", String(button.dataset.event === event.id));
  }
  showEvidence();
}

function showEvidence() {
  const event = state.event;
  $("evidence").hidden = !event;
  $("evidence-empty").hidden = !!event;
  const video = $("clip");
  video.pause();
  video.hidden = true;
  if (video.hasAttribute("src")) {
    video.removeAttribute("src");
    video.load();
  }
  $("frame").hidden = false;
  $("crop").hidden = true;
  $("paired").hidden = true;
  $("toggle-crop").setAttribute("aria-pressed", "false");
  setComparison(false);
  $("play-clip").textContent = "Open clip";
  $("toggle-crop").textContent = "Show crop";
  if (!event) {
    $("evidence-help").textContent = "Select an observation.";
    return;
  }
  const path = evidencePath(event);
  $("evidence-help").textContent = "Camera " + event.camera + " · " + event.zone + " · " + event.clip;
  $("frame").src = path + ".jpg";
  $("frame").alt = "Source frame from camera " + event.camera + " with the detected person outlined";
  $("crop").src = path + "-crop.jpg";
  $("crop").alt = "Cropped detection from camera " + event.camera;
  $("recorded-frame").textContent = clockTime(event.evidence_recorded, true);
  $("aligned-event").textContent = clockTime(event.aligned, true);
  $("paired").hidden = !matchedAngle(event);
}

function evidencePath(event) {
  return caseUrl("runs/" + state.result.run + "/evidence/") + encodeURIComponent(event.id);
}

function matchedAngle(event) {
  if (!event?.group) return null;
  return state.result.events.find(candidate => candidate.group === event.group && candidate.id !== event.id);
}

function wipe(value) {
  const range = $("compare-range");
  range.value = value;
  $("comparison").style.setProperty("--split", range.value + "%");
}

function setComparison(open) {
  const other = open ? matchedAngle(state.event) : null;
  const showing = Boolean(other);
  $("comparison").hidden = !showing;
  $("compare-help").hidden = !showing;
  $("paired").setAttribute("aria-pressed", String(showing));
  $("paired").textContent = showing ? "Close comparison" : "Compare angles";
  $("frame").hidden = showing || !$("clip").hidden;
  if (!showing) return;
  for (const [side, event] of [["a", state.event], ["b", other]]) {
    const image = $(side === "a" ? "compare-base" : "compare-other");
    image.src = evidencePath(event) + ".jpg";
    image.alt = "Matched crossing from camera " + event.camera;
    $("compare-label-" + side).textContent = "CAM " + event.camera;
  }
  wipe(50);
  if (!reducedMotion.matches) {
    $("comparison").animate([{ opacity: .5 }, { opacity: 1 }], { duration: 230, easing: "ease-out" });
  }
}

async function runCase(shift = 0, startWithRecorderTimes = false) {
  if (state.running || !state.current) return;
  const current = state.current;
  state.running = true;
  $("answer").hidden = true;
  updateButtons();
  notice("Reading footage and matching observed crossings…");
  try {
    const result = await send(caseUrl("analyze"), { shift_target_seconds: shift });
    if (state.current !== current) return;
    state.result = result;
    state.clock = !startWithRecorderTimes && result.alignment.status === "aligned" ? "aligned" : "raw";
    const preferredEvent = result.events.find(event => event.group && event.camera === result.reference);
    state.event = preferredEvent ?? result.events[0] ?? null;
    if (result.alignment.status === "aligned") {
      const message = "Reconstructed " + result.events.length + " observations from " + result.clips.length + " clips in " + result.elapsed + " s.";
      notice(message);
    } else {
      notice(result.alignment.reason + " The recorder times remain available for review.", true);
    }
  } catch (error) {
    if (state.current === current) notice(error.message, true);
  } finally {
    state.running = false;
    if (state.current !== current) {
      const next = state.current;
      state.current = null;
      selectCase(next);
    } else {
      render({ timelineMotion: true });
    }
  }
}

async function ask(event) {
  event.preventDefault();
  const question = $("question").value.trim();
  if (!question || state.asking || state.running) return;
  const current = state.current;
  const result = state.result;
  state.asking = true;
  updateButtons();
  const output = $("answer");
  output.hidden = false;
  output.textContent = "Searching the indexed footage…";
  try {
    const found = await send(caseUrl("ask"), { question });
    if (state.current !== current || state.result !== result) return;
    const links = node("div", null, "answer-links");
    const observations = found.anchor ? [found.anchor, ...found.events] : found.events;
    for (const item of observations) {
      const action = item.event === "entered" ? "Entry" : "Exit";
      const button = node("button", action + " · CAM " + item.camera + " · " + clockTime(item.aligned), "secondary");
      button.type = "button";
      button.setAttribute("aria-label", "Open camera " + item.camera + " evidence at " + clockTime(item.aligned));
      button.addEventListener("click", () => {
        selectEvent(item);
        $("evidence-title").scrollIntoView({ block: "nearest" });
      });
      links.append(button);
    }
    output.replaceChildren(node("p", found.text), links, node("p", found.engine, "answer-mark"));
  } catch (error) {
    if (state.current === current && state.result === result) output.textContent = error.message;
  } finally {
    state.asking = false;
    updateButtons();
  }
}

async function liveFrame(canvas) {
  if (liveStatus.busy || !liveStatus.token || !$("live-video").videoWidth) return;
  const token = liveStatus.token;
  liveStatus.busy = true;
  const video = $("live-video");
  canvas.width = 480;
  canvas.height = Math.round(video.videoHeight * canvas.width / video.videoWidth);
  canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
  try {
    const data = await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", 0.74));
    if (!data || liveStatus.token !== token) return;
    const response = await request("/api/live/" + token + "/frame", { method: "POST", body: data });
    if (liveStatus.token !== token) return;
    for (const item of response.events) {
      liveStatus.events += 1;
      const link = node("a", "Crossing " + liveStatus.events + " · " + item.observed_at.slice(11, 19));
      link.href = "/api/live/" + token + "/evidence/" + item.id + ".jpg";
      link.target = "_blank";
      link.rel = "noopener";
      $("live-result").append(link);
    }
  } catch (error) {
    if (liveStatus.token === token) stopLive(error.message);
  } finally {
    liveStatus.busy = false;
  }
}

function stopLive(message = "Webcam stopped.") {
  const token = liveStatus.token;
  clearInterval(liveStatus.timer);
  liveStatus.stream?.getTracks().forEach(track => track.stop());
  Object.assign(liveStatus, { stream: null, token: null, timer: null });
  if (token) fetch("/api/live/" + token, { method: "DELETE", keepalive: true }).catch(() => {});
  $("live-video").srcObject = null;
  $("live-video").hidden = true;
  $("live-toggle").textContent = "Start webcam";
  $("live-result").prepend(node("p", message));
}

async function toggleLive() {
  if (liveStatus.stream) {
    stopLive();
    return;
  }
  $("live-toggle").disabled = true;
  $("live-result").textContent = "";
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("This browser does not expose a webcam on this address.");
    liveStatus.stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 360 }, audio: false });
    const session = await request("/api/live", { method: "POST" });
    liveStatus.token = session.id;
    liveStatus.events = 0;
    const video = $("live-video");
    video.srcObject = liveStatus.stream;
    video.hidden = false;
    await video.play();
    $("live-toggle").textContent = "Stop webcam";
    $("live-result").textContent = "Receiving frames in this session.";
    const canvas = document.createElement("canvas");
    liveStatus.timer = setInterval(() => liveFrame(canvas), 200);
  } catch (error) {
    stopLive(error.message);
  } finally {
    $("live-toggle").disabled = false;
  }
}

function switchClock(clock) {
  if (state.clock === clock) return;
  state.clock = clock;
  render({ timelineMotion: true, preserveEvidence: true });
}

let sceneTimer, sceneTransition;
function enterInstrument(){
  if(!currentScene)return;
  const run=state.result.run;
  clearTimeout(sceneTimer);
  sceneTransition?.cancel();
  switchClock("raw");
  const art=$("title-scene").querySelector(".title-art");
  const start=art.getBoundingClientRect();
  // Match the amber doorway in the title art to the live evidence lens.
  // The illustration dissolves before the clock starts moving.
  const effect=!reducedMotion.matches && start.bottom>0 && start.top<innerHeight;
  let overlay;
  if(effect){
    overlay=document.createElement("div");overlay.className="shot-match";overlay.ariaHidden="true";
    Object.assign(overlay.style,{left:start.left+"px",top:start.top+"px",width:start.width+"px",height:start.height+"px",backgroundPosition:getComputedStyle(art).backgroundPosition});
    document.body.append(overlay);
  }
  $("observatory").scrollIntoView({block:"start",behavior:"instant"});
  $("reveal").focus({preventScroll:true});
  if(overlay){
    const lens=$("chronograph").getBoundingClientRect();
    const x=lens.left+lens.width/2-start.left,y=lens.top+lens.height/2-start.top;
    const radius=Math.min(lens.width,lens.height)*.25;
    const origin=Math.hypot(start.width,start.height);
    sceneTransition=overlay.animate([
      {clipPath:"circle("+origin+"px at 61% 52%)",opacity:.98},
      {clipPath:"circle("+radius+"px at "+x+"px "+y+"px)",opacity:.8,offset:.77},
      {clipPath:"circle("+radius+"px at "+x+"px "+y+"px)",opacity:0}
    ],{duration:640,easing:"cubic-bezier(.23,1,.32,1)",fill:"both"});
    sceneTransition.finished.catch(()=>{}).finally(()=>overlay.remove());
  }
  sceneTimer=setTimeout(()=>{if(state.result?.run===run)switchClock("aligned");},effect?760:0);
}
$("open-scene-pair").onclick=()=>$("watch").click();
$("start-scene").onclick=enterInstrument;
const titleScene=$("title-scene");
const backdrop=titleScene.querySelector(".title-art");
let scrollFrame=0;
function drift(){
  if(scrollFrame || titleScene.hidden || reducedMotion.matches)return;
  scrollFrame=requestAnimationFrame(()=>{
    scrollFrame=0;
    const fraction=Math.min(1,Math.max(0,-titleScene.getBoundingClientRect().top/titleScene.offsetHeight));
    backdrop.style.transform="translate3d(0,"+(fraction*7)+"%,0) scale("+(1.035+fraction*.095)+")";
  });
}
window.addEventListener("scroll",drift,{passive:true});
$("reveal").addEventListener("click", () => {
  if (!state.result) { runCase(); return; }
  switchClock(state.clock === "raw" ? "aligned" : "raw");
});
$("raw").addEventListener("click", () => switchClock("raw"));
$("aligned").addEventListener("click", () => switchClock("aligned"));
$("run").addEventListener("click", () => runCase());
$("shift-form").addEventListener("submit", event => { event.preventDefault(); runCase(Number($("shift").value)); });
$("question-form").addEventListener("submit", ask);
$("live-toggle").addEventListener("click", toggleLive);
$("play-clip").addEventListener("click", () => {
  const video = $("clip");
  if (!video.hidden) {
    showEvidence();
    return;
  }
  const event = state.event;
  setComparison(false);
  $("frame").hidden = true;
  video.hidden = false;
  video.src = caseUrl("footage/" + encodeURIComponent(event.clip));
  video.onloadedmetadata = () => {
    video.currentTime = Math.max(0, event.clip_seconds - 1.3);
  };
  $("play-clip").textContent = "Back to frame";
});
$("toggle-crop").addEventListener("click", () => {
  $("crop").hidden = !$("crop").hidden;
  $("toggle-crop").setAttribute("aria-pressed", String(!$("crop").hidden));
  $("toggle-crop").textContent = $("crop").hidden ? "Show crop" : "Hide crop";
});
$("paired").addEventListener("click", () => {
  const open = $("comparison").hidden;
  if (open && !$("clip").hidden) showEvidence();
  setComparison(open);
});
const range = $("compare-range");
range.addEventListener("input", () => wipe(range.value));
function moveWipe(event) {
  const { left, width } = range.getBoundingClientRect();
  if (width) wipe(Math.min(100, Math.max(0, 100 * (event.clientX - left) / width)));
}
range.addEventListener("pointerdown", event => {
  if (event.button !== 0) return;
  event.preventDefault();
  range.focus({ preventScroll: true });
  range.setPointerCapture(event.pointerId);
  moveWipe(event);
});
range.addEventListener("pointermove", event => {
  if (range.hasPointerCapture(event.pointerId)) moveWipe(event);
});
window.addEventListener("pagehide", () => { if (liveStatus.stream) stopLive(); });

try {
  state.cases = await request("/api/cases");
  state.cases.sort((a, b) => (preferred.indexOf(a.id) + 1 || 9) - (preferred.indexOf(b.id) + 1 || 9));
  if (state.cases.length) await selectCase(state.cases[0]);
  else notice("No cases are available.", true);
} catch (error) {
  notice(error.message, true);
}
