import test from "node:test";
import assert from "node:assert/strict";

import {
  applyRecipeParameter,
  assertProgramSource,
  axisTicks,
  chartNote,
  errorLines,
  fmtClock,
  fmtNum,
  linePath,
  niceMax,
  outcomeCopy,
  parseRecipeView,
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
  assert.equal(rows[0].label, "Main");
  assert.equal(rows[1].label, "Parallel 1");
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

test("shotWindow keeps a cutoff sample that rounds past the run duration", () => {
  const window = shotWindow(
    [{ op: "extract", start: 49, end: 50.49 }],
    [{ t: 49.5, pressure: 9 }, { t: 50.51, pressure: 12.28 }],
    50.49,
    1.5
  );
  assert.equal(window.points.at(-1).pressure, 12.28);
});

test("summary shows the pressure that tripped a cutoff", () => {
  const rows = summary({
    duration_s: 50,
    metrics: { cup_ml: 1.5 },
    samples: [
      { pressure: 3, boiler: 90 },
      { pressure: 12.3, boiler: 93.4 },
    ],
  });
  const peak = rows.find((row) => row.key === "peak");
  assert.equal(peak.value, "12.3");
  assert.equal(peak.tone, "bad");
  assert.equal(rows.find((row) => row.key === "boiler").value, "93.4");
});

test("outcome copy for the three guided demos", () => {
  const units = outcomeCopy("units", {
    ok: false,
    diagnostics: [{ severity: "error", code: "E102", message: "cannot add g and °C", line: 11 }],
    trace: null,
  });
  assert.equal(units.title, "Units are types");
  assert.match(units.detail, /Line 11: cannot add g and °C/);

  const safety = outcomeCopy("safety", {
    ok: false,
    diagnostics: [],
    trace: {
      status: "fault",
      duration_s: 50.5,
      failure: { message: "group overpressure: 12.3 bar (limit 12.0 bar)", line: 17 },
      metrics: {},
    },
  });
  assert.equal(safety.title, "Safety cutoff");
  assert.match(safety.detail, /12\.3 bar/);

  const shot = outcomeCopy("espresso", {
    ok: true,
    diagnostics: [],
    trace: {
      status: "ok",
      duration_s: 70.2,
      metrics: { shot: { yield_g: 36, time_s: 27.1, ratio: 2, quality: 97.4 } },
    },
  });
  assert.equal(shot.tone, "ok");
  assert.match(shot.detail, /36 g in 27.1 s/);
  assert.match(chartNote("espresso", shot && { status: "ok", metrics: { shot: {} } }), /Gold is yield/);
  assert.match(chartNote("units", null), /extraction curve/);
});

test("errorLines keeps compile and fault lines distinct", () => {
  assert.deepEqual(
    errorLines(
      [
        { severity: "error", line: 11 },
        { severity: "warning", line: 3 },
      ],
      { failure: { line: 17 } }
    ),
    [11, 17]
  );
  assert.deepEqual(errorLines([{ severity: "error", line: 4 }], { failure: { line: 4 } }), [4]);
});

test("assertProgramSource rejects an HTML fallback page", () => {
  assert.throws(
    () => assertProgramSource("<!doctype html>\n<html lang=\"en\">", "text/html; charset=utf-8"),
    /web page/
  );
  assert.throws(() => assertProgramSource("  <html><body>Crema</body></html>", "text/plain"), /web page/);
  assert.equal(assertProgramSource("# Units\nlet bad = 18g + 93C\n", "application/octet-stream").includes("18g"), true);
});

const ESPRESSO = `# Espresso
machine LineaMini {
  boiler: 93C
  max_pressure: 12bar
  grinder: "Niche Zero"
}
let dose = 18g
let ratio = 2.0
recipe espresso(dose_g = dose) {
  ready within 1C
  grind dose_g at 12
  tamp 12N
  preinfuse 3s at 3bar
  let shot = extract at 9bar
    to dose_g * ratio
    timeout 40s
  serve "espresso"
}
`;

test("visual view reads espresso parameters and steps", () => {
  const view = parseRecipeView(ESPRESSO);
  assert.equal(view.useful, true);
  assert.equal(view.recipe, "espresso");
  assert.equal(view.machine.name, "LineaMini");
  assert.equal(view.parameters.find((item) => item.id === "dose").value, 18);
  assert.equal(view.parameters.find((item) => item.id === "ratio").value, 2);
  assert.equal(view.parameters.find((item) => item.id === "grind").value, 12);
  assert.equal(view.parameters.find((item) => item.id === "extract-pressure").value, 9);
  assert.equal(view.parameters.find((item) => item.id === "timeout").value, 40);
  assert.deepEqual(view.steps.map((step) => step.op), [
    "ready", "grind", "tamp", "preinfuse", "extract", "serve",
  ]);
  assert.equal(view.pressureConflict, null);
});

test("parameter edits rewrite the brew source and stay readable", () => {
  const next = applyRecipeParameter(ESPRESSO, "dose", 20);
  assert.match(next, /let dose = 20g/);
  assert.equal(parseRecipeView(next).parameters.find((item) => item.id === "dose").value, 20);
  const ratio = applyRecipeParameter(ESPRESSO, "ratio", 2.5);
  assert.match(ratio, /let ratio = 2\.5/);
  const grind = applyRecipeParameter(next, "grind", 15);
  assert.match(grind, /grind dose_g at 15/);
  assert.match(grind, /let dose = 20g/);
});

test("units and safety presets are visible without opening the source", () => {
  const units = parseRecipeView("let bad = 18g + 93C\nrecipe never() { serve \"x\" }\n");
  assert.equal(units.unitMixes[0].expression, "18g + 93C");
  assert.equal(units.unitMixes[0].line, 1);
  const safety = parseRecipeView("machine M { max_pressure: 12bar }\nextract at 14bar\n");
  assert.equal(safety.pressureConflict.target, 14);
  assert.equal(safety.pressureConflict.limit, 12);
});

test("unstructured source leaves the visual panel", () => {
  const view = parseRecipeView("hello there\nthis is not a recipe\n");
  assert.equal(view.useful, false);
});

test("pct clamps", () => {
  assert.equal(pct(5, 10), 50);
  assert.equal(pct(-1, 10), 0);
  assert.equal(pct(20, 10), 100);
  assert.equal(pct(1, 0), 0);
});
