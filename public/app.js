import {
  applyRecipeParameter,
  assertProgramSource,
  formatParameter,
  parseRecipeView,
  chartNote,
  errorLines,
  fmtClock,
  fmtNum,
  linePath,
  niceMax,
  outcomeCopy,
  shotWindow,
  stepRows,
  summary,
} from "./core.js";

const $ = (id) => document.getElementById(id);
const state = {
  recipes: [],
  showcases: [],
  active: null,
  pressed: null,
  intent: "espresso",
  loadedCode: null,
  running: false,
  backend: "server",
  token: 0,
  errorLines: [],
  view: "visual",
  lastDiagnostics: [],
  lastTrace: null,
};

let enginePromise = null;

const escapeHtml = (value) =>
  String(value).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[ch]);

function shortError(error) {
  return String(error && error.message ? error.message : error).split("\n")[0].slice(0, 240);
}

function currentSeed() {
  const seed = Number.parseInt($("seed").value, 10);
  return Number.isInteger(seed) ? seed : 0;
}

// ------------------------------------------------------------------ api
async function detectBackend() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 1200);
  try {
    const response = await fetch("/api/health", {
      signal: controller.signal,
      headers: { Accept: "application/json" },
    });
    const type = response.headers.get("content-type") || "";
    if (!response.ok || !type.includes("json")) return "browser";
    const data = await response.json();
    return data && data.ok && data.version ? "server" : "browser";
  } catch {
    return "browser";
  } finally {
    clearTimeout(timer);
  }
}

