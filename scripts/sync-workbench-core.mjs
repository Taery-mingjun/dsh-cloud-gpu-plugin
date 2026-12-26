#!/usr/bin/env node
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { promises as fs } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const pluginRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const lock = JSON.parse(await fs.readFile(path.join(pluginRoot, "scripts/workbench-source.json"), "utf8"));
const sourceArg = process.argv.slice(2).find((arg) => arg.startsWith("--source="))?.slice(9);
const configuredSource = sourceArg || process.env.WORKBENCH_SOURCE_DIR;
if (!configuredSource?.trim()) {
  throw new Error("WORKBENCH_SOURCE_DIR_MISSING: set WORKBENCH_SOURCE_DIR to a clean local checkout of " + lock.repository + " at " + lock.commit);
}
const sourceRoot = path.resolve(configuredSource);
try {
  const info = await fs.stat(sourceRoot);
  if (!info.isDirectory()) throw new Error("not a directory");
} catch (error) {
  throw new Error("WORKBENCH_SOURCE_DIR_INVALID: source directory does not exist or is not accessible: " + sourceRoot + " (" + error.message + ")");
}
const runGit = (...args) => {
  try { return execFileSync("git", args, { cwd: sourceRoot, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim(); }
  catch (error) { throw new Error("WORKBENCH_SOURCE_GIT_ERROR: " + args.join(" ") + " failed in " + sourceRoot + "; verify Git installation and that this is a repository. " + String(error.stderr || error.message).trim()); }
};
const remote = runGit("remote", "get-url", "origin").replace(/\\.git$/, "");
function matchesCanonicalRemote(value) {
  if (/^[^/@:]+@[^/:]+:.+$/.test(value)) {
    const [host, repoPath] = value.split(":");
    return host === "git@github.com" && repoPath === lock.repository;
  }
  try {
    const parsed = new URL(value);
    return ["https:", "http:"].includes(parsed.protocol) &&
      parsed.hostname.toLowerCase() === "github.com" &&
      parsed.pathname.replace(/\\.git$/, "").replace(/^\\//, "") === lock.repository;
  } catch { return false; }
}
if (!matchesCanonicalRemote(remote)) {
  throw new Error("WORKBENCH_SOURCE_REMOTE_MISMATCH: expected https://github.com/" + lock.repository + " or its SSH equivalent; got " + remote);
}
const commit = runGit("rev-parse", "HEAD");
if (commit !== lock.commit) {
  throw new Error("Workbench source commit mismatch: expected " + lock.commit + ", got " + commit);
}
const dirty = runGit("status", "--porcelain");
if (dirty) throw new Error("Workbench source checkout is dirty; commit or discard local changes before syncing.");

const outputRoot = path.join(pluginRoot, lock.generatedRoot);
const digest = (bytes) => createHash("sha256").update(bytes).digest("hex");
const generated = new Map();

async function write(relative, inputBytes) {
  const textExtensions = new Set([".py", ".js", ".mjs", ".ts", ".html", ".css", ".json", ".md", ".yml", ".yaml", ".txt"]);
  const extension = path.extname(relative).toLowerCase();
  const bytes = textExtensions.has(extension)
    ? Buffer.from(inputBytes.toString("utf8").replace(/\\r\\n?/g, "\\n"), "utf8")
    : inputBytes;
  const target = path.join(outputRoot, relative);
  await fs.mkdir(path.dirname(target), { recursive: true });
  const temp = target + ".sync-tmp";
  await fs.writeFile(temp, bytes);
  await fs.rename(temp, target);
  generated.set(relative.split(path.sep).join("/"), digest(bytes));
}

async function walkFiles(root, relative = "") {
  const entries = await fs.readdir(path.join(root, relative), { withFileTypes: true });
  const result = [];
  for (const entry of entries.sort((a, b) => a.name < b.name ? -1 : a.name > b.name ? 1 : 0)) {
    const child = path.join(relative, entry.name);
    if (entry.isDirectory()) result.push(...await walkFiles(root, child));
    else if (entry.isFile()) result.push(child);
    else throw new Error("Unsupported source filesystem entry: " + child);
  }
  return result;
}

const sourceCore = path.join(sourceRoot, "core");
const coreFiles = (await walkFiles(sourceCore)).filter((file) => file.endsWith(".py"));
const pluginOnly = new Set(lock.preservedPluginCoreModules);
for (const name of pluginOnly) {
  await fs.access(path.join(outputRoot, "core", name));
}
const overlays = {};
for (const [name, relative] of Object.entries(lock.overlayFiles)) {
  overlays[name] = await fs.readFile(path.join(pluginRoot, relative), "utf8");
}

for (const relative of coreFiles) {
  let content = await fs.readFile(path.join(sourceCore, relative), "utf8");
  if (relative === "handlers.py") {
    const commandAnchor = '    "settings.layout.get", "settings.layout.set", "settings.layout.reset",\n)';
    if (content.split(commandAnchor).length !== 2) throw new Error("handlers.py command registry anchor changed");
    content = content.replace(commandAnchor, '    "settings.layout.get", "settings.layout.set", "settings.layout.reset",\n' + overlays.handlers_commands.trimEnd() + "\n)");
    const dispatchAnchor = "        # ---- 用户态扩展：同一 dispatch 入口，支持私有扩展热插拔 ----";
    if (content.split(dispatchAnchor).length !== 2) throw new Error("handlers.py dispatch anchor changed");
    content = content.replace(dispatchAnchor, overlays.handlers.trimEnd() + "\n\n" + dispatchAnchor);
  } else if (relative === "manifest.py") {
    const anchor = "    ])\n    return ops";
    if (content.split(anchor).length !== 2) throw new Error("manifest.py overlay anchor changed");
    content = content.replace(anchor, "\n" + overlays["manifest.py"].trimEnd() + "\n" + anchor);
  } else if (relative === "permissions.py") {
    const anchor = '    "settings.layout.reset": "write",\n}';
    if (content.split(anchor).length !== 2) throw new Error("permissions.py overlay anchor changed");
    content = content.replace(anchor, '    "settings.layout.reset": "write",\n' + overlays["permissions.py"].trimEnd() + "\n}");
  }
  await write(path.join("core", relative), Buffer.from(content, "utf8"));
}

const actualCore = (await walkFiles(path.join(outputRoot, "core"))).filter((file) => file.endsWith(".py"));
const expectedCore = new Set([...coreFiles, ...pluginOnly]);
const unexpectedCore = actualCore.filter((file) => !expectedCore.has(file));
if (unexpectedCore.length) throw new Error("Unexpected unclassified plugin core files: " + unexpectedCore.join(", "));

for (const name of ["app.py", "run.py"]) {
  await write(name, await fs.readFile(path.join(sourceRoot, name)));
}

const sourceWeb = path.join(sourceRoot, "web");
const webFiles = await walkFiles(sourceWeb);
const decoded = new Set();
for (const relative of webFiles) {
  if (relative.endsWith(".b64")) {
    const outputRelative = relative.slice(0, -4);
    const encodedRaw = await fs.readFile(path.join(sourceWeb, relative));
    const encoded = encodedRaw.toString("utf8").replace(/\\s+/g, "");
    const encodedBytes = encodedRaw;
    const bytes = Buffer.from(encoded, "base64");
    if (!bytes.length || bytes.toString("base64").replace(/=+$/, "") !== encoded.replace(/=+$/, "")) {
      throw new Error("Invalid base64 web asset: " + relative);
    }
    const existing = webFiles.includes(outputRelative)
      ? await fs.readFile(path.join(sourceWeb, outputRelative))
      : null;
    // Some legacy .webp/.b64 pairs are byte-identical base64 text aliases;
    // preserve their existing served file. Decode only when no binary alias
    // exists (the bundled example PNG is the current case).
    if (existing && existing.equals(encodedBytes)) continue;
    if (existing && !existing.equals(bytes)) throw new Error("Base64 and binary web assets disagree: " + relative);
    await write(path.join("web", outputRelative), bytes);
    decoded.add(outputRelative);
  } else if (!decoded.has(relative)) {
    await write(path.join("web", relative), await fs.readFile(path.join(sourceWeb, relative)));
  }
}

const expectedWeb = new Set(webFiles.filter((file) => !file.endsWith(".b64")).map((file) => file.split(path.sep).join("/")));
for (const file of webFiles.filter((item) => item.endsWith(".b64"))) {
  expectedWeb.add(file.slice(0, -4).split(path.sep).join("/"));
}
const actualWeb = (await walkFiles(path.join(outputRoot, "web"))).map((file) => file.split(path.sep).join("/"));
const unexpectedWeb = actualWeb.filter((file) => !expectedWeb.has(file));
if (unexpectedWeb.length) throw new Error("Unexpected unclassified plugin WebUI files: " + unexpectedWeb.join(", "));

for (const relative of lock.approvedData) {
  await write(path.join("data", relative.slice("data/".length)), await fs.readFile(path.join(sourceRoot, relative)));
}

for (const [sourceRelative, targetRelative] of Object.entries(lock.canonicalTestFiles)) {
  await write(targetRelative, await fs.readFile(path.join(sourceRoot, sourceRelative)));
}

const actualData = await walkFiles(path.join(outputRoot, "data"));
const expectedData = new Set(lock.approvedData.map((relative) => relative.slice("data/".length)));
const unexpectedData = actualData.map((file) => file.split(path.sep).join("/")).filter((file) => !expectedData.has(file));
if (unexpectedData.length) throw new Error("Unexpected unclassified runtime data files (possible private data): " + unexpectedData.join(", "));

for (const relative of [
  "assets/cloud-gpu-workbench-logo.png",
  "assets/forge.png",
  "assets/forge.ico",
]) {
  await write(relative, await fs.readFile(path.join(sourceRoot, relative)));
}

const manifest = {
  schema_version: 1,
  source_repository: lock.repository,
  source_branch: lock.branch,
  source_commit: commit,
  files: Object.fromEntries([...generated.entries()].sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0)),
};
const manifestBytes = Buffer.from(JSON.stringify(manifest, null, 2) + "\n", "utf8");
const manifestPath = path.join(outputRoot, ".source-manifest.json");
const manifestTemp = manifestPath + ".sync-tmp";
await fs.writeFile(manifestTemp, manifestBytes);
await fs.rename(manifestTemp, manifestPath);

console.log("Synchronized " + generated.size + " Workbench runtime files from " + commit);
console.log("Plugin-only modules preserved: " + [...pluginOnly].join(", "));
console.log("DSH overlays applied: " + Object.keys(overlays).join(", "));
