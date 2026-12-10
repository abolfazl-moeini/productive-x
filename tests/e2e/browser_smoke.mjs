// F3-bridge-smoke + F5-e2e (subset): real Chrome, installed extension,
// native host registration, daemon hello and dashboard handoff launch.
// Opt-in: PXX_E2E_BROWSER=1 node tests/e2e/browser_smoke.mjs
import { chromium } from "playwright-core";
import { execFileSync, spawn } from "node:child_process";
import { mkdtempSync, rmSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const ROOT = resolve(new URL("../..", import.meta.url).pathname);
const EXT = join(ROOT, "apps/extension");
const pxxBin = existsSync(join(ROOT, ".venv/bin/pxx"))
  ? join(ROOT, ".venv/bin/pxx") : null;

function fail(message, code = 1) {
  console.error(`browser-smoke: ${message}`);
  process.exit(code);
}

if (!pxxBin) fail(".venv/bin/pxx not found; run uv sync first", 2);
if (!existsSync(chromium.executablePath())) {
  fail(`playwright chromium not installed (${chromium.executablePath()}); `
    + "run: npx playwright install chromium", 2);
}

const tmp = mkdtempSync(join(tmpdir(), "pxx-e2e-"));
const profileDir = join(tmp, "profile");
const cfgDir = join(tmp, "cfg");
let server = null;
let context = null;
let extId = null;

function sh(cmd, args, opts = {}) {
  return execFileSync(cmd, args, { encoding: "utf8", cwd: ROOT, ...opts });
}

async function main() {
  sh(pxxBin, ["init", "--config-dir", cfgDir, "--non-interactive"]);
  // enable dashboard on an ephemeral port for the handoff check
  sh(pxxBin, ["dashboard", "enable", "--config-dir", cfgDir]);
  const pyBin = join(ROOT, ".venv/bin/python");
  sh(pyBin, ["-c",
    "import sys,yaml,pathlib; p=pathlib.Path(sys.argv[1]); d=yaml.safe_load(p.read_text()); d['dashboard']['port']=0; p.write_text(yaml.safe_dump(d,sort_keys=False))",
    join(cfgDir, "config.yaml")]);
  server = spawn(pxxBin, ["serve", "--config-dir", cfgDir],
    { cwd: ROOT, stdio: ["ignore", "pipe", "pipe"] });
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
  sh(pxxBin, ["install-host", "--config-dir", cfgDir, "--browser", "chromium",
              "--extension-id", extId]);
  // With --user-data-dir, Chromium resolves native hosts relative to the
  // profile dir; mirror the registration there for the smoke. Real Chrome
  // with a default profile uses the Library location written above.
  const registered = join(process.env.HOME,
    "Library/Application Support/Chromium/NativeMessagingHosts/com.productive_x.host.json");
  const profileHosts = join(profileDir, "NativeMessagingHosts");
  mkdirSync(profileHosts, { recursive: true });
  writeFileSync(join(profileHosts, "com.productive_x.host.json"),
    readFileSync(registered, "utf8"));

  context = await chromium.launchPersistentContext(profileDir, {
    headless: false,
    args: [
      `--disable-extensions-except=${EXT}`,
      `--load-extension=${EXT}`,
      "--no-first-run",
    ],
  });

  let [worker] = context.serviceWorkers();
  if (!worker) worker = await context.waitForEvent("serviceworker", { timeout: 15000 });
  const workerId = await worker.evaluate(() => chrome.runtime.id);
  if (workerId !== extId) fail(`extension id mismatch: ${workerId} != ${extId}`);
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
    console.log(`browser-smoke: popup status: ${status}`);
    if (/daemon connected/.test(status)) break;
    await new Promise((r) => setTimeout(r, 2000));
    await popup.reload();
  }
  if (!/daemon connected/.test(status)) fail(`daemon never connected: ${status}`);

  // Dashboard launch from the trusted popup must open a tab on the loopback
  // origin carrying a (single-use) handoff fragment, then bootstrap.
  const opening = context.waitForEvent("page", { timeout: 15000 }).catch(() => null);
  await popup.click("#dashboard-btn");
  const dash = await opening;
  if (!dash) {
    const msg = await popup.locator("#message").innerText().catch(() => "");
    fail(`dashboard tab did not open; popup message: ${msg}`);
  }
  const url = dash.url();
  console.log(`browser-smoke: dashboard url origin ok: ${/^http:\/\/127\.0\.0\.1:\d+\//.test(url)}`);
  if (!/^http:\/\/127\.0\.0\.1:\d+\//.test(url)) fail(`bad dashboard url: ${url}`);
  await dash.waitForSelector("#app", { timeout: 15000 });
  await dash.waitForFunction(
    () => document.querySelector("#app")?.textContent?.includes("No jobs yet"),
    { timeout: 15000 });
  console.log("browser-smoke: PASS (bridge + dashboard handoff + bootstrap)");
}

try {
  await main();
} catch (err) {
  fail(err instanceof Error ? err.message : String(err));
} finally {
  if (context) await context.close().catch(() => {});
  if (server) server.kill("SIGINT");
  if (extId) {
    try { sh(pxxBin, ["uninstall-host", "--config-dir", cfgDir, "--browser", "chromium"]); } catch { /* best effort */ }
  }
  rmSync(tmp, { recursive: true, force: true });
}
process.exit(0);
