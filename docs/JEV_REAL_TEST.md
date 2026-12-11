# Jev live test — real timeline, real model (2026-12-11)

Model: `chaoliangUNSW/Jev-Style-0.8B-Decision-v3-MLX`, `precision="8bit"`
(0.80 GB, Apache-2.0), loaded locally via the official `jev-style[mlx]`
package (Apple M4). First load (with download) 138 s; cached loads 1.6–9 s;
decide latency ≈ 0.5 s/item in batch (≈1.4 s on the cold card example).

Sanity check from the model card works verbatim:
`"I was charged twice..."` → billing 0.891 vs technical 0.045, sales 0.179.

## Method (no test-set leakage)

1. Opened X in the user's real Chrome (logged-in profile) via Apple Events
   JavaScript (`Allow JavaScript from Apple Events` is enabled), scrolled
   the Home timeline, and extracted visible articles (own-article
   permalink id + innerText) with the same semantics as the extension's
   X sensor. No extension was needed for reading; no posts were liked,
   replied to, or otherwise acted on.
2. Defined four interest scenarios **before** running the model on any
   tweet, from the original objective interests:
   - `ocr.evaluation` — new OCR model/tool to download & benchmark
   - `model.release` — new/released/compared AI model worth saving & trying
   - `oss.tool` — open-source tool/framework/agent launch worth inspecting
   - `security.alert` — vulnerability, emergency patch, exploit, security research
   plus `none` (ads, personal, entertainment, unrelated).
   Each scenario is a playbook with a semantic `description` (consumed by
   the Jev adapter) and keyword matchers (consumed by rules-only). The
   descriptions/matchers were frozen before batch 2 was extracted.
3. Human-labelled tweets by reading them (labels are judgment calls;
   borderline cases are noted in the miss analysis). Ran the shipped
   `JevEngine` adapter and rules-only `rules_decide` over identical
   inputs (`scripts/jev_live_test.py`, data kept outside the repo).

## Results

| Batch | Jev-8bit | Rules-only |
| --- | --- | --- |
| batch1 (14 tweets) | 10/14 = 71% | 13/14 = 93% |
| batch2 (25 unseen tweets) | 16/25 = 64% | 21/25 = 84% |
| combined (39) | 26/39 = 67% | 34/39 = 87% |

Caveat: rules keywords were authored after reading batch1, so batch1
rules accuracy is optimistic; batch2 rules (84%) is the honest
out-of-sample comparator. Jev used **no** keywords — only the playbook
descriptions above and the tweet text.

### Where Jev missed (batch1+2, 13 errors)

- Persian-language model tweets → abstain or wrong class (3): the 8-bit
  model is materially weaker on Persian than English here.
- Ads/promotional tool posts → `oss.tool` false positives (5): the model
  scores "tool launch" language without discounting advertising. Product
  implication: keep an ad/promoted flag out of the text fed to the model,
  or add a dedicated `none`-style guard in the playbook description.
- Model-release tweets classified as `oss.tool` (3): both descriptions
  mention launches; model-vs-tool boundary is fuzzy for agent products.
- One curl/wget-style model-download list → `none` (0.95) despite
  `model.release` at 0.84: argmax-`none` abstention is conservative.
- One DNS-policy news post → `security.alert` (labelled `none` by us;
  arguably a security-adjacent miss either way).

### Where Jev matched rules

- English security alerts and model releases (Forge-cyber-1, Qwen4-35B
  improved build, new OpenAI model chatter, Grok Build CLI update) were
  classified correctly at session speed (~0.5 s/tweet after load),
  including tweets whose wording contains none of the rules keywords.

## Real-Chrome extension test (same day, user's own profile)

With the unpacked extension installed in the user's real Chrome profile
and the native host registered for exactly that extension id, driven
via Apple Events JavaScript (popup tab + X tab, no synthetic browser):

- Popup reported **"daemon connected"** (extension → Native Messaging
  host → Unix IPC → daemon hello) with the daemon running
  `decision.engine: jev-mlx` and the four scenario playbooks above
  enabled in the real user config.
- Site access for `x.com` was granted from the popup (`site access
  granted`); **Capture this page** from the X tab produced
  **3 Jev proposals** (1× `model.release`, 2× `oss.tool`) and injected
  9 in-page chips into the timeline articles.
- A chip click on a timeline article re-decided that single item through
  the sender-authorized handler and replaced the session proposals.
  Submitting from the popup DOM then raced with the user actively
  browsing in the same window (stale popup DOM / moved tabs), so the
  submit→approve→run tail was completed via CLI against the same
  daemon: proposal for the Qwen4-35B tweet → job `needs_input` →
  approve → `queued` → daemon auto-ran → **`completed`**, with the
  Markdown export delivered to `<data-dir>/exports/<job_id>.md`.
- Setup notes found live: dashboard port 8787 was already owned by
  another local process (moved to 8791; the misleading "local socket"
  error for dashboard bind failures was fixed as `2d821bd`), and 9
  stale `pxx serve` processes from earlier browser-smoke runs were
  found still alive — smoke teardown SIGINT does not reliably stop
  them; worth a follow-up fix in the smoke harness.

## Verdict

The Jev-8bit decision path **really works** end-to-end on a live
timeline: real Chrome → real tweets → shipped `JevEngine` adapter →
candidate-only decisions. It is **not** uniformly better than keyword
rules on this timeline (67% vs 87% vs my labels): rules win when the
vocabulary is stable, Jev wins on phrasing variety in English, and Jev
is weak on Persian and ad-like posts. The sane product configuration is
the one the architecture already supports: rules-only as the zero-install
baseline, `jev-mlx` as an opt-in engine (`decision.engine: jev-mlx`,
install with `uv sync --extra jev`), with playbook descriptions carrying
the semantics. Ambient in-extension use on the user's real Chrome still
needs the unpacked extension + native host + a granted x.com origin
(README "Browser extension + native host"); the scroll test above used
Apple Events JavaScript instead, per the user's setup.