async function serverApi(path, body) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 45000);
  try {
    const response = await fetch(path, {
      method: body ? "POST" : "GET",
      headers: body ? { "Content-Type": "application/json" } : { Accept: "application/json" },
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    const data = await response.json().catch(() => ({ ok: false, error: `HTTP ${response.status}` }));
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
  } finally {
    clearTimeout(timer);
  }
}

function startEngine() {
  return new Promise((resolve, reject) => {
    const worker = new Worker("/engine-worker.js");
    const pending = new Map();
    let nextId = 1;
    let settled = false;
    const fail = (error) => {
      if (settled) return;
      settled = true;
      enginePromise = null;
      reject(error);
    };
    worker.onmessage = (event) => {
      const data = event.data || {};
      if (data.type === "status") {
        setStatus("live", data.message);
        return;
      }
      if (data.type === "ready") {
        settled = true;
        resolve({
          request(op, body) {
            const id = nextId++;
            return new Promise((res, rej) => {
              pending.set(id, { res, rej });
              worker.postMessage({ id, op, code: body.code, seed: body.seed });
            });
          },
        });
        return;
      }
      if (data.type === "error") {
        fail(new Error(data.error || "simulator failed to start"));
        return;
      }
      const slot = pending.get(data.id);
      if (!slot) return;
      pending.delete(data.id);
      if (data.ok) slot.res(data.payload);
      else slot.rej(new Error(data.error || "simulator error"));
    };
    worker.onerror = () => fail(new Error("The in-browser simulator failed to start. Reload the page and try again."));
  });
}

function ensureEngine() {
  if (!enginePromise) {
    enginePromise = startEngine().catch((error) => {
      enginePromise = null;
      throw error;
    });
  }
  return enginePromise;
}

async function api(path, body) {
  if (state.backend === "server") return serverApi(path, body);
  if (path === "/api/recipes") {
    const response = await fetch("/library.json");
    const text = await response.text();
    if (!response.ok) throw new Error("recipe library missing");
    return JSON.parse(assertProgramSource(text, response.headers.get("content-type") || ""));
  }
  const engine = await ensureEngine();
  const op = path === "/api/check" ? "check" : "run";
  return engine.request(op, body || {});
}

async function cachedShowcase(id, seed) {
  if (state.backend !== "browser" || seed !== 7) return null;
  try {
    const response = await fetch(`/showcases/results/${id}.json`);
    if (!response.ok) return null;
    return response.json();
  } catch {
    return null;
  }
}

// ----------------------------------------------------------------- status
function setStatus(kind, text) {
  const pill = $("status-pill");
  pill.className = `pill ${kind}`;
  pill.textContent = text;
}

function showBanner(kind, title, detail) {
  const banner = $("banner");
  banner.className = `banner ${kind}`;
  banner.innerHTML = `<b>${escapeHtml(title)}</b>${escapeHtml(detail)}`;
}

function hideBanner() {
  $("banner").className = "banner hidden";
}

function setChartNote(text) {
  $("chart-note").textContent = text;
}

function setBusy(busy) {
  state.running = busy;
  $("run-btn").disabled = busy;
  $("check-btn").disabled = busy;
  $("run-btn").innerHTML = busy ? "Running…" : "Run <kbd>⌘↵</kbd>";
}

function setShowcasePressed(id) {
  state.pressed = id;
  for (const button of document.querySelectorAll("[data-showcase]")) {
    const on = button.dataset.showcase === id;
    button.classList.toggle("active", on);
    button.setAttribute("aria-pressed", on ? "true" : "false");
  }
}

// ----------------------------------------------------------------- recipes
function renderRecipes() {
  const list = $("recipe-list");
  const count = $("recipe-count");
  count.textContent = state.recipes.length ? String(state.recipes.length) : "—";
  list.innerHTML = state.recipes
    .map(
      (recipe) => `
      <button class="recipe ${recipe.name === state.active ? "active" : ""}" role="listitem"
              data-name="${escapeHtml(recipe.name)}" type="button">
        <span class="dot"></span>
        <span>${escapeHtml(recipe.title || recipe.name)}</span>
        <span class="meta">.brew</span>
      </button>`
    )
    .join("");
  for (const button of list.querySelectorAll("button.recipe")) {
    button.addEventListener("click", () => selectRecipe(button.dataset.name));
  }
}

function selectRecipe(name) {
  const recipe = state.recipes.find((item) => item.name === name);
  if (!recipe || state.running) return;
  state.active = name;
  state.intent = "library";
  state.loadedCode = recipe.code;
  state.errorLines = [];
  $("editor-panel").classList.remove("has-error");
  $("code").value = recipe.code;
  $("file-name").textContent = recipe.name;
  setShowcasePressed(null);
  syncGutter();
  clearOutput();
  state.lastDiagnostics = [];
  state.lastTrace = null;
  previewMachine(recipe.code);
  renderRecipes();
  renderDiagnostics([]);
  renderVisual();
  setStatus("idle", "Simulator · idle");
  $("duration-pill").textContent = "—";
  hideBanner();
}

async function loadShowcases() {
  const response = await fetch("/showcases.json");
  const text = await response.text();
  if (!response.ok) throw new Error("showcase list missing");
  const manifest = JSON.parse(assertProgramSource(text, response.headers.get("content-type") || ""));
  const items = [];
  for (const spec of manifest.showcases || []) {
    if (typeof spec.code !== "string" || !spec.code.trim()) {
      throw new Error(`missing source for ${spec.id || "showcase"}`);
    }
    assertProgramSource(spec.code, "");
    items.push(spec);
  }
  return items;
}

async function activateShowcase(id) {
  const spec = state.showcases.find((item) => item.id === id);
  if (!spec || state.running) return;
  state.intent = spec.intent;
  state.active = spec.recipe || null;
  state.loadedCode = spec.code;
  state.errorLines = [];
  $("editor-panel").classList.remove("has-error");
  $("code").value = spec.code;
  $("file-name").textContent = spec.file;
  setShowcasePressed(id);
  renderRecipes();
  syncGutter();
  previewMachine(spec.code);
  renderDiagnostics([]);
  state.lastDiagnostics = [];
  state.lastTrace = null;
  clearOutput();
  renderVisual();
  await run();
}

// ----------------------------------------------------------------- editor
function renderHighlights() {
  const lines = new Set(state.errorLines);
  const html = $("code").value
    .split("\n")
    .map((line, index) => {
      const body = escapeHtml(line) || " ";
      return lines.has(index + 1) ? `<mark>${body}</mark>` : body;
    })
    .join("\n");
  $("highlights").innerHTML = html;
}

function syncGutter() {
  const count = $("code").value.split("\n").length;
  const bad = new Set(state.errorLines);
  const gutter = $("gutter");
  const mark = [...bad].join(",");
  if (gutter.childElementCount !== count || gutter.dataset.mark !== mark) {
    gutter.innerHTML = Array.from({ length: count }, (_, index) => {
      const line = index + 1;
      const cls = bad.has(line) ? ' class="bad"' : "";
      return `<div${cls}>${line}</div>`;
    }).join("");
    gutter.dataset.mark = mark;
  }
  renderHighlights();
}

function jumpToLine(line) {
  const code = $("code");
  const lines = code.value.split("\n");
  const index = Math.max(0, Math.min(lines.length - 1, line - 1));
  const before = lines.slice(0, index).join("\n").length + (index > 0 ? 1 : 0);
  code.focus();
  code.setSelectionRange(before, before + lines[index].length);
  const lineHeight = parseFloat(getComputedStyle(code).lineHeight) || 20;
  code.scrollTop = Math.max(0, index * lineHeight - code.clientHeight / 2);
  syncGutterScroll();
}

function syncGutterScroll() {
  const code = $("code");
  $("gutter").scrollTop = code.scrollTop;
  const highlights = $("highlights");
  highlights.scrollTop = code.scrollTop;
  highlights.scrollLeft = code.scrollLeft;
}

function previewMachine(source) {
  const match = /machine\s+([A-Za-z_]\w*)\s*\{([\s\S]*?)\}/.exec(source);
  if (!match) {
    $("machine-name").textContent = "Simulator";
    $("m-boiler").textContent = "—";
    $("m-pressure").textContent = "—";
    $("m-grinder").textContent = "—";
    return;
  }
  $("machine-name").textContent = match[1];
  const grab = (key) => {
    const found = new RegExp(`${key}\\s*:\\s*([^,\\n}]+)`).exec(match[2]);
    return found ? found[1].trim() : null;
  };
  $("m-boiler").textContent = grab("boiler") || "93C";
  $("m-pressure").textContent = grab("max_pressure") || "12bar";
  $("m-grinder").textContent = (grab("grinder") || "generic").replace(/"/g, "");
}

function present(payload) {
  const copy = outcomeCopy(state.intent, payload);
  const diagnostics = payload.diagnostics || [];
  renderDiagnostics(diagnostics);
  state.errorLines = errorLines(diagnostics, payload.trace);
  state.lastDiagnostics = diagnostics;
  state.lastTrace = payload.trace || null;
  $("editor-panel").classList.toggle("has-error", state.errorLines.length > 0);
  syncGutter();
  renderVisual();
  if (!payload.trace) {
    clearOutput("Not run");
    $("duration-pill").textContent = "—";
  } else {
    renderTrace(payload.trace);
    $("duration-pill").textContent = fmtClock(payload.trace.duration_s);
  }
  setChartNote(chartNote(state.intent, payload.trace));
  showBanner(copy.tone, copy.title, copy.detail);
  setStatus(copy.status, copy.statusText);
  if (state.view === "code" && state.errorLines.length) jumpToLine(state.errorLines[0]);
}

// ----------------------------------------------------------------- actions
async function check() {
  if (state.running) return;
  const token = ++state.token;
  setBusy(true);
  hideBanner();
  const intent = state.intent === "units" ? "units" : "check";
  try {
    const result = await api("/api/check", { code: $("code").value });
    if (token !== state.token) return;
    if (result.ok && intent !== "units") {
      renderDiagnostics(result.diagnostics || []);
      state.errorLines = [];
      state.lastDiagnostics = result.diagnostics || [];
      state.lastTrace = null;
      $("editor-panel").classList.remove("has-error");
      syncGutter();
      renderVisual();
      const copy = outcomeCopy("check", result);
      showBanner(copy.tone, copy.title, copy.detail);
      setStatus(copy.status, copy.statusText);
      return;
    }
    const previous = state.intent;
    state.intent = intent;
    present(result);
    state.intent = previous === "units" ? "units" : state.intent;
  } catch (error) {
    if (token !== state.token) return;
    setStatus("bad", "Unavailable");
    showBanner("bad", "Crema is unavailable", shortError(error));
  } finally {
    if (token === state.token) setBusy(false);
  }
}

async function run() {
  if (state.running) return;
  const token = ++state.token;
  const code = $("code").value;
  const seed = currentSeed();
  const showcase = state.showcases.find((item) => item.id === state.pressed && item.code === code);
  let showedCache = false;
  if (showcase) {
    const cached = await cachedShowcase(showcase.id, seed);
    if (token !== state.token) return;
    if (cached) {
      present(cached);
      showedCache = true;
    }
  }
  if (!showedCache) {
    setBusy(true);
    setStatus("live", "Running…");
  }
  try {
    const result = await api("/api/run", { code, seed });
    if (token !== state.token) return;
    present(result);
  } catch (error) {
    if (token !== state.token) return;
    if (!showedCache) {
      setStatus("bad", "Run failed");
      showBanner("bad", "Run failed", shortError(error));
    }
  } finally {
    if (token === state.token) setBusy(false);
  }
}

// ----------------------------------------------------------------- diagnostics
function renderDiagnostics(diagnostics) {
  const box = $("diagnostics");
  if (!diagnostics.length) {
    box.innerHTML = "";
    return;
  }
  box.innerHTML = diagnostics
    .map((diag) => {
      const line = diag.line == null ? "" : `L${diag.line}`;
      return `<button class="diag ${diag.severity}" type="button" data-line="${diag.line ?? ""}">
        <span class="code">${escapeHtml(diag.code)}</span>
        <span>${escapeHtml(diag.message)}</span>
        <span class="line">${escapeHtml(line)}</span>
      </button>`;
    })
    .join("");
  for (const button of box.querySelectorAll("button.diag")) {
    button.addEventListener("click", () => {
      if (button.dataset.line) jumpToLine(Number(button.dataset.line));
    });
  }
}

// ----------------------------------------------------------------- output
function clearOutput(emptyLabel = "Run a demo") {
  $("metrics").innerHTML = "";
  $("timeline").innerHTML = `<div class="tl-empty">No steps yet</div>`;
  $("log").innerHTML = `<div class="log-empty">No events yet</div>`;
  $("timeline-total").textContent = "—";
  $("log-count").textContent = "—";
  setChartNote("Run a demo to draw the extraction curve.");
  const label = escapeHtml(emptyLabel);
  for (const id of ["chart-shot", "chart-temp"]) {
    $(id).innerHTML = `<text x="170" y="80" text-anchor="middle" class="chart-empty">${label}</text>`;
  }
}

function renderTrace(trace) {
  renderMetrics(trace);
  renderShotChart(trace);
  renderTempChart(trace);
  renderTimeline(trace);
  renderLog(trace);

  const program = trace.program || {};
  if (program.machine) $("machine-name").textContent = program.machine;
  if (program.max_pressure != null) $("m-pressure").textContent = `${fmtNum(program.max_pressure)} bar`;
  if (trace.metrics?.boiler_target_c != null) $("m-boiler").textContent = `${fmtNum(trace.metrics.boiler_target_c)} °C`;
  if (program.grinder) $("m-grinder").textContent = program.grinder;
}

function renderMetrics(trace) {
  const rows = summary(trace);
  const box = $("metrics");
  if (!rows.length) {
    box.innerHTML = `<div class="metric"><div class="k">Result</div><div class="v">${escapeHtml(trace.status || "—")}</div></div>`;
    return;
  }
  box.innerHTML = rows
    .map((row) => {
      const tone = row.tone ? ` tone-${row.tone}` : "";
      const progress = row.progress != null
        ? `<div class="bar"><i style="width:${row.progress}%"></i></div>`
        : "";
      const band = row.band ? ` <em class="band">${escapeHtml(row.band)}</em>` : "";
      return `<div class="metric${tone}" title="${escapeHtml(row.label)}">
        <div class="k">${escapeHtml(row.label)}${band}</div>
        <div class="v">${escapeHtml(row.value)}<span>${escapeHtml(row.unit)}</span></div>
        ${progress}
      </div>`;
    })
    .join("");
}

function chartShell() {
  return { w: 340, h: 150, pad: { l: 34, r: 34, t: 16, b: 22 } };
}

function renderShotChart(trace) {
  const svg = $("chart-shot");
  const samples = trace.samples || [];
  if (!samples.length) {
    svg.innerHTML = `<text x="170" y="80" text-anchor="middle" class="chart-empty">No samples</text>`;
    return;
  }
  const frame = shotWindow(trace.steps || [], samples, trace.duration_s);
  const points = frame.points;
  if (!points.length) {
    svg.innerHTML = `<text x="170" y="80" text-anchor="middle" class="chart-empty">No extraction window</text>`;
    return;
  }
  const { w, h, pad } = chartShell();
  const plotW = w - pad.l - pad.r;
  const plotH = h - pad.t - pad.b;
  const span = Math.max(0.1, frame.t1 - frame.t0);
  const weightMax = Math.max(40, niceMax(Math.max(...points.map((p) => p.weight))));
  const peak = Math.max(...points.map((p) => p.pressure));
  const pressureMax = Math.max(12, niceMax(peak));
  const limit = Number(trace.program && trace.program.max_pressure);

  const weightPath = linePath(
    points.map((p) => ({ x: p.t - frame.t0, v: p.weight })),
    { w, h, pad, min: 0, max: weightMax, tMax: span }
  );
  const pressurePath = linePath(
    points.map((p) => ({ x: p.t - frame.t0, v: p.pressure })),
    { w, h, pad, min: 0, max: pressureMax, tMax: span }
  );
  const base = pad.t + plotH;
  const areaPath = weightPath
    ? `${weightPath} L${(pad.l + plotW).toFixed(1)},${base.toFixed(1)} L${pad.l},${base.toFixed(1)} Z`
    : "";

  let grid = "";
  for (let i = 0; i <= 4; i += 1) {
    const y = pad.t + (plotH * i) / 4;
    grid += `<line class="grid" x1="${pad.l}" x2="${w - pad.r}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}"/>`;
    grid += `<text class="ax" x="${pad.l - 6}" y="${(y + 3).toFixed(1)}" text-anchor="end">${Math.round(weightMax * (1 - i / 4))}</text>`;
    grid += `<text class="ax" x="${w - pad.r + 6}" y="${(y + 3).toFixed(1)}">${Math.round(pressureMax * (1 - i / 4))}</text>`;
  }

  let limitMark = "";
  if (Number.isFinite(limit) && peak > limit && limit > 0 && limit <= pressureMax) {
    const y = pad.t + (1 - limit / pressureMax) * plotH;
    limitMark = `
      <line class="line-limit" x1="${pad.l}" x2="${w - pad.r}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}"/>
      <text class="limit-label" x="${pad.l + 4}" y="${Math.max(12, y - 3).toFixed(1)}">${fmtNum(limit)} bar limit</text>
    `;
  }

  svg.innerHTML = `
    ${grid}
    ${limitMark}
    <path class="area-weight" d="${areaPath}"/>
    <path class="line-weight" d="${weightPath}"/>
    <path class="line-pressure" d="${pressurePath}"/>
    <text class="unit weight" x="${pad.l}" y="9">yield g</text>
    <text class="unit pressure" x="${w - pad.r}" y="9" text-anchor="end">bar</text>
    <text class="ax" x="${pad.l}" y="${h - 5}">0s</text>
    <text class="ax" x="${w - pad.r}" y="${h - 5}" text-anchor="end">${fmtNum(span)}s</text>
  `;
}

function renderTempChart(trace) {
  const svg = $("chart-temp");
  const samples = trace.samples || [];
  if (!samples.length) {
    svg.innerHTML = `<text x="170" y="80" text-anchor="middle" class="chart-empty">No samples</text>`;
    return;
  }
  const { w, h, pad } = chartShell();
  const total = Math.max(0.1, trace.duration_s);
  const maxTemp = 100;
  const boiler = linePath(
    samples.map((p) => ({ x: p.t, v: p.boiler })),
    { w, h, pad, min: 0, max: maxTemp, tMax: total }
  );
  const milk = linePath(
    samples.map((p) => ({ x: p.t, v: p.milk })),
    { w, h, pad, min: 0, max: maxTemp, tMax: total }
  );
  const target = trace.metrics?.boiler_target_c;
  const plotH = h - pad.t - pad.b;
  const targetY = target != null ? pad.t + (1 - target / maxTemp) * plotH : null;

  let grid = "";
  for (let i = 0; i <= 4; i += 1) {
    const y = pad.t + (plotH * i) / 4;
    grid += `<line class="grid" x1="${pad.l}" x2="${w - pad.r}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}"/>`;
    grid += `<text class="ax" x="${pad.l - 6}" y="${(y + 3).toFixed(1)}" text-anchor="end">${Math.round(maxTemp * (1 - i / 4))}</text>`;
  }

  svg.innerHTML = `
    ${grid}
    ${targetY != null ? `<line class="line-target" x1="${pad.l}" x2="${w - pad.r}" y1="${targetY.toFixed(1)}" y2="${targetY.toFixed(1)}"/>` : ""}
    <path class="line-boiler" d="${boiler}"/>
    <path class="line-milk" d="${milk}"/>
    <text class="unit weight" x="${pad.l}" y="9">boiler °C</text>
    <text class="unit" x="${w - pad.r}" y="9" text-anchor="end" fill="#f0d9b5">milk °C</text>
    <text class="ax" x="${pad.l}" y="${h - 5}">0s</text>
    <text class="ax" x="${w - pad.r}" y="${h - 5}" text-anchor="end">${fmtNum(total)}s</text>
  `;
}

function renderTimeline(trace) {
  const container = $("timeline");
  const rows = stepRows(trace.steps || [], trace.duration_s);
  $("timeline-total").textContent = fmtClock(trace.duration_s);
  if (!rows.length) {
    container.innerHTML = `<div class="tl-empty">No steps</div>`;
    return;
  }
  container.innerHTML = rows
    .map((row) => {
      const bars = row.items
        .map((item) => {
          const error = item.status === "error" ? " status-error" : "";
          const title = `${item.label} · ${fmtClock(item.start)}–${fmtClock(item.end)}`;
          return `<div class="tl-bar op-${escapeHtml(item.op)}${error}" style="left:${item.leftPct}%;width:${item.widthPct}%" title="${escapeHtml(title)}"></div>`;
        })
        .join("");
      return `<div class="tl-row">
        <div class="tl-label">${escapeHtml(row.label)}</div>
        <div class="tl-track">${bars}</div>
      </div>`;
    })
    .join("");
}

function renderLog(trace) {
  const entries = trace.log || [];
  $("log-count").textContent = entries.length ? `${entries.length}` : "0";
  if (!entries.length) {
    $("log").innerHTML = `<div class="log-empty">No events this run</div>`;
    return;
  }
  $("log").innerHTML = entries
    .map(
      (entry) => `<div class="log-line ${entry.level === "warn" ? "warn" : ""}">
        <span class="t">${fmtNum(entry.t)}s</span>
        <span>${escapeHtml(entry.message)}</span>
      </div>`
    )
    .join("");
}

function setView(mode) {
  state.view = mode === "code" ? "code" : "visual";
  const panel = $("editor-panel");
  panel.dataset.view = state.view;
  const visual = state.view === "visual";
  $("view-visual").classList.toggle("active", visual);
  $("view-code").classList.toggle("active", !visual);
  $("view-visual").setAttribute("aria-selected", visual ? "true" : "false");
  $("view-code").setAttribute("aria-selected", visual ? "false" : "true");
  if (visual) renderVisual();
}

function renderVisual() {
  const box = $("visual");
  if (!box) return;
  const source = $("code").value;
  const view = parseRecipeView(source);
  if (!view.useful) {
    box.innerHTML = `<div class="visual-empty">
      <b>This recipe does not fit the visual panel</b>
      <p>The source is still intact. Open Code to edit it directly.</p>
      <button class="btn" type="button" id="show-code">Open code</button>
    </div>`;
    return;
  }

  const machine = view.machine
    ? `<section class="visual-card">
        <h3>${escapeHtml(view.machine.name)}</h3>
        <dl class="visual-settings">${view.machine.settings.map((item) =>
          `<div><dt>${escapeHtml(item.label)}</dt><dd>${escapeHtml(item.value)}</dd></div>`
        ).join("")}</dl>
      </section>`
    : "";

  const diagnostics = state.lastDiagnostics || [];
  const errors = diagnostics.filter((item) => item.severity === "error");
  const unitCards = view.unitMixes.map((mix) => {
    const diag = errors.find((item) => item.line === mix.line) || errors[0];
    const detail = diag ? `${diag.code} ${diag.message}` : "Grams and degrees are different types.";
    return `<section class="callout bad">
      <b>Units are types</b>
      <p><code>${escapeHtml(mix.expression)}</code> cannot be added.</p>
      <p>${escapeHtml(detail)}</p>
      <button class="btn" type="button" data-jump="${mix.line}">Show line ${mix.line}</button>
    </section>`;
  }).join("");

  const failure = state.lastTrace && state.lastTrace.failure;
  const conflict = view.pressureConflict
    ? `<section class="callout bad">
        <b>Above the machine limit</b>
        <p>Brew pressure is <strong>${fmtNum(view.pressureConflict.target)} bar</strong>. This machine stops at <strong>${fmtNum(view.pressureConflict.limit)} bar</strong>.</p>
        ${failure && /overpressure/i.test(failure.message || "") ? `<p>${escapeHtml(failure.message)}</p>` : ""}
        <button class="btn" type="button" data-jump="${view.pressureConflict.line}">Show the extract line</button>
      </section>`
    : "";

  const otherErrors = errors
    .filter((item) => !view.unitMixes.some((mix) => mix.line === item.line))
    .map((item) => `<section class="callout bad">
      <b>${escapeHtml(item.code || "Error")}</b>
      <p>${escapeHtml(item.message)}</p>
      ${item.line ? `<button class="btn" type="button" data-jump="${item.line}">Show line ${item.line}</button>` : ""}
    </section>`).join("");

  const controls = view.parameters.map((item) => {
    const shown = formatParameter(item, item.value);
    const display = item.suffix ? shown.replace(item.suffix, ` ${item.unit}`) : `${shown} ${item.unit}`;
    return `<label class="param">
      <span>${escapeHtml(item.label)} <b class="param-value">${escapeHtml(display)}</b></span>
      <input type="range" data-param="${escapeHtml(item.id)}" min="${item.min}" max="${item.max}" step="${item.step}" value="${item.value}" />
    </label>`;
  }).join("");

  const pipeline = view.steps.map((step, index) =>
    `<li class="step op-${escapeHtml(step.op)}">
      <span>${index + 1}</span>
      <div><b>${escapeHtml(step.label)}</b><small>${escapeHtml(step.detail)}</small></div>
    </li>`
  ).join("");

  box.innerHTML = `
    ${unitCards}
    ${conflict}
    ${otherErrors}
    ${machine}
    ${controls ? `<section class="visual-card"><h3>Parameters</h3><div class="param-grid">${controls}</div><p class="visual-note">Sliders rewrite the .brew source. Run uses this recipe.</p></section>` : ""}
    ${pipeline ? `<section class="visual-card"><h3>${escapeHtml(view.recipe || "Recipe")}</h3><ol class="pipeline">${pipeline}</ol></section>` : ""}
  `;
}

// ------------------------------------------------------------------ wiring
function insertTab(event) {
  event.preventDefault();
  const code = event.target;
  const start = code.selectionStart;
  const end = code.selectionEnd;
  code.setRangeText("  ", start, end, "end");
  syncGutter();
}

function wire() {
  const code = $("code");
  code.addEventListener("input", () => {
    syncGutter();
    if (state.loadedCode != null && code.value !== state.loadedCode) {
      state.intent = "edit";
      state.loadedCode = null;
      state.active = null;
      setShowcasePressed(null);
      renderRecipes();
    }
  });
  code.addEventListener("scroll", syncGutterScroll);
  code.addEventListener("keydown", (event) => {
    if (event.key === "Tab") insertTab(event);
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
      event.preventDefault();
      run();
    }
  });
  $("run-btn").addEventListener("click", () => run());
  $("check-btn").addEventListener("click", () => check());
  $("seed").addEventListener("keydown", (event) => {
    if (event.key === "Enter") run();
  });
  for (const button of document.querySelectorAll("[data-showcase]")) {
    button.addEventListener("click", () => activateShowcase(button.dataset.showcase));
  }
  $("view-visual").addEventListener("click", () => setView("visual"));
  $("view-code").addEventListener("click", () => setView("code"));
  $("visual").addEventListener("input", (event) => {
    const id = event.target.dataset.param;
    if (!id) return;
    const next = applyRecipeParameter($("code").value, id, event.target.value);
    $("code").value = next;
    state.loadedCode = next;
    syncGutter();
    const view = parseRecipeView(next);
    const parameter = view.parameters.find((item) => item.id === id);
    const label = event.target.closest(".param")?.querySelector(".param-value");
    if (parameter && label) {
      const shown = formatParameter(parameter, parameter.value);
      label.textContent = parameter.suffix ? shown.replace(parameter.suffix, ` ${parameter.unit}`) : `${shown} ${parameter.unit}`;
    }
  });
  $("visual").addEventListener("change", (event) => {
    if (event.target.dataset.param) renderVisual();
  });
  $("visual").addEventListener("click", (event) => {
    const jump = event.target.closest("[data-jump]");
    if (jump) {
      setView("code");
      jumpToLine(Number(jump.dataset.jump));
      return;
    }
    if (event.target.id === "show-code") setView("code");
  });
}

async function boot() {
  wire();
  clearOutput();
  setStatus("live", "Connecting…");
  try {
    state.backend = await detectBackend();
    const catalog = await api("/api/recipes");
    state.recipes = catalog.recipes || [];
    state.showcases = await loadShowcases();
    renderRecipes();
    if (!state.showcases.length) throw new Error("no demos are available");
    await activateShowcase("espresso");
  } catch (error) {
    setStatus("bad", "Offline");
    showBanner("bad", "Crema is unavailable", shortError(error));
  }
}

boot();
