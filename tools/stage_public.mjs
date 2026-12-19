// Copy the IDE and the Python package into public/ for static hosting.
// The published site has no Python process: the browser loads these modules
// into Pyodide. `npm run build` refreshes the folder; `--check` fails if it
// has drifted from the sources.

import { spawnSync } from "node:child_process";
import { mkdir, readdir, readFile, rm, writeFile, cp, mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const webDir = path.join(root, "src", "crema", "web");
const recipeDir = path.join(root, "src", "crema", "recipes");
const packageDir = path.join(root, "src", "crema");
const publicDir = path.join(root, "public");

async function writeShowcases() {
  const manifest = JSON.parse(await readFile(path.join(webDir, "showcases", "manifest.json"), "utf8"));
  const showcases = [];
  for (const spec of manifest.showcases) {
    const source = spec.recipe
      ? path.join(recipeDir, spec.recipe)
      : path.join(webDir, "showcases", spec.file);
    showcases.push({ ...spec, code: await readFile(source, "utf8") });
  }
  const text = `${JSON.stringify({ showcases }, null, 2)}\n`;
  await writeFile(path.join(webDir, "showcases.json"), text);
}

async function stage(dest) {
  await writeShowcases();
  await rm(dest, { recursive: true, force: true });
  await cp(webDir, dest, {
    recursive: true,
    filter: (source) => !source.endsWith(".test.mjs"),
  });

  const names = (await readdir(recipeDir)).filter((name) => name.endsWith(".brew")).sort();
  const recipes = [];
  for (const name of names) {
    const code = await readFile(path.join(recipeDir, name), "utf8");
    recipes.push({
      name,
      title: name.replace(/\.brew$/, "").replaceAll("_", " "),
      code,
    });
  }
  await writeFile(
    path.join(dest, "library.json"),
    `${JSON.stringify({ ok: true, recipes }, null, 2)}\n`
  );

  const engineDir = path.join(dest, "engine", "crema");
  await mkdir(engineDir, { recursive: true });
  const pyNames = (await readdir(packageDir))
    .filter((name) => name.endsWith(".py") && name !== "__main__.py")
    .sort();
  const manifest = [];
  for (const name of pyNames) {
    await cp(path.join(packageDir, name), path.join(engineDir, name));
    manifest.push(`crema/${name}`);
  }
  await writeFile(path.join(dest, "engine-manifest.json"), `${JSON.stringify(manifest, null, 2)}\n`);
}

const check = process.argv.includes("--check");
if (!check) {
  await stage(publicDir);
  console.log(`staged ${publicDir}`);
} else {
  const temp = await mkdtemp(path.join(tmpdir(), "crema-public-"));
  try {
    await stage(temp);
    const diff = spawnSync("diff", ["-rq", temp, publicDir], { encoding: "utf8" });
    if (diff.status !== 0) {
      process.stderr.write(diff.stdout || "");
      process.stderr.write(diff.stderr || "");
      process.stderr.write("public/ is stale. Run: npm run build\n");
      process.exit(1);
    }
  } finally {
    await rm(temp, { recursive: true, force: true });
  }
}
