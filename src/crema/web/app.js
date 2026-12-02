import {
  fmtClock,
  fmtNum,
  linePath,
  niceMax,
  qualityBand,
  shotWindow,
  stepRows,
  summary,
} from "./core.js";

const $ = (id) => document.getElementById(id);
const state = { recipes: [], active: null, running: false };

const STATUS_LABEL = {
  ok: "完成",
  fault: "机器保护",
  assert_failed: "断言失败",
  budget_exceeded: "超出预算",
  error: "运行错误",
};

const escapeHtml = (value) =>
  String(value).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[ch]);

// ------------------------------------------------------------------ api
async function api(path, body) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 45000);
  try {
    const response = await fetch(path, {
      method: body ? "POST" : "GET",
      headers: body ? { "Content-Type": "application/json" } : undefined,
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

function setBusy(busy) {
  state.running = busy;
  $("run-btn").disabled = busy;
  $("check-btn").disabled = busy;
  $("run-btn").innerHTML = busy ? "运行中…" : "运行 <kbd>⌘↵</kbd>";
}

// ----------------------------------------------------------------- recipes
function renderRecipes() {
  const list = $("recipe-list");
  const count = $("recipe-count");
  count.textContent = state.recipes.length ? `${state.recipes.length} 个` : "—";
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

function selectRecipe(name, { autorun = false } = {}) {
  const recipe = state.recipes.find((item) => item.name === name);
  if (!recipe) return;
  state.active = name;
  $("code").value = recipe.code;
  $("file-name").textContent = recipe.name;
  syncGutter();
  clearOutput();
  previewMachine(recipe.code);
  renderRecipes();
  renderDiagnostics([]);
  if (autorun) {
    run();
  } else {
    setStatus("idle", "模拟机 · 待机");
    $("duration-pill").textContent = "—";
  }
}

// ----------------------------------------------------------------- editor
function syncGutter() {
  const lines = $("code").value.split("\n").length;
  const gutter = $("gutter");
  if (gutter.childElementCount !== lines) {
    gutter.innerHTML = Array.from({ length: lines }, (_, i) => `<div>${i + 1}</div>`).join("");
  }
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
  $("gutter").scrollTop = $("code").scrollTop;
}

function previewMachine(source) {
  const match = /machine\s+([A-Za-z_]\w*)\s*\{([\s\S]*?)\}/.exec(source);
  if (!match) {
    $("machine-name").textContent = "虚拟机";
    return;
  }
  $("machine-name").textContent = match[1];
  const grab = (key) => {
    const found = new RegExp(`${key}\\s*:\\s*([^,\\n}]+)`).exec(match[2]);
    return found ? found[1].trim() : null;
  };
  $("m-boiler").textContent = grab("boiler") || "93 C";
  $("m-pressure").textContent = grab("max_pressure") || "12 bar";
  $("m-grinder").textContent = (grab("grinder") || "generic").replace(/"/g, "");
}

// ----------------------------------------------------------------- actions
async function check() {
  if (state.running) return;
  setBusy(true);
  hideBanner();
  try {
    const result = await api("/api/check", { code: $("code").value });
    renderDiagnostics(result.diagnostics || []);
    const errors = (result.diagnostics || []).filter((d) => d.severity === "error");
    if (result.ok) {
      setStatus("ok", "检查通过");
      showBanner("warn", "静态检查通过", "没有错误。按 ⌘↵ 或点击“运行”在虚拟机上执行。");
    } else {
      setStatus("bad", "检查失败");
      showBanner("bad", "静态检查未通过", `${errors.length} 个错误 — 修正后再运行。`);
    }
  } catch (error) {
    setStatus("bad", "无法连接");
    showBanner("bad", "后端不可用", `${error.message} — 请用 crema serve 启动。`);
  } finally {
    setBusy(false);
  }
}

async function run() {
  if (state.running) return;
  setBusy(true);
  hideBanner();
  try {
    const seed = Number.parseInt($("seed").value, 10) || 0;
    const result = await api("/api/run", { code: $("code").value, seed });
    renderDiagnostics(result.diagnostics || []);
    if (!result.trace) {
      setStatus("bad", "未运行");
      showBanner("bad", "编译失败", "先修正诊断列表里的错误，再运行。");
      return;
    }
    renderTrace(result.trace);
  } catch (error) {
    setStatus("bad", "请求失败");
    showBanner("bad", "运行失败", error.message);
  } finally {
    setBusy(false);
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
function clearOutput() {
  $("metrics").innerHTML = "";
  $("timeline").innerHTML = `<div class="tl-empty">等待运行…</div>`;
  $("log").innerHTML = `<div class="log-empty">等待运行…</div>`;
  $("timeline-total").textContent = "—";
  $("log-count").textContent = "—";
  for (const id of ["chart-shot", "chart-temp"]) {
    $(id).innerHTML = `<text x="170" y="80" text-anchor="middle" class="chart-empty">等待运行</text>`;
  }
}

function renderTrace(trace) {
  const status = trace.status;
  const label = STATUS_LABEL[status] || status;
  $("duration-pill").textContent = fmtClock(trace.duration_s);
  setStatus(
    status === "ok" ? "ok" : status === "assert_failed" ? "warn" : "bad",
    label
  );

  if (trace.failure) {
    const failure = trace.failure;
    const where = failure.line ? `第 ${failure.line} 行 · ` : "";
    showBanner(status === "assert_failed" ? "warn" : "bad", `${label}`, `${where}${failure.message}`);
  } else {
    hideBanner();
  }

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
    box.innerHTML = `<div class="metric"><div class="k">结果</div><div class="v">${escapeHtml(STATUS_LABEL[trace.status] || trace.status)}</div></div>`;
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
    svg.innerHTML = `<text x="170" y="80" text-anchor="middle" class="chart-empty">无采样数据</text>`;
    return;
  }
  const window = shotWindow(trace.steps || [], samples, trace.duration_s);
  const points = window.points;
  if (!points.length) {
    svg.innerHTML = `<text x="170" y="80" text-anchor="middle" class="chart-empty">无萃取窗口</text>`;
    return;
  }
  const { w, h, pad } = chartShell();
  const plotW = w - pad.l - pad.r;
  const plotH = h - pad.t - pad.b;
  const span = Math.max(0.1, window.t1 - window.t0);
  const weightMax = Math.max(40, niceMax(Math.max(...points.map((p) => p.weight))));
  const pressureMax = Math.max(12, niceMax(Math.max(...points.map((p) => p.pressure))));

  const weightPath = linePath(
    points.map((p) => ({ x: p.t - window.t0, v: p.weight })),
    { w, h, pad, min: 0, max: weightMax, tMax: span }
  );
  const pressurePath = linePath(
    points.map((p) => ({ x: p.t - window.t0, v: p.pressure })),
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

  svg.innerHTML = `
    ${grid}
    <path class="area-weight" d="${areaPath}"/>
    <path class="line-weight" d="${weightPath}"/>
    <path class="line-pressure" d="${pressurePath}"/>
    <text class="unit weight" x="${pad.l}" y="9">出液 g</text>
    <text class="unit pressure" x="${w - pad.r}" y="9" text-anchor="end">压力 bar</text>
    <text class="ax" x="${pad.l}" y="${h - 5}">0s</text>
    <text class="ax" x="${w - pad.r}" y="${h - 5}" text-anchor="end">${fmtNum(span)}s</text>
  `;
}

function renderTempChart(trace) {
  const svg = $("chart-temp");
  const samples = trace.samples || [];
  if (!samples.length) {
    svg.innerHTML = `<text x="170" y="80" text-anchor="middle" class="chart-empty">无采样数据</text>`;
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
    <text class="unit weight" x="${pad.l}" y="9">锅炉 °C</text>
    <text class="unit" x="${w - pad.r}" y="9" text-anchor="end" fill="#f0d9b5">奶温 °C</text>
    <text class="ax" x="${pad.l}" y="${h - 5}">0s</text>
    <text class="ax" x="${w - pad.r}" y="${h - 5}" text-anchor="end">${fmtNum(total)}s</text>
  `;
}

function renderTimeline(trace) {
  const container = $("timeline");
  const rows = stepRows(trace.steps || [], trace.duration_s);
  $("timeline-total").textContent = fmtClock(trace.duration_s);
  if (!rows.length) {
    container.innerHTML = `<div class="tl-empty">没有执行步骤</div>`;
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
  $("log-count").textContent = entries.length ? `${entries.length} 条` : "0 条";
  if (!entries.length) {
    $("log").innerHTML = `<div class="log-empty">本次运行没有日志</div>`;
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
  code.addEventListener("input", syncGutter);
  code.addEventListener("scroll", syncGutterScroll);
  code.addEventListener("keydown", (event) => {
    if (event.key === "Tab") insertTab(event);
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
      event.preventDefault();
      run();
    }
  });
  $("run-btn").addEventListener("click", run);
  $("check-btn").addEventListener("click", check);
  $("seed").addEventListener("keydown", (event) => {
    if (event.key === "Enter") run();
  });
}

async function boot() {
  wire();
  clearOutput();
  try {
    const result = await api("/api/recipes");
    state.recipes = result.recipes || [];
    renderRecipes();
    if (!state.recipes.length) {
      setStatus("bad", "没有配方");
      showBanner("bad", "配方库为空", "把 .brew 文件放进 recipes/ 后刷新。");
      return;
    }
    const preferred =
      state.recipes.find((recipe) => recipe.name === "espresso.brew") || state.recipes[0];
    selectRecipe(preferred.name, { autorun: true });
  } catch (error) {
    setStatus("bad", "离线");
    showBanner("bad", "无法连接 Crema 后端", `${error.message} — 请在项目目录运行 crema serve。`);
    previewMachine("");
  }
}

boot();
