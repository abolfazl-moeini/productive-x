// F3-bridge-smoke + F5-e2e (subset): real Chrome, installed extension,
// native host registration, daemon hello and dashboard handoff launch.
// Opt-in: PXX_E2E_BROWSER=1 node tests/e2e/browser_smoke.mjs
import { chromium } from "playwright-core";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, existsSync, mkdirSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const EXT = realpathSync(process.env.PXX_TEST_EXTENSION || join(ROOT, "apps/extension"));
const pxxBin = process.env.PXX_TEST_PXX || join(ROOT, ".venv/bin/pxx");

function fail(message, code = 1) {
  console.error(`browser-smoke: ${message}`);
  process.exit(code);
}

if (!existsSync(pxxBin)) fail("pxx executable not found; run uv sync first", 2);
if (!existsSync(chromium.executablePath())) {
  fail(`playwright chromium not installed (${chromium.executablePath()}); `
    + "run: npx playwright install chromium", 2);
}

const tmp = mkdtempSync(join(process.platform === "darwin" ? "/tmp" : tmpdir(), "pxx-e2e-"));
const home = join(tmp, "home");
const env = { ...process.env, HOME: home, XDG_CONFIG_HOME: join(home, ".config"),
  XDG_DATA_HOME: join(home, "data"), XDG_CACHE_HOME: join(home, "cache"),
  XDG_RUNTIME_DIR: join(tmp, "runtime") };
mkdirSync(home, { recursive: true });
mkdirSync(env.XDG_RUNTIME_DIR, { mode: 0o700 });
const profileDir = join(tmp, "profile");
const cfgDir = join(tmp, "cfg");
let server = null;
let context = null;
let extId = null;

function sh(cmd, args, opts = {}) {
  return execFileSync(cmd, args, { encoding: "utf8", cwd: ROOT, env, ...opts });
}

function createReviewJob() {
  sh(pxxBin, ["init", "--config-dir", cfgDir, "--non-interactive"]);
  sh(pxxBin, ["examples", "playbooks", "knowledge.save", "--config-dir", cfgDir]);
  const node = process.execPath;
  const script = join(cfgDir, "tools", "save-note.mjs");
  writeFileSync(script, `import { writeFileSync } from "node:fs";
let input = "";
for await (const chunk of process.stdin) input += chunk;
writeFileSync("note.md", JSON.parse(input).title);
`);
  const configure = `
import pathlib, sys, yaml
root = pathlib.Path(sys.argv[1])
def update(name, apply):
    path = root / name
    data = yaml.safe_load(path.read_text())
    apply(data)
    path.write_text(yaml.safe_dump(data))
update("config.yaml", lambda data: data["dashboard"].update(enabled=True, port=0))
update("runners.yaml", lambda data: data["runners"]["local.python"].update(
    enabled=True, argv=["{tool:user-tools.save-note}"], isolation="none", network="unrestricted"))
update("tools.yaml", lambda data: data["tools"].update({
    "user-tools.python": {"executable": sys.argv[2]},
    "user-tools.save-note": {"executable": sys.argv[2], "script": "tools/save-note.mjs"}}))
def playbook(data):
    data["enabled"] = True
    data["actions"]["save"]["capabilities"].update(workspace="shared", network="unrestricted")
update("playbooks/knowledge.save.yaml", playbook)
update("subscribers.yaml", lambda data: data["subscribers"]["local-md"].update(enabled=True))
`;
  const pyBin = join(pxxBin, "..", "python");
  sh(pyBin, ["-c", configure, cfgDir, node]);
  const input = join(tmp, "capture.json");
  writeFileSync(input, JSON.stringify({
    schema_version: 1, source_id: "reader.custom", source_revision: 1,
    item_id: "fixture", revision: 1, observed_at: new Date().toISOString(),
    text: "Release review fixture", links: ["https://example.org/article"],
  }));
  const capture = JSON.parse(sh(pxxBin, ["capture", "--config-dir", cfgDir, "--file", input]));
  const submit = JSON.parse(sh(pxxBin, ["submit", "--config-dir", cfgDir,
    "--proposal", capture.proposals[0].proposal_id, "--idempotency-key", "browser-fixture-job"]));
  return submit.job.job_id;
}

