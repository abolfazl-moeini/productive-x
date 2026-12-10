# AGENTS.md — Productive-X

Productive-X is a local-first, event-driven **Information-to-Action** automation system.
Every agent working in this repository MUST read and follow this document before modifying any file. The [README](README.md) owns setup, configuration, and operator instructions.

## v0.1 Scope

Target macOS and Linux with a foreground daemon and Unix-socket IPC. Keep the baseline local and rules-only. The built-in X sensor is optional. Users can add a separate site through a YAML `dom.selectors` profile without rebuilding the extension. Windows/WSL, background services, visual source editing, agent runners and model providers are later milestones. Treat platform coverage as verified only after its gates pass.

---

## 1. Core Architectural Invariants

1. **Hexagonal Dependency Direction (`core -> ports <- adapters`):**
   - `packages/pxx/src/pxx/core/` owns domain logic, contracts, policy, state machine, and orchestration.
   - `packages/pxx/src/pxx/ports/` defines typed `Protocol` interfaces (`<= 7` methods each).
   - `packages/pxx/src/pxx/adapters/` implements site sensors, decision engines, runners, subscribers, storage, IPC, and OS integration.
   - `core` and `ports` MUST NEVER import Chrome/Extension APIs, FastAPI, SQLite drivers, subprocess modules, vendor SDKs, or OS-specific libraries. Enforce this with an AST/import boundary check in CI.
2. **Zero Domain Vocabulary in Core:**
   - Core code and contracts MUST remain 100% domain-agnostic (e.g., never hardcode site names like `x`/`twitter` or sample playbook domains like `ocr`, `paper`, or `repo` inside `packages/pxx/src/pxx/core/` or `ports/`).
   - Sample playbooks and site configs belong strictly under `examples/` and test fixtures.
3. **Zero Hardcoding & Cross-Platform Portability:**
   - NEVER hardcode personal filesystem paths, usernames, OS-specific commands, or optional tools in core or defaults.
   - Resolve config/data/cache/log directories via `platformdirs` and runtime IPC via `OSPlatformAdapter`.
   - Default configuration MUST work out of the box with `rules-only` decision matching, `foreground` execution, and zero cloud accounts or external agent CLIs required.
   - External tools (AI CLIs, local LLM servers, OS automation utilities, multi-agent routers, or QA harnesses) are strictly optional adapters/profiles explicitly enabled by the user.
4. **Browser as Sensor, Daemon as Executor:**
   - The Chrome MV3 extension captures observations, submits proposals, and opens the local dashboard. The dashboard or CLI approves the Job. The extension NEVER executes commands or evaluates untrusted scripts.
   - All privileged browser-to-daemon communication crosses a single trust boundary: **Chrome Native Messaging** (`runtime.connectNative` -> thin framing host -> local OS IPC).

---

## 2. Code Quality & Size Budgets

- **Small, Single-Purpose Units:**
  - Hand-written source files: `<= 300` lines.
  - Functions/methods: `<= 40` lines (use shallow nesting and early returns).
  - `Protocol` interfaces: `<= 7` methods.
  - Generated schema/type artifacts MUST live in a dedicated generated directory excluded from manual edits.
- **No Duplication:** Canonicalization (URL, JSON, timestamps) and secret redaction each have ONE authoritative module.
- **Contracts as Single Source of Truth:**
  - Define wire and config models in Pydantic v2 (`strict=True`, `extra="forbid"`).
  - Export JSON Schema (Draft 2020-12) to `contracts/v1/` and derive TypeScript types from the same schema; Regenerate with `make contracts` and commit the resulting schema and type changes. CI MUST fail on schema drift.
- **Errors as Values at Boundaries:**
  - Process, IO, IPC, plugin, and network boundaries return typed `Result[T, Error]` (or `TurnResult`), never silently swallowed exceptions or raw stack traces.

---

## 3. Security & Trust Boundaries (Non-Negotiable)

Treat page content, extracted URLs, model responses, dashboard inputs, external tool outputs, and subscriber payloads as **untrusted data**.

1. **Model Output Is Data, Never Authority:**
   - Decision engines may ONLY select pre-registered `(playbook_id, action_id)` pairs or return `abstain` / `error`.
   - Models MUST NEVER emit shell commands, executable paths, runner names, flags, or permissions.
2. **Approval Integrity (Anti-TOCTOU):**
   - Job execution plans (`ExecutionPlan`) are canonicalized (RFC 8785) and hashed (`SHA-256 plan_hash`).
   - Approvals are single-use, expiring, and bound to `(principal_id, job_id, plan_hash)`. Any change to inputs, runner, workspace, policy, or secret version invalidates prior approval. Dashboard approval MUST supply the hash shown for review. Recheck the plan and its executable and configured artifact digests before launch.
