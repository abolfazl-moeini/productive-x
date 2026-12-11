# Productive-X

Local-first, event-driven **Information-to-Action** automation: a passive
browser sensor captures items, a rules-only engine proposes registered
actions, the user reviews a hash-bound execution plan, and a local daemon
executes the approved action with a durable SQLite audit trail.

- Architecture/invariants: [`AGENTS.md`](AGENTS.md) (read first)
- Wire contracts (generated): [`contracts/v1/`](contracts/v1/)
- Examples (sources/playbooks/runners): [`examples/`](examples/)

## Install (development checkout)

```sh
uv sync --extra dev
npm ci
uv run pxx --version
```

Python ≥3.11 is managed by uv (`uv.lock`); Node ≥18 for tests/extension tooling.

## First run

```sh
uv run pxx init                      # private config/data dirs, defaults disabled
uv run pxx doctor                    # config, sqlite, profiles, registration, handshake
uv run pxx serve                     # foreground daemon (Ctrl-C to stop)
```

`pxx init` is idempotent: a second run preserves your edits. It creates
`config.yaml`, `runners.yaml`, `subscribers.yaml`, `tools.yaml` (0600) and
empty `playbooks/`, `sources/`, `tools/` directories under the OS config
dir (override with `--config-dir`). Nothing sample is enabled automatically.

## Browser extension + native host

1. Start the daemon (`pxx serve`).
2. In Chrome/Chromium: `chrome://extensions` → enable Developer Mode →
   **Load unpacked** → select `apps/extension`.
3. Copy the extension ID from the extensions page, then register the host
   for exactly that ID (current user only):

   ```sh
   uv run pxx install-host --dry-run --browser chrome --extension-id <32-char-id>
   uv run pxx install-host --browser chrome --extension-id <32-char-id>
   uv run pxx uninstall-host --browser chrome   # removes only our entry
   ```

   Use `--browser chromium` for Chromium/Brave-style builds with a separate
   host directory.
4. Click the Productive-X toolbar icon: pick a source, **Grant site access**
   (exact origin pattern, only for the configured site), then
   **Capture this page**. Captures go to the daemon as proposals; use
   **Create job** in the popup to submit, then approve in the dashboard or CLI.
   After a capture, an inert **Send to Productive-X** chip is left on each
   captured item in the page; clicking one sends just that item back for a
   fresh proposal (the service worker re-authorizes origin, path scope and
   profile revision, and the daemon re-validates the item). Chips never open
   the dashboard or submit work by themselves.

The optional built-in X sensor (`x.builtin`, disabled by default in
`config.yaml` under `sources.x`) derives stable IDs from permalinks and
keeps nested quote/repost content separate. To enable it, set
`enabled: true` there and restart the daemon.

## Custom source without rebuilding

```sh
uv run pxx examples sources reader.example --config-dir <your-config-dir>
# edit sources/reader.example.yaml: set enabled: true, origins, path_prefixes
```

Paste the configured YAML into the popup’s **Import source profile** field.
The popup uses this copy to display the source and request access. The
extension checks the exact origin and path scope before capture.

## Vertical slice (CLI equivalent of the browser flow)

```sh
uv run pxx examples playbooks knowledge.save
# review playbooks/knowledge.save.yaml in your config dir, set enabled: true
# for a script you trust, set isolation: none and network: unrestricted on
# the local.python runner, and workspace: shared and network: unrestricted
# on the Playbook action. Enable the runner and local-md subscriber, then restart.

uv run pxx capture --file item.json        # SourceItem JSON (or a list)
uv run pxx submit --proposal <proposal_id> --idempotency-key <16-128 chars>
uv run pxx jobs list
uv run pxx jobs approve <job_id>
uv run pxx jobs run-once                   # or let `pxx serve` claim it
uv run pxx jobs show <job_id>
```

Submitting the same `(principal, idempotency_key)` with the same proposal
and input returns the original Job, even after the proposal expires. A
different request with that key returns `conflict`. Markdown output
lands in `<data-dir>/exports/<job_id>.md`; the fixture runner also writes
`note.md` in its configured working directory.

## Dashboard

```sh
uv run pxx dashboard enable   # sets dashboard.enabled; restart pxx serve
uv run pxx serve
uv run pxx dashboard open [--job-id <id>] [--print-url]
```

