# Productive-X

Local-first, event-driven **Information-to-Action** automation: a passive
browser sensor captures items, a rules-only engine proposes registered
actions, the user reviews a hash-bound execution plan, and a local daemon
executes the approved action with a durable SQLite audit trail.

- Architecture/invariants: [`AGENTS.md`](AGENTS.md) (read first)
- Operator guide: [`docs/OPERATIONS.md`](docs/OPERATIONS.md)
- Wire contracts (generated): [`contracts/v1/`](contracts/v1/)
- Examples (sources/playbooks/runners): [`examples/`](examples/)

## Quick start

```sh
uv sync --extra dev
npm install
uv run pxx init
uv run pxx doctor
uv run pxx serve          # foreground daemon, macOS/Linux
```

Then load `apps/extension` as an unpacked MV3 extension, register the
native host for its ID (`pxx install-host`), grant a site from the popup,
capture, and approve the resulting job in the dashboard or CLI.
See [`docs/OPERATIONS.md`](docs/OPERATIONS.md) for the full walkthrough.

## Verification

```sh
make check test-fast test-contract test-security test-dom test-e2e
make release-gate
```

Status: v0.1 phases 0–5 implemented (foreground daemon, rules-only,
dom.selectors + optional X sensor, Native Messaging over Unix IPC,
SQLite transactional outbox, process runner, Markdown delivery, local
dashboard). Windows/WSL, background services, model engines, and extra
agent/subscriber profiles are later milestones.
