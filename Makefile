.PHONY: sync install-js contracts check test-fast test-contract test-security test-dom test-e2e release-gate

sync:
	uv sync --extra dev

install-js:
	npm install

contracts:
	uv run python scripts/gen_contracts.py

check:
	uv run python scripts/check_sizes.py
	uv run python scripts/check_imports.py

test-fast:
	uv run python scripts/gate.py fast

test-contract:
	uv run python scripts/gate.py contract

test-security:
	uv run python scripts/gate.py security

test-dom:
	uv run python scripts/gate.py dom

test-e2e:
	uv run python scripts/gate.py e2e

release-gate:
	uv run python scripts/release_gate.py