The dashboard binds to `127.0.0.1` only (config `dashboard.port`, `0` =
ephemeral). Opening goes through the daemon’s single-use 30-second handoff;
no caller-supplied URL is ever accepted. Job approval stays a separate,
hash-bound operation (`POST /api/jobs/<id>/approve` with the reviewed
`plan_hash` and CSRF token).

## Configuration reference

All files live in the user config dir and are strict-schema validated
(unknown keys, duplicate YAML keys, unsupported tags/aliases rejected):

- `config.yaml` — browser family/extension ID, sources, decision engine
  (`rules-only` default, or opt-in `jev-mlx`: install with
  `uv sync --extra jev`, set `decision.engine: jev-mlx`; the Jev-Style
  0.8B v3 8-bit MLX model loads lazily on first use — see
  `docs/JEV_REAL_TEST.md` for live-test results), `gpu: 1`, foreground
  service, dashboard toggle/port, principal.
- `runners.yaml` — declarative runner profiles (disabled by default):
  the `process` adapter plus the phase-6 `asf` profile (`local.asf`,
  adapter `asf`, argv `build --detach`). The ASF profile enqueues into a
  dedicated ASF state dir (`<data-dir>/asf/local.asf/`: own `HOME`,
  `ASF_CONFIG`, `ASF_WORKSPACES_DIR`) with a fresh per-job scratch git
  workspace (no remotes, no SSH agent inherited) and polls `asf status`;
  enqueue is not completion — run a dedicated `asf daemon` against that
  same state dir (`ASF_CONFIG=<data-dir>/asf/local.asf/config.yaml
  ASF_WORKSPACES_DIR=<data-dir>/asf/local.asf/workspaces asf daemon`).
  It is a scratch workspace, not an OS sandbox (`sandbox: false` in its
  capability report). Executables/workspaces resolve through named tool
  refs in `tools.yaml`; `{tool:<name>}` argv tokens bind one validated path.
- `subscribers.yaml` — `markdown_export` and `desktop_notify` (both
  disabled by default). Webhook/Telegram/shell subscribers are post-v0.1.
- `playbooks/*.yaml`, `sources/*.yaml` — user-imported, enabled explicitly.

Secrets are references only (`keyring:...` / `env:NAME`); values are
resolved at execution time and never stored in SQLite, argv, or logs.

## Verification

```sh
make check          # size budgets + import-boundary/domain-vocab checks
make test-fast      # layer 1: pure logic, fake clocks
make test-contract  # layer 2: schemas, sqlite/outbox, framing, dashboard API
make test-security  # layer 2: URL/SSRF, approval TOCTOU, subprocess, handoff
make test-dom       # vitest/jsdom: extension capture, X sensor, dashboard rendering
make test-e2e       # CLI vertical slice (real subprocess runner + DB restart)
npx playwright-core install chromium
PXX_E2E_BROWSER=1 make test-e2e   # real Chromium bridge and dashboard approval
make release-gate   # all layers, clean wheel install and installed browser smoke
```

`make test-e2e` with `PXX_E2E_BROWSER=1` launches Playwright Chromium
headless with temporary browser and OS user directories. It verifies the
Native Host bridge and exercises dashboard launch, approval and execution.
The browser smoke starts with a CLI-seeded fixture Job. Site capture and
permission flows also have separate unit and DOM checks.

## Platform / limitation notes (v0.1)

- The clean-install release gate passed on macOS using Playwright Chromium.
  The Linux CI lane has the same expected checks. Verify it independently
  before reporting Linux release coverage.
- Windows and WSL: interfaces are portable; registration/transport return
  `unsupported_platform` (later milestone).
- The process adapter does not implement OS sandboxing. It rejects actions
  that require filesystem or network isolation. For an explicitly trusted
  script, both the Runner and action must opt into unrestricted execution,
  as shown above. The workspace setting alone does not confine a process.
- Foreground mode only; launchd/systemd user services are later work.
- Desktop notifications are plain status only in v0.1 (no action callbacks
  on supported backends); `desktop_notify` reports
  `action_callback: false` honestly.
- Optional model engines (Ollama/OpenAI-compatible/etc.), ASF agent
  profiles, and the Lydian QA lane are post-v0.1 (phases 6–7); the
  `rules-only` baseline works with none of them installed.
- The extension popup/import flows are minimal: no visual selector editor.
