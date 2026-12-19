// Pure view-model helpers for the Crema IDE. No DOM here, so `node --test`
// can exercise every measurement and grouping rule directly.

export function fmtNum(x, digits = 1) {
  if (!Number.isFinite(x)) return "—";
  const s = Math.abs(x) >= 100 ? x.toFixed(0) : x.toFixed(digits);
  return s.replace(/\.0+$/, "").replace(/(\.\d*[1-9])0+$/, "$1");
}

export function fmtClock(t) {
  if (!Number.isFinite(t)) return "—";
  if (t >= 60) {
    const m = Math.floor(t / 60);
    const s = Math.round(t % 60);
    return `${m}:${String(s).padStart(2, "0")}`;
  }
  return `${t.toFixed(1)}s`;
}

export function niceMax(value) {
  if (!Number.isFinite(value) || value <= 0) return 1;
  if (value >= 10) return Math.ceil(value * 1.08 / 10) * 10;
  return Math.ceil(value * 1.08 * 10) / 10;
}

export function axisTicks(max, count = 4) {
  const out = [];
  for (let i = 0; i <= count; i += 1) out.push((max * i) / count);
  return out;
}

// points: [{x, v}], x in the same units as tMax
export function linePath(points, { w = 340, h = 150, pad = { l: 30, r: 12, t: 10, b: 20 }, min = 0, max = 1, tMax = 1 } = {}) {
  if (!points || points.length === 0 || !(tMax > 0)) return "";
  const plotW = w - pad.l - pad.r;
  const plotH = h - pad.t - pad.b;
  const span = max - min || 1;
  return points
    .map((p, i) => {
      const x = pad.l + Math.min(1, Math.max(0, p.x / tMax)) * plotW;
      const y = pad.t + (1 - Math.min(1, Math.max(0, (p.v - min) / span))) * plotH;
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

export function qualityBand(score) {
  if (!Number.isFinite(score)) return { label: "Unscored", tone: "muted" };
  if (score >= 85) return { label: "Excellent", tone: "ok" };
  if (score >= 70) return { label: "Good", tone: "good" };
  if (score >= 55) return { label: "Fair", tone: "warn" };
  return { label: "Poor", tone: "bad" };
}

export function summary(trace) {
  const m = (trace && trace.metrics) || {};
  const rows = [];
  if (m.shot) {
    const s = m.shot;
    rows.push({ key: "yield", label: "Yield", value: fmtNum(s.yield_g), unit: "g" });
    rows.push({ key: "time", label: "Time", value: fmtNum(s.time_s), unit: "s" });
    rows.push({ key: "ratio", label: "Ratio", value: `1:${fmtNum(s.ratio, 2)}`, unit: "" });
    rows.push({ key: "temp", label: "Brew temp", value: fmtNum(s.brew_temp_c), unit: "°C" });
    const band = qualityBand(s.quality);
    rows.push({
      key: "quality",
      label: "Score",
      value: fmtNum(s.quality),
      unit: "/100",
      tone: band.tone,
      band: band.label,
      progress: Math.max(0, Math.min(100, s.quality)),
    });
  }
  if (m.milk) {
    rows.push({ key: "milk", label: "Milk", value: fmtNum(m.milk.temp_c), unit: "°C" });
    rows.push({ key: "milkvol", label: "Milk volume", value: fmtNum(m.milk.volume_ml, 0), unit: "ml" });
  }
  if (Number.isFinite(m.cup_ml) && m.cup_ml > 0) {
    rows.push({ key: "cup", label: "In cup", value: fmtNum(m.cup_ml, 0), unit: "ml" });
  }
  const samples = (trace && trace.samples) || [];
  if (!m.shot && samples.length) {
    const peak = samples.reduce((max, sample) => Math.max(max, Number(sample.pressure) || 0), 0);
    rows.push({
      key: "peak",
      label: "Peak pressure",
      value: fmtNum(peak, 1),
      unit: "bar",
      tone: peak > 12 ? "bad" : undefined,
    });
    const last = samples[samples.length - 1];
    rows.push({ key: "boiler", label: "Boiler", value: fmtNum(last.boiler), unit: "°C" });
  }
  return rows;
}

export function stepRows(steps, total) {
  const rows = new Map();
  for (const step of steps || []) {
    if (step.op === "parallel") continue; // the join band is redundant in the UI
    const task = step.task ?? 1;
    if (!rows.has(task)) {
      rows.set(task, {
        task,
        label: task === 1 ? "Main" : `Parallel ${task - 1}`,
        items: [],
      });
    }
    const end = Number.isFinite(step.end) ? step.end : total;
    const duration = Math.max(0, end - step.start);
    rows.get(task).items.push({
      id: step.id,
      op: step.op,
      label: step.label,
      status: step.status,
      start: step.start,
      end,
      duration,
      leftPct: total > 0 ? (step.start / total) * 100 : 0,
      widthPct: total > 0 ? Math.max(0.6, (duration / total) * 100) : 0,
    });
  }
  return [...rows.values()]
    .sort((a, b) => a.task - b.task)
    .map((row) => ({
      ...row,
      items: row.items.sort((a, b) => a.start - b.start),
    }));
}

export function shotWindow(steps, samples, duration, pad = 1.5) {
  const extract = (steps || []).find((s) => s.op === "extract" && Number.isFinite(s.end));
  if (!extract) {
    return { t0: 0, t1: duration || 1, points: samples || [] };
  }
  const t0 = Math.max(0, extract.start - pad);
  // The tripping sample can land a tick past the rounded run duration.
  const lastT = (samples || []).reduce((max, sample) => Math.max(max, Number(sample.t) || 0), 0);
  const t1 = Math.min(Math.max(duration || 0, lastT), extract.end + pad);
  return {
    t0,
    t1,
    points: (samples || []).filter((s) => s.t >= t0 && s.t <= t1),
  };
}

export function pct(value, total) {
  if (!(total > 0)) return 0;
  return Math.max(0, Math.min(100, (value / total) * 100));
}

// Static hosts often answer a missing or unknown path with index.html and 200.
// Recipe text must never be that page.
export function assertProgramSource(text, contentType = "") {
  const type = String(contentType || "").toLowerCase();
  const head = String(text || "").trimStart().slice(0, 32).toLowerCase();
  if (type.includes("text/html") || head.startsWith("<!doctype") || head.startsWith("<html")) {
    throw new Error("recipe source was replaced by a web page");
  }
  return text;
}

export function errorLines(diagnostics, trace) {
  const lines = [];
  const seen = new Set();
  const add = (line) => {
    if (!Number.isInteger(line) || line < 1 || seen.has(line)) return;
    seen.add(line);
    lines.push(line);
  };
  for (const diag of diagnostics || []) {
    if (diag && diag.severity === "error") add(diag.line);
  }
  if (trace && trace.failure) add(trace.failure.line);
  return lines;
}

export function chartNote(intent, trace) {
  if (!trace) {
    return "The editor shows the compiler result. An extraction curve appears after a program runs.";
  }
  if (trace.status === "fault") {
    return "The extraction chart is the cutoff. The red line is the machine's pressure limit; the trace stops once pressure crosses it.";
  }
  if (trace.metrics && trace.metrics.shot) {
    return "Gold is yield in the cup. The dashed line is group pressure. The timeline replays the virtual clock.";
  }
  return "Telemetry from the deterministic simulator. The same seed replays the same trace.";
}

export function outcomeCopy(intent, payload) {
  const diagnostics = (payload && payload.diagnostics) || [];
  const errors = diagnostics.filter((diag) => diag.severity === "error");
  const trace = payload && payload.trace;
  const first = errors[0];

  if (intent === "units") {
    if (first) {
      const where = first.line ? `Line ${first.line}: ` : "";
      return {
        tone: "bad",
        status: "bad",
        statusText: "Compile error",
        title: "Units are types",
        detail: `${where}${first.message}. The compiler rejected this mix of grams and degrees before the machine started.`,
      };
    }
    return {
      tone: "warn",
      status: "warn",
      statusText: "Check failed",
      title: "Expected a unit error",
      detail: "This program compiled. The demo is 18g + 93C, which should be rejected.",
    };
  }

  if (!trace) {
    if (payload && payload.ok) {
      const warnings = diagnostics.filter((diag) => diag.severity === "warning").length;
      const extra = warnings ? ` ${warnings} warning${warnings === 1 ? "" : "s"} still listed below.` : "";
      return {
        tone: warnings ? "warn" : "ok",
        status: warnings ? "warn" : "ok",
        statusText: "Check passed",
        title: "Static check passed",
        detail: `No errors.${extra} Press Run to execute this recipe on the virtual machine.`,
      };
    }
    return {
      tone: "bad",
      status: "bad",
      statusText: "Compile error",
      title: "Compile failed",
      detail: first ? `${first.code} · ${first.message}` : "Fix the errors below, then run again.",
    };
  }

  if (trace.status === "fault") {
    const failure = trace.failure || {};
    const where = failure.line ? `Line ${failure.line}. ` : "";
    const message = failure.message || "The machine halted.";
    return {
      tone: "bad",
      status: "bad",
      statusText: intent === "safety" ? "Safety cutoff" : "Machine halted",
      title: intent === "safety" ? "Safety cutoff" : "Machine halted",
      detail: `${where}${message} The simulator stopped the recipe and kept this trace.`,
    };
  }

  if (trace.status === "assert_failed") {
    const failure = trace.failure || {};
    return {
      tone: "warn",
      status: "warn",
      statusText: "Assertion failed",
      title: "Assertion failed",
      detail: failure.message || "An assertion stopped the recipe.",
    };
  }

  if (trace.status !== "ok") {
    const failure = trace.failure || {};
    return {
      tone: "bad",
      status: "bad",
      statusText: "Run stopped",
      title: "Run stopped",
      detail: failure.message || String(trace.status),
    };
  }

  const shot = trace.metrics && trace.metrics.shot;
  const clock = fmtClock(trace.duration_s);
  let detail = `Virtual clock ${clock}. The same seed replays the same trace.`;
  if (shot) {
    detail = `${fmtNum(shot.yield_g)} g in ${fmtNum(shot.time_s)} s · ratio 1:${fmtNum(shot.ratio, 2)} · score ${fmtNum(shot.quality)}. Virtual clock ${clock}.`;
  }
  return {
    tone: "ok",
    status: "ok",
    statusText: intent === "espresso" ? "Shot complete" : "Run complete",
    title: intent === "espresso" ? "Espresso extraction" : "Run complete",
    detail,
  };
}
