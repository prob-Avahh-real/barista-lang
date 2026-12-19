import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { assertProgramSource } from "./core.js";

const publicDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../public");

function startFallbackServer() {
  const server = http.createServer(async (req, res) => {
    const urlPath = decodeURIComponent((req.url || "/").split("?")[0]);
    const rel = urlPath === "/" ? "index.html" : urlPath.replace(/^\/+/, "");
    const target = path.resolve(publicDir, rel);
    const inside = target === publicDir || target.startsWith(publicDir + path.sep);
    const brew = rel.endsWith(".brew");
    try {
      if (!brew && inside && rel && !rel.includes("..")) {
        const body = await readFile(target);
        const type = rel.endsWith(".json")
          ? "application/json"
          : rel.endsWith(".js")
            ? "application/javascript"
            : rel.endsWith(".css")
              ? "text/css"
              : rel.endsWith(".html")
                ? "text/html"
                : "application/octet-stream";
        res.writeHead(200, { "Content-Type": type });
        res.end(body);
        return;
      }
    } catch {
      // Missing files, and every .brew path, use the SPA fallback below.
    }
    const page = await readFile(path.join(publicDir, "index.html"));
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    res.end(page);
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve(server));
  });
}

test("SPA fallback must not become the recipe in the editor bundle", async () => {
  const server = await startFallbackServer();
  const { port } = server.address();
  const base = `http://127.0.0.1:${port}`;
  try {
    const health = await fetch(`${base}/api/health`);
    assert.equal(health.status, 200);
    assert.match(health.headers.get("content-type") || "", /text\/html/);
    assert.match(await health.text(), /<!doctype html>/i);

    const brew = await fetch(`${base}/showcases/units.brew`);
    assert.equal(brew.status, 200);
    const brewText = await brew.text();
    assert.match(brewText, /<!doctype html>/i);
    assert.throws(
      () => assertProgramSource(brewText, brew.headers.get("content-type") || ""),
      /web page/
    );

    const bundled = await fetch(`${base}/showcases.json`);
    assert.equal(bundled.status, 200);
    const payload = JSON.parse(
      assertProgramSource(await bundled.text(), bundled.headers.get("content-type") || "")
    );
    const units = payload.showcases.find((item) => item.id === "units");
    const espresso = payload.showcases.find((item) => item.id === "espresso");
    assert.match(units.code, /18g \+ 93C/);
    assert.match(espresso.code, /extract at 9bar/);
    assert.doesNotMatch(units.code, /<!doctype html>/i);
    assert.doesNotMatch(espresso.code, /<!doctype html>/i);
  } finally {
    server.close();
  }
});