3. **Subprocess & Shell Safety:**
   - Always execute via typed `argv` arrays with `shell=False`.
   - NEVER pass untrusted text into `bash -c`, `python -c`, `eval`, or interpolated `osascript` strings (pass data via `stdin` JSON, private read-only files, or `on run argv`).
   - Use an explicit `env` allowlist. Bound stdout and stderr during capture and suppress child output when a Job receives secrets.
   - The built-in process runner has no OS sandbox. Reject filesystem or network isolation requirements it cannot enforce. Trusted local scripts require an explicit unrestricted setting on both the Runner and the action. A working directory alone provides no containment.
4. **URL & SSRF Hardening:**
   - Route all outbound fetches through one canonical URL guard: `https` only, strict IDNA/punycode hostname allowlist, no `userinfo`, no private/loopback/link-local IP ranges, IP pinning with preserved TLS SNI, bounded redirects with per-hop validation, and environment proxies disabled.
5. **SQLite & Transactional Outbox:**
   - Enable `PRAGMA foreign_keys = ON` and `PRAGMA journal_mode = WAL` on every connection.
   - Job state mutations (`BEGIN IMMEDIATE` with compare-and-set on `version`), `events` insertion, and `outbox` rows for active `subscriber_versions` MUST commit in a single transaction. Never perform external IO inside a DB transaction.
   - Subscriber failures (`retry` / `dead`) MUST NEVER fail or mutate the parent `Job`. Delivery uses the captured subscriber revision. Disablement or revision replacement must never reroute queued deliveries.
   - An identical submission retry returns the original Job even if the proposal expired. Move an expired or uncertain attempt to `needs_review` and do not rerun it automatically.
6. **Extension & Dashboard Least Privilege:**
   - MV3 `manifest.json` MUST NEVER include `<all_urls>`, `debugger`, or mandatory host permissions (`storage`, `nativeMessaging`, `alarms` only; optional `scripting` + `optional_host_permissions` granted per-origin on explicit user action).
   - Dashboard HTTP/SSE binds strictly to loopback with exact `Host` validation, disabled CORS, strict CSP, `HttpOnly; SameSite=Strict` cookies, CSRF verification, and `textContent`-only DOM rendering.
   - Only the trusted extension popup may request `dashboard.open` from the browser. It uses Native Messaging and a short-lived single-use handoff. Approval is a separate user action.
7. **Secret Hygiene:**
   - Secrets use `keyring:` references or named env references resolved only at adapter execution. Never persist or log secrets in SQLite, `argv`, URLs, logs, exports, or crash artifacts. Dashboard handoff credentials are transient and must stay out of logs and reports.

---

## 4. Strict TDD & Four-Layer Verification

Every behavior change follows **RED -> GREEN -> REFACTOR**:
1. Write failing behavior test(s) with scenario IDs first (`test(scope): ...`) and verify they fail for the expected reason.
2. Write the minimal code to make them pass (`feat(scope): ...`).
3. Refactor cleanly while keeping all suites green.
4. Never skip assertions, weaken contracts, or falsify passes.

### Verification Layers

| Layer | Command / Suite | Scope & Rules |
| --- | --- | --- |
| **1. Fast Unit** | `test:fast` | Pure domain logic with fakes & fake clocks. Zero network, zero real subprocesses, zero real DB, no files outside `tmp_path`. |
| **2. Contract, Security & DOM** | `test:contract`, `test:security`, `test:dom` | JSON Schema parity, SQLite outbox atomicity, Native Messaging framing, Runner/Subscriber ports; SSRF/URL/TOCTOU/injection/XSS regression suite; `vitest` + `jsdom` on sanitized DOM snapshots. |
| **3. End-to-End** | `make test-e2e` and `PXX_E2E_BROWSER=1 make test-e2e` | The base test exercises the CLI Job lifecycle. The browser gate uses real Chromium, an isolated profile and a CLI-seeded fixture to verify Native Messaging, dashboard review and execution. Keep live accounts and timelines out of tests. |
| **4. Release Gate** | `make release-gate` | Build one fresh wheel, install it in a clean environment, and test its bundled extension in real Chromium. Require digest parity and all required scenarios. Zero collected tests, missing scenarios, skips and inconclusive results fail the relevant gate. |

---

## 5. External Tool & Optional Adapter Rules

- **Plugin Discovery (`entry_points`):** Discover metadata from `pxx.sources`, `pxx.decision_engines`, `pxx.runners`, and `pxx.subscribers`, but NEVER import a plugin unless it is explicitly enabled in user config.
- **Autonomous Agent Runners (e.g., `agy`, `claude`, `codex`, `asf`):**
  - Configure declaratively in user `runners.yaml` with `enabled: false` by default.
  - Any agent profile that can run git/write commands MUST run in an isolated scratch workspace without the user's real `.git`, `remote` origins, SSH agent sockets, or push credentials.
- **Optional E2E QA Harnesses (e.g., `lydian`):**
  - Invoke strictly via packaged/versioned CLI in an optional QA lane; NEVER import local source paths or bundle test-recorder `debugger` permissions into the production extension.
- **Local Model Resource Governance:**
  - Enforce `concurrency.gpu = 1` and monotonic `idle_unload_ttl` for managed local models; verify prior model unload before warming another.
