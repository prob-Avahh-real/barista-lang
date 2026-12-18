// In-browser Crema runtime for static hosting. The published site has no
// Python process, so this worker loads the same compiler and simulator with
// Pyodide and answers check/run requests from the IDE.

const PYODIDE_INDEX = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/";
const ENGINE_FILE = /^crema\/[A-Za-z0-9_]+\.py$/;

let pyodide = null;
const queue = [];
let pumping = false;

self.onmessage = (event) => {
  queue.push(event.data);
  pump();
};

const booting = boot();

async function boot() {
  self.postMessage({ type: "status", message: "Loading the simulator…" });
  importScripts(`${PYODIDE_INDEX}pyodide.js`);
  pyodide = await loadPyodide({ indexURL: PYODIDE_INDEX });
  self.postMessage({ type: "status", message: "Loading the Crema compiler…" });

  const manifest = await (await fetch("/engine-manifest.json")).json();
  for (const rel of manifest) {
    if (!ENGINE_FILE.test(rel)) throw new Error(`unexpected engine file ${rel}`);
    const response = await fetch(`/engine/${rel}`);
    if (!response.ok) throw new Error(`missing ${rel}`);
    const full = `/pkg/${rel}`;
    const dir = full.split("/").slice(0, -1).join("/");
    try {
      pyodide.FS.mkdirTree(dir);
    } catch {
      /* directory already exists */
    }
    pyodide.FS.writeFile(full, await response.text());
  }

  pyodide.runPython(`
import json
import sys
sys.path.insert(0, "/pkg")
from crema import compile_source, run_source

def crema_check(code):
    result = compile_source(code)
    return json.dumps({
        "ok": bool(result.ok),
        "diagnostics": [item.to_dict() for item in result.diagnostics],
        "recipes": list(result.module.recipes) if result.module else [],
    }, ensure_ascii=False)

def crema_run(code, seed):
    result = compile_source(code)
    diagnostics = [item.to_dict() for item in result.diagnostics]
    if not result.ok:
        return json.dumps({"ok": False, "diagnostics": diagnostics, "trace": None}, ensure_ascii=False)
    trace = run_source(code, seed=int(seed))
    return json.dumps({
        "ok": trace["status"] == "ok",
        "diagnostics": diagnostics,
        "trace": trace,
    }, ensure_ascii=False)
`);
  self.postMessage({ type: "ready" });
}

async function pump() {
  if (pumping) return;
  pumping = true;
  let bootError = null;
  try {
    await booting;
  } catch (error) {
    bootError = error;
  }
  while (queue.length) {
    const job = queue.shift();
    if (bootError) {
      self.postMessage({
        id: job.id,
        ok: false,
        error: bootError.message || String(bootError),
      });
      continue;
    }
    await handle(job);
  }
  pumping = false;
}

async function handle(job) {
  try {
    const code = job.code;
    if (typeof code !== "string" || !code.trim()) throw new Error("missing recipe");
    if (code.length > 512 * 1024) throw new Error("recipe is too large");
    const seed = Number.isInteger(job.seed) ? job.seed : 7;
    pyodide.globals.set("crema_code", code);
    pyodide.globals.set("crema_seed", seed);
    const expr = job.op === "check" ? "crema_check(crema_code)" : "crema_run(crema_code, crema_seed)";
    const raw = pyodide.runPython(expr);
    self.postMessage({ id: job.id, ok: true, payload: JSON.parse(String(raw)) });
  } catch (error) {
    self.postMessage({
      id: job.id,
      ok: false,
      error: error && error.message ? error.message : String(error),
    });
  }
}
