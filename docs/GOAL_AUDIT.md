# Goal audit — plan vs. implementation vs. original objective

Audit date basis: plan `/Users/moeini/.gemini/antigravity/brain/98701211-…/productive_x_plan.md`,
repository `AGENTS.md` / `README.md` (v0.1 scope), and the original Persian objective
(X/Twitter monitoring on Chrome → smart suggested action on a tweet → one click runs
automation: script / AI IDE prompt (`agy`) / bash / macOS Automator → tasks page +
notification on completion, with a non-hardcoded event/runner architecture, ASF as a
reference project).

## Verdict

1. **The v0.1 plan (phases 0–5 + phase 8 first tranche) is implemented and its gates
   pass on macOS.** Linux lanes run in CI for fast/contract/security/dom/e2e+browser;
   the clean-install release gate was added to the Linux CI job in this audit and is
   **pending its first GitHub run** — Linux release coverage is therefore not yet
   proven (same honesty rule as README).
2. **The original objective is NOT 100% met — by the plan's own design.** The plan
   explicitly defers the objective's centerpieces to post-v0.1 phases 6–7:
   Jev-class decision models, `agy`/ASF agent runners, specialized bash/Shortcuts
   runner profiles, webhook/Telegram subscribers, continuous (unattended) sensing,
   and Windows/WSL. Claiming 100% against the original objective would be false.
3. Two in-scope evidence gaps found by this audit were fixed:
   - `test_f8_contract_db_backup_restore_and_reopen`: closed-DB backup copy +
     restore reopen + idempotent schema reopen now have a contract test.
   - CI: `make release-gate` now runs on the Linux matrix job (previously Linux
     never ran the clean-install gate).
   - `examples/subscribers.yaml`: the post-v0.1 `webhook` example is now labelled
     as not-yet-implemented (it fails closed as `config_error` dead-letter).

## Objective mapping (original Persian goal → status)

| Objective item | Status | Evidence |
| --- | --- | --- |
| Monitor X timeline while scrolling; Jev-like model checks content every second against user interests | ❌ Deferred (phase 7) | Only `rules-only` engine exists: `core/profiles.py` `DecisionConfig.engine: Literal["rules-only"]`, entry point `rules-only` in `pyproject.toml`. No continuous scroll observation (`capture: Literal["manual"]`); popup manual capture only. |
| Smart option appears on the tweet suggesting action(s) | ⚠️ Partial (wired, not ambient) | After a manual popup capture, one inert Shadow-DOM **Send to Productive-X** chip is injected per captured item (`injectChipsInPage` in `apps/extension/capture.js`). Clicking a chip sends only that item; the service worker re-authorizes sender/tab/frame, exact origin+path scope and active profile revision (`chipCaptureProfile` in `apps/extension/profile.js`), then the daemon re-validates before deciding — content senders can never mint a dashboard handoff or submit work. Proven by DOM tests (22 passed) and a real-Chromium browser-smoke scenario (fixture HTTPS site + popup profile import → capture → chip click → fresh proposal). Still missing vs. the original vision: chips appear only *after* the user captures from the popup (no ambient/per-second scroll sensing, phase-7 territory), and X Light/Dim/Dark theme rendering remains unverified. |
| Click → automation runs in background (script loaded) | ✅ (v0.1 form) | `ProcessRunner` (typed argv, `shell=False`, env allowlist, stdin JSON, bounded output, timeout/kill process group) runs user-configured trusted scripts after hash-bound approval from dashboard/CLI. Fixture: `examples/tools/save_note.py`. |
| `agy` prompt submit / ASF delegation | ⚠️ ASF profile landed (bounded) | `AsfRunner` (`adapters/asf_runner.py`) behind `RunnerPort`: dedicated ASF state dir, fresh scratch git workspace (no remotes), env allowlist excluding SSH agent/unrelated secrets, `build --detach` enqueue → `status` poll → `stop` cancel, external-ID persisted for recover, uncertain enqueue → `unknown` (never auto-retried). Verified against a fake CLI mirroring the real asf-v6 surface (`build --detach`/`status` report/`stop`) + composition refusal tests (6 tests). Honest limits: no live ASF daemon run in gates, `sandbox: false` (scratch ≠ OS sandbox), daemon must be run by the user against the profile state dir. A dedicated `agy`-named profile is still not shipped — ASF is the phase-6 agent profile. |
| …sometimes a bash script, sometimes a macOS Automator app | ❌ Deferred (phase 6) | No `bash`/`shortcuts`/Automator runner profile. A generic process profile can execute a user-configured script/binary, but there is no shipped Automator/Shortcuts adapter and no isolation enforcement (runner rejects isolation it cannot enforce). |
| Real scenario: OCR-model tweet → one click downloads/installs/benchmarks/compares | ⚠️ Template only | `examples/playbooks/ocr.evaluation.yaml` exists (disabled, `isolated`/`none` capabilities the process runner rejects until the user opts into shared/unrestricted). No OCR download/benchmark/compare script ships; the only fixture tool is `save_note.py`. The scenario is *possible* with a user-written trusted script + `knowledge.save`-style wiring, not delivered turnkey. |
| Tasks page shows what happened after completion | ✅ | Dashboard (`apps/dashboard/app.js`): job list/detail, status badges, approve/cancel, SSE live updates, inert-text rendering; CLI `pxx jobs list/show`. Persisted in SQLite across restart (vertical-slice e2e). |
| Notify me when done; notification not hardcoded (any event → any subscriber) | ✅ (baseline) / ❌ (extras) | Transactional outbox + leased dispatch (`core/dispatch.py`): subscriber failure never mutates the Job; deliveries pinned to captured subscriber revision. Shipped subscribers: `markdown_export`, `desktop_notify` (plain status, `action_callback: false` honestly). `webhook`/`telegram`/`shell_hook` are phase 6. |
| Architecture open to any agent (`agy` is just one) | ✅ design / ❌ profiles | Ports are adapter-agnostic (`RunnerPort`, `SubscriberPort`, `DecisionEnginePort`, ≤7 methods); entry-point discovery is metadata-only and never imports unenabled plugins (`adapters/registries.py`). But only the v0.1 adapters are implemented. |
| ASF (`/Users/moeini/Dev/asf-v6`) as reference | 📋 Designed, not implemented | Plan §6: versioned external CLI profile, isolated daemon, no-remotes/no-SSH-agent policy, external-ID polling. Zero ASF code in this repo. |

