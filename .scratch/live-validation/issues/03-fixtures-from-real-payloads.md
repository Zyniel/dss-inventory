# Test the parser against the real payloads

Status: ready-for-agent
Blocked by: 02

For each anonymised dump in `tests/fixtures/raw/`, add a test through `get_code_env_frames` with the fake client
(`tests/fakes.py`) that loads the file and checks the configs, packages and permissions rows against what the
DSS UI shows for that env.

Where a real shape differs from what the parser assumes, the test goes red first, then the fix (TDD). Move each
checked fact from "Assumed" to "Verified" in CLAUDE.md, "DSS payload facts". A conda dump also answers
`.scratch/inventory-follow-ups/issues/02-conda-python-line.md`.

Done when: every dump has a test, `uv run scripts/check.py` passes, and the "Assumed" list holds only what the
dumps did not cover.