async function main() {
  const jobId = createReviewJob();
  server = spawn(pxxBin, ["serve", "--config-dir", cfgDir],
    { cwd: ROOT, env, stdio: ["ignore", "pipe", "pipe"] });
  const serverLog = [];
  server.stdout.on("data", (d) => serverLog.push(String(d)));
  server.stderr.on("data", (d) => serverLog.push(String(d)));

  // Unpacked extension IDs are derived from the absolute path (SHA-256,
  // nibbles mapped to a-p). Computing it pre-launch lets us register the
  // native host before the browser starts (host dirs are read at startup).
  const { createHash } = await import("node:crypto");
  const digest = createHash("sha256").update(EXT).digest();
  extId = "";
  for (let i = 0; i < 16; i += 1) {
    extId += String.fromCharCode(97 + (digest[i] >> 4));
    extId += String.fromCharCode(97 + (digest[i] & 15));
  }
  const registration = JSON.parse(sh(pxxBin, ["install-host", "--config-dir", cfgDir,
    "--browser", "chromium", "--extension-id", extId]));
  const registered = registration.path;
  const profileHosts = join(profileDir, "NativeMessagingHosts");
  mkdirSync(profileHosts, { recursive: true });
  writeFileSync(join(profileHosts, "com.productive_x.host.json"),
    readFileSync(registered, "utf8"));

  context = await chromium.launchPersistentContext(profileDir, {
    headless: true,
    channel: "chromium",
    env,
    args: [
      `--disable-extensions-except=${EXT}`,
      `--load-extension=${EXT}`,
      "--no-first-run",
    ],
  });

  let [worker] = context.serviceWorkers();
  if (!worker) worker = await context.waitForEvent("serviceworker", { timeout: 15000 });
  const workerId = await worker.evaluate(() => chrome.runtime.id);
  if (workerId !== extId) throw new Error("unpacked extension ID mismatch");
  void sh(pxxBin, ["doctor", "--config-dir", cfgDir, "--json"]);

  const popup = await context.newPage();
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      await popup.goto(`chrome-extension://${extId}/popup.html`);
      break;
    } catch (err) {
      if (attempt === 2) throw err;
      await new Promise((r) => setTimeout(r, 1000));
    }
  }
  let status = "";
  for (let attempt = 0; attempt < 8; attempt += 1) {
    status = await popup.locator("#status").innerText();

    if (/daemon connected/.test(status)) break;
    await new Promise((r) => setTimeout(r, 2000));
    await popup.reload();
  }
  if (!/daemon connected/.test(status)) {
    const diagnostic = await worker.evaluate(async () => {
      const { pxx_status } = await chrome.storage.session.get("pxx_status");
      return pxx_status?.lastError || "no handshake";
    });
    throw new Error(`daemon never connected (${diagnostic}); ${serverLog.join("").slice(-1000)}`);
  }

  // Dashboard launch from the trusted popup must open a tab on the loopback
  // origin carrying a (single-use) handoff fragment, then bootstrap.
  const opening = context.waitForEvent("page", { timeout: 15000 }).catch(() => null);
  await popup.click("#dashboard-btn");
  const dash = await opening;
  if (!dash) throw new Error("dashboard tab did not open");
  await dash.waitForURL(/^http:\/\/127\.0\.0\.1:\d+\//, { timeout: 15000 });
  await dash.waitForSelector("#app", { timeout: 15000 });
  const duplicate = spawnSync(pxxBin, ["serve", "--config-dir", cfgDir],
    { cwd: ROOT, env, encoding: "utf8", timeout: 5000 });
  if (duplicate.status !== 1 || JSON.parse(duplicate.stdout).error.code !== "conflict") {
    throw new Error("a second daemon was allowed to take the live socket");
  }
  const approval = dash.getByRole("button", { name: "Approve" });
  await approval.click();
  await dash.waitForFunction(() =>
    document.querySelector("#app .badge")?.textContent === "completed",
    { timeout: 15000 });
  const persisted = JSON.parse(sh(pxxBin, ["jobs", "show", jobId, "--config-dir", cfgDir]));
  if (persisted.job.status !== "completed") throw new Error("wrong persisted Job status");
  console.log("browser-smoke: PASS (bridge, dashboard launch, approval and execution)");
}

try {
  await main();
} catch (err) {
  console.error("browser-smoke: bridge or dashboard check failed");
  if (err instanceof Error) console.error(err.message.split("#", 1)[0]);
  process.exitCode = 1;
} finally {
  if (context) await context.close().catch(() => {});
  if (server) server.kill("SIGINT");
  if (extId) {
    try { sh(pxxBin, ["uninstall-host", "--config-dir", cfgDir, "--browser", "chromium"]); } catch { /* best effort */ }
  }
  rmSync(tmp, { recursive: true, force: true });
}