## Plan phase matrix

| Phase | State | Evidence / notes |
| --- | --- | --- |
| 0 — workspace | ✅ | uv/Python≥3.11 + Node tooling, `make check` (sizes ≤300L, functions ≤40, import boundary, zero domain vocab in core), `F0-fast` fake directories without personal paths. |
| 1 — contracts/config | ✅ | Pydantic-v2 strict models, JSON Schema + `types.ts` generated (`make contracts`, drift-checked in CI and locally: current). Strict YAML (duplicate keys/tags/aliases rejected), idempotent `pxx init`, rules matcher with tie-break/abstention, two sources sharing item IDs. Redirect/SSRF fetching: no external fetching in v0.1, URL guard is unit/security-tested (https-only, IDNA, no userinfo/private IPs). |
| 2 — multi-site sensor | ✅ manual / ⚠️ partials | Optional `x.builtin` (stable permalink IDs, nested quote separation) + declarative `dom.selectors` YAML for a second site without rebuild; exact-origin + segment-aware path enforced at runtime; popup picker/grant/manual capture; offline browsing continues, reconnect does not resubmit. In-page chips are now injected after popup capture and sender-authorized (DOM + real-Chromium smoke proven; see objective table). Partials: chips are not ambient (appear only after capture), X themes unverified; unattended capture deferred by design. |
| 3 — browser↔daemon (macOS/Linux) | ✅ macOS local + Linux CI | Unix-socket IPC with peer-credential check, length-prefixed framing (split frames, 256 KiB cap), Native Host registration/unregistration (owned entry only), handshake, bounded-backoff reconnect + jitter, alarms wake-up. Browser bridge smoke passes on macOS locally and in the Linux CI lane (not run in this audit's environment beyond macOS). Windows/WSL return `unsupported_platform` per plan. |
| 4 — vertical slice (CLI) | ✅ | SQLite (FK ON, WAL, busy_timeout, `user_version=1`), BEGIN IMMEDIATE CAS, approvals single-use/expiring/hash-bound, claim lease + TOCTOU revalidation incl. executable/artifact digests (`_is_current_plan`), transactional outbox, restart reconciliation (expired claim → `needs_review`, no auto-rerun), subscriber-failure isolation. `F4-e2e` CLI slice passes. |
| 5 — dashboard + launch | ✅ | Loopback dashboard, exact Host/Origin, CSRF, HttpOnly SameSite=Strict, CSP, `textContent`-only rendering, SSE with `resync_required`, single-use 30 s handoff (extension popup or CLI only; content scripts cannot mint), approval separate and hash-bound (`plan_hash` required from dashboard). Notification-action callback: honestly `false` in v0.1 (no OS backend smoke claimed). |
| 6 — optional runners/subscribers | ⚠️ Partial | ASF runner profile implemented (above) with entry-point discovery, composition refusals (non-sandbox ASF profile refused), scratch isolation and recover/cancel. Still missing: dedicated `agy`/`bash`/`shortcuts` runner profiles, `webhook`/`telegram`/`shell_hook` subscribers, and any live-daemon evidence. |
| 7 — optional decision engines | ⚠️ Partial (Jev landed, live-tested) | `JevEngine` (`adapters/jev_engine.py`) behind `DecisionEnginePort`: lazy-loaded Jev-Style 0.8B v3 **8-bit MLX** (opt-in extra `uv sync --extra jev`, `decision.engine: jev-mlx`), candidate-only output with threshold abstention, typed per-item errors, unload drops the model. Live-tested on the real X timeline via Apple Events JS (39 tweets, 4 interest scenarios defined beforehand): Jev 26/39 (67%) vs rules-only 34/39 (87%); see `docs/JEV_REAL_TEST.md`. Weak on Persian and ad-like posts. Hosted remote variant also implemented (`jev-remote`: `POST /v1/systemone`, Bearer key from env, HTTPS URL-guard enforced, fake-transport tests; live endpoint returned Cloudflare 530 at audit time and needs the user's own Console API key). No Ollama/OpenAI-compatible/typesafe engines yet. |
| 8 first tranche — v0.1 release | ✅ macOS / ⏳ Linux | Release gate (all layers + fresh wheel + clean-venv install + installed-extension browser approval, digest parity) passes on macOS. Backup/restore/reopen now contract-tested. Linux: CI now includes `make release-gate` (this audit) but the GitHub run has not happened yet from this environment — do not report Linux release coverage until it is green. |
| 8 later tranche — Windows/WSL/services | ❌ Deferred by plan | Interfaces portable; registration/transport return `unsupported_platform`; foreground only (no launchd/systemd). |

## Acceptance journey (plan §1) check

Install + matching Native Host in a fresh profile ✅ (release gate) → X kept disabled ✅ →
second-site YAML profile without rebuild ✅ (reader.example + popup import) → grant host ✅ →
capture ✅ → rules-based proposal ✅ → review ✅ → approve ✅ → fixture action runs ✅ →
durable result + Markdown output ✅ (export subscriber) → denial/reconnect/revoked-permission:
reconnect ✅ (backoff/jitter/alarms + port-disconnect tests), revocation/stale-revision ✅
(unit/DOM: runtime origin/path re-check, revision rejection `test_r1_*`), explicit denial
flow ⚠️ covered only at unit level, and "both operating systems" ⏳ pending the Linux CI
release-gate run. Daemon-side source on the same contract ✅ (`DomSelectorsSource.normalize`).

## Verification evidence (this audit, macOS)

```
make check            -> sizes: 0 violation(s); imports: 0 violation(s)
make test-fast        -> 15 passed, gate missing=[]
make test-contract    -> 22 passed (incl. F6 ASF resolution/entry-point), gate missing=[]
make test-security    -> 14 passed, gate missing=[]
make test-dom         -> 22 passed, gate missing=[F2-dom]
make test-e2e         -> CLI slice 1 passed
PXX_E2E_BROWSER=1 make test-e2e -> browser-smoke PASS incl. chip scenario
  (in-page chip decided a fresh proposal), bridge, dashboard launch, approval and execution
make release-gate     -> PASS (clean wheel install + installed browser approval; digest parity)
contracts             -> gen_contracts.py + git diff --exit-code contracts/ : CURRENT (no drift)
```

Gates fail closed on zero tests, skips, or missing required scenario IDs
(`scripts/gate.py` REQUIRED map), so the green runs above are not empty-suite passes.

## What "100% of the original objective" still requires

1. **Phase 6**: `agy`/ASF agent-runner profile (isolated scratch workspace, no real
   `.git`/remotes/SSH agent, external-ID poll/reconcile), specialized `bash` and
   macOS Shortcuts/Automator profiles, `webhook`/`telegram`/`shell_hook` subscribers.
2. **Phase 7**: a Jev-class decision engine behind `DecisionEnginePort`
   (candidate-only output, abstain/error, `gpu=1` + monotonic `idle_unload_ttl`,
   unload-before-warm), keeping rules-only as the no-provider baseline.
3. **Continuous sensing**: chips currently appear after a popup capture; ambient
   per-article chips while scrolling (registered content script with the same
   sender authorization added here), X theme verification, and per-second
   timeline evaluation remain post-v0.1 by plan.
4. **Turnkey OCR scenario**: ship/test a benchmark fixture script (download, install,
   compare) instead of only a playbook template + `save_note.py`.
5. **Linux proof**: first green `make release-gate` run on the Linux CI job added by
   this audit.

Until 1–5 land, the honest statement is: **v0.1 plan ≈ done and gated; original
objective partially delivered (manual-capture, rules-only, script-runner, tasks page,
notifications) with its headline automation/model features explicitly deferred.**
