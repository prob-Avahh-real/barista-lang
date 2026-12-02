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
  if (!Number.isFinite(score)) return { label: "未评分", tone: "muted" };
  if (score >= 85) return { label: "出色", tone: "ok" };
  if (score >= 70) return { label: "不错", tone: "good" };
  if (score >= 55) return { label: "一般", tone: "warn" };
  return { label: "欠佳", tone: "bad" };
}

export function summary(trace) {
  const m = (trace && trace.metrics) || {};
  const rows = [];
  if (m.shot) {
    const s = m.shot;
    rows.push({ key: "yield", label: "出液", value: fmtNum(s.yield_g), unit: "g" });
    rows.push({ key: "time", label: "时间", value: fmtNum(s.time_s), unit: "s" });
    rows.push({ key: "ratio", label: "粉液比", value: `1:${fmtNum(s.ratio, 2)}`, unit: "" });
    rows.push({ key: "temp", label: "水温", value: fmtNum(s.brew_temp_c), unit: "°C" });
    const band = qualityBand(s.quality);
    rows.push({
      key: "quality",
      label: "评分",
      value: fmtNum(s.quality),
      unit: "/100",
      tone: band.tone,
      band: band.label,
      progress: Math.max(0, Math.min(100, s.quality)),
    });
  }
  if (m.milk) {
    rows.push({ key: "milk", label: "奶温", value: fmtNum(m.milk.temp_c), unit: "°C" });
    rows.push({ key: "milkvol", label: "奶量", value: fmtNum(m.milk.volume_ml, 0), unit: "ml" });
  }
  if (Number.isFinite(m.cup_ml) && m.cup_ml > 0) {
    rows.push({ key: "cup", label: "杯中", value: fmtNum(m.cup_ml, 0), unit: "ml" });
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
        label: task === 1 ? "主流程" : `并行 ${task - 1}`,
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
  const t1 = Math.min(duration || extract.end + pad, extract.end + pad);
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
