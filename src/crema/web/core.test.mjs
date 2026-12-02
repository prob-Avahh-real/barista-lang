import test from "node:test";
import assert from "node:assert/strict";

import {
  axisTicks,
  fmtClock,
  fmtNum,
  linePath,
  niceMax,
  pct,
  qualityBand,
  shotWindow,
  stepRows,
  summary,
} from "./core.js";

test("fmtNum trims noise but keeps useful precision", () => {
  assert.equal(fmtNum(36), "36");
  assert.equal(fmtNum(26.34), "26.3");
  assert.equal(fmtNum(2, 2), "2");
  assert.equal(fmtNum(1.5, 2), "1.5");
  assert.equal(fmtNum(97.44, 1), "97.4");
  assert.equal(fmtNum(NaN), "—");
});

test("fmtClock switches to m:ss past a minute", () => {
  assert.equal(fmtClock(7.25), "7.3s");
  assert.equal(fmtClock(78.4), "1:18");
  assert.equal(fmtClock(undefined), "—");
});

test("niceMax pads and snaps upward", () => {
  assert.equal(niceMax(36), 40);
  assert.equal(niceMax(3.2), 3.5);
  assert.equal(niceMax(0), 1);
  assert.equal(axisTicks(10, 2).length, 3);
});

test("linePath maps ends of the domain onto the plot box", () => {
  const path = linePath([{ x: 0, v: 0 }, { x: 10, v: 5 }], {
    w: 100,
    h: 50,
    pad: { l: 10, r: 10, t: 5, b: 5 },
    min: 0,
    max: 5,
    tMax: 10,
  });
  assert.equal(path, "M10.0,45.0 L90.0,5.0");
  assert.equal(linePath([], {}), "");
});

test("quality bands", () => {
  assert.equal(qualityBand(92).tone, "ok");
  assert.equal(qualityBand(75).tone, "good");
  assert.equal(qualityBand(60).tone, "warn");
  assert.equal(qualityBand(41).tone, "bad");
  assert.equal(qualityBand(undefined).tone, "muted");
});

test("summary reflects the shot and milk metrics", () => {
  const trace = {
    metrics: {
      shot: { yield_g: 36, time_s: 26.3, ratio: 2, brew_temp_c: 93.4, quality: 97.4 },
      milk: { temp_c: 62, volume_ml: 150 },
      cup_ml: 156,
    },
  };
  const rows = summary(trace);
  assert.equal(rows.find((r) => r.key === "yield").value, "36");
  assert.equal(rows.find((r) => r.key === "ratio").value, "1:2");
  const q = rows.find((r) => r.key === "quality");
  assert.equal(q.tone, "ok");
  assert.equal(q.progress, 97.4);
  assert.ok(rows.some((r) => r.key === "milk"));
});

test("stepRows groups by task and drops the parallel container", () => {
  const steps = [
    { id: 1, task: 1, op: "ready", label: "ready", start: 0, end: 40, status: "ok" },
    { id: 2, task: 1, op: "parallel", label: "parallel", start: 40, end: 70, status: "ok" },
    { id: 3, task: 2, op: "extract", label: "extract", start: 40, end: 68, status: "ok" },
    { id: 4, task: 3, op: "steam", label: "steam", start: 40, end: 64, status: "ok" },
  ];
  const rows = stepRows(steps, 70);
  assert.equal(rows.length, 3);
  assert.equal(rows[0].label, "主流程");
  assert.equal(rows[1].label, "并行 1");
  const extract = rows[1].items[0];
  assert.equal(extract.leftPct.toFixed(1), "57.1");
  assert.ok(extract.widthPct > 39 && extract.widthPct < 41);
});

test("stepRows tolerates an unfinished step", () => {
  const rows = stepRows([{ id: 1, task: 1, op: "extract", start: 10, end: null, status: "error" }], 20);
  assert.equal(rows[0].items[0].end, 20);
  assert.equal(rows[0].items[0].widthPct, 50);
});

test("shotWindow focuses on the extraction", () => {
  const samples = Array.from({ length: 101 }, (_, i) => ({ t: i, v: i }));
  const window = shotWindow(
    [{ op: "extract", start: 40, end: 70 }],
    samples,
    100,
    2
  );
  assert.equal(window.t0, 38);
  assert.equal(window.t1, 72);
  assert.equal(window.points[0].t, 38);
  assert.equal(window.points.at(-1).t, 72);
});

test("pct clamps", () => {
  assert.equal(pct(5, 10), 50);
  assert.equal(pct(-1, 10), 0);
  assert.equal(pct(20, 10), 100);
  assert.equal(pct(1, 0), 0);
});
