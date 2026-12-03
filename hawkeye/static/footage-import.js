const previewUrl = (id, seconds) => "/api/import-clips/" + id + "/frame?at=" + seconds;
const labels = {
  floor: ["first ground corner", "second ground corner", "third ground corner", "fourth ground corner"],
  line: ["start of the crossing line", "end of the crossing line", "point on the entry side"],
};

export function bindFootageImport(request, send, onImport) {
  const dialog = document.getElementById("import-dialog");
  const form = document.getElementById("import-form");
  const guide = document.getElementById("import-guide");
  const clockHelp = document.getElementById("import-clock-note");
  const detectorHelp = document.getElementById("import-detector-note");
  const status = document.getElementById("import-status");
  const submit = document.getElementById("submit-import");
  const close = document.getElementById("close-import");
  const { clock, geometry, detector } = form.elements;
  const cards = [];
  let options, saving = false;

  function refresh() {
    const steps = labels[geometry.value];
    guide.textContent = geometry.value === "floor"
      ? "Mark the same four points on one flat patch of ground in both views. Start at the same point and go around the edge in the same order."
      : "Mark the same two endpoints in both views, in the same order. Then mark a point on the same physical side of the line in both views.";
    const usesRecorder = clock.value === "recorder";
    clockHelp.textContent = usesRecorder
      ? "Enter the time shown at the first frame of each recording, even if the cameras disagree."
      : "HawkEye aligns the clips relative to Camera A’s first frame. Earlier events can have negative times.";
    detectorHelp.textContent = detector.value === "yolo"
      ? "YOLO11n detects people. Indexing long clips can take several minutes on a CPU."
      : "Motion works best with stationary cameras and a clear background." +
        (options && !options.yolo ? " Install the local vision dependencies and weights to enable YOLO11n." : "");
    for (const card of cards) {
      card.timeField.hidden = !usesRecorder;
      card.start.required = usesRecorder;
      card.undo.disabled = saving || !card.points.length;
      const next = steps[card.points.length];
      card.pointStatus.textContent = next
        ? (card.points.length + 1) + " of " + steps.length + " · Mark the " + next + "."
        : steps.length + " points marked.";
      card.imageButton.setAttribute("aria-label", next
        ? "Camera " + card.label + ": mark the " + next + ". Use arrow keys to move the cursor."
        : "Camera " + card.label + ": all points marked.");
      paintPoints(card);
    }
    const ready = cards.every(card => card.clip && !card.loading && card.points.length === steps.length);
    submit.disabled = saving || !ready;
    close.disabled = saving;
  }

  function paintPoints(card) {
    const { width, height } = card.image.getBoundingClientRect();
    if (!width || !height) return;
    card.overlay.setAttribute("viewBox", "0 0 " + width + " " + height);
    card.overlay.replaceChildren();
    const draw = (tag, attrs, label) => {
      const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
      Object.entries(attrs).forEach(([name, value]) => el.setAttribute(name, value));
      if (label != null) el.textContent = label;
      card.overlay.append(el);
    };
    const points = card.points.map(([x, y]) => [x * width, y * height]);
    if (points.length > 1) {
      const path = geometry.value === "floor" ? points : points.slice(0, 2);
      draw("polyline", {
        points: (path.length === 4 ? [...path, path[0]] : path).map(point => point.join(",")).join(" "),
        class: "import-guide-line",
      });
    }
    for (const [index, [x, y]] of points.entries()) {
      draw("circle", { cx: x, cy: y, r: 8, class: "import-pin" });
      draw("text", { x, y, class: "import-pin-number" }, index + 1);
    }
    if (card.keyboard && points.length < labels[geometry.value].length) {
      draw("circle", { cx: card.cursor[0] * width, cy: card.cursor[1] * height, r: 10, class: "import-cursor" });
    }
  }

  async function showFrame(card, time) {
    card.frameRequest?.abort();
    const controller = new AbortController();
    card.frameRequest = controller;
    card.imageButton.disabled = true;
    let pendingUrl;
    try {
      const response = await fetch(previewUrl(card.clip.id, time), { signal: controller.signal });
      if (!response.ok) {
        const problem = await response.json().catch(() => ({}));
        throw new Error(typeof problem.detail === "string" ? problem.detail : "Could not load this preview frame.");
      }
      const image = await response.blob();
      if (controller.signal.aborted) return;
      pendingUrl = URL.createObjectURL(image);
      const decoded = new Image();
      decoded.src = pendingUrl;
      await decoded.decode();
      if (controller.signal.aborted) return;
      if (card.imageUrl) URL.revokeObjectURL(card.imageUrl);
      card.imageUrl = pendingUrl;
      pendingUrl = null;
      card.image.src = card.imageUrl;
      card.frameTime = time;
      card.preview.hidden = false;
      const { width, height, fps, duration, visibility } = card.clip;
      const details = [width + " × " + height + " px", fps + " nominal fps", duration.toFixed(1) + " s"];
      card.clipStatus.textContent = [details.join(" · "), ...visibility.warnings].join("  ");
    } catch (error) {
      if (controller.signal.aborted) return;
      card.clipStatus.textContent = error.message;
      card.scrub.value = card.frameTime;
      if (!card.imageUrl) throw error;
    } finally {
      if (pendingUrl) URL.revokeObjectURL(pendingUrl);
      if (!controller.signal.aborted) {
        card.imageButton.disabled = false;
        card.previewOutput.textContent = card.frameTime.toFixed(2) + " s";
        paintPoints(card);
      }
    }
  }

  function clearCard(card) {
    card.uploadRequest?.abort();
    card.frameRequest?.abort();
    if (card.imageUrl) URL.revokeObjectURL(card.imageUrl);
    card.image.removeAttribute("src");
    card.imageUrl = null;
    card.clip = null;
    card.points = [];
    card.frameTime = 0;
    card.preview.hidden = true;
    card.clipStatus.textContent = "MP4, MOV, AVI or MKV";
  }

  for (const label of ["A", "B"]) {
    const part = document.getElementById("import-camera-template").content.cloneNode(true);
    const section = part.querySelector("section");
    const pick = selector => section.querySelector(selector);
    pick("h3").textContent = "Camera " + label;
    const card = {
      label, section, points: [], clip: null, frameTime: 0, cursor: [.5, .5],
      file: pick("input[type=file]"), preview: pick(".import-preview"), image: pick("img"),
      imageButton: pick(".import-image"), overlay: pick("svg"), scrub: pick("input[type=range]"),
      timeField: pick(".import-start"), start: pick(".import-start input"), undo: pick(".import-undo"),
      clipStatus: pick(".import-clip-status"), pointStatus: pick(".import-point-status"), previewOutput: pick("output"),
    };
    cards.push(card);
    document.getElementById("import-cameras").append(part);
    new ResizeObserver(() => paintPoints(card)).observe(card.image);
    card.file.addEventListener("change", async () => {
      clearCard(card);
      const file = card.file.files[0];
      card.loading = false;
      if (!file) { refresh(); return; }
      if (file.size > (options?.max_bytes ?? 512 * 1024 * 1024)) {
        card.clipStatus.textContent = "Each recording must be 512 MB or smaller.";
        refresh();
        return;
      }
      const controller = new AbortController();
      card.uploadRequest = controller;
      card.loading = true;
      card.clipStatus.textContent = "Copying and opening the recording…";
      refresh();
      try {
        const clip = await request("/api/import-clips?filename=" + encodeURIComponent(file.name), {
          method: "POST", headers: { "Content-Type": "application/octet-stream" },
          body: file, signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        card.clip = clip;
        card.scrub.max = clip.last_frame_at;
        card.scrub.value = 0;
        await showFrame(card, 0);
      } catch (error) {
        if (!controller.signal.aborted) {
          card.clip = null;
          card.clipStatus.textContent = error.message;
          card.file.value = "";
        }
      } finally {
        if (!controller.signal.aborted) { card.loading = false; refresh(); }
      }
    });
    card.scrub.addEventListener("input", () => {
      card.previewOutput.textContent = Number(card.scrub.value).toFixed(2) + " s";
    });
    card.scrub.addEventListener("change", () => showFrame(card, Number(card.scrub.value)));
    card.imageButton.addEventListener("click", event => {
      if (saving || card.points.length >= labels[geometry.value].length) return;
      const bounds = card.image.getBoundingClientRect();
      const within = (axis, length) => Math.max(0, Math.min(1, axis / length));
      const point = event.detail
        ? [within(event.clientX - bounds.left, bounds.width), within(event.clientY - bounds.top, bounds.height)]
        : [...card.cursor];
      card.points.push(point);
      status.textContent = "";
      refresh();
    });
    card.imageButton.addEventListener("keydown", event => {
      const direction = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
      if (!direction) return;
      event.preventDefault();
      card.keyboard = true;
      card.cursor = card.cursor.map((value, i) => Math.max(0, Math.min(1, value + direction[i] * (event.shiftKey ? .05 : .01))));
      paintPoints(card);
    });
    card.imageButton.addEventListener("blur", () => { card.keyboard = false; paintPoints(card); });
    card.undo.addEventListener("click", () => { card.points.pop(); refresh(); });
  }

  geometry.addEventListener("change", () => { cards.forEach(card => { card.points = []; }); refresh(); });
  clock.addEventListener("change", refresh);
  detector.addEventListener("change", refresh);
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", event => { if (saving) event.preventDefault(); });
  document.getElementById("open-import").addEventListener("click", async () => {
    dialog.showModal();
    refresh();
    if (options) return;
    try {
      options = await request("/api/import-options");
      if (options.yolo) {
        detector.querySelector('[value="yolo"]').disabled = false;
        detector.value = "yolo";
      }
      refresh();
    } catch (error) { status.textContent = error.message; }
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (submit.disabled) return;
    saving = true;
    const config = Object.fromEntries(new FormData(form));
    const camera = card => ({ upload: card.clip.id, start: card.start.value.trim(), points: card.points });
    const fields = [...form.querySelectorAll("input, select")];
    fields.forEach(field => { field.disabled = true; });
    refresh();
    status.textContent = "Saving the recordings and calibration…";
    try {
      const item = await send("/api/import-cases", { ...config, camera_a: camera(cards[0]), camera_b: camera(cards[1]) });
      cards.forEach(clearCard);
      form.reset();
      if (options?.yolo) detector.value = "yolo";
      status.textContent = "Choose two files to get started.";
      dialog.close();
      onImport(item);
    } catch (error) {
      status.textContent = error.message;
    } finally {
      saving = false;
      fields.forEach(field => { field.disabled = false; });
      refresh();
    }
  });
}
