# CLAUDE.md: dss-inventory

## What this is

A read-only inventory of **Dataiku DSS code envs** for ARVAL's CDP platform: DSS 13.2.4 on 15 nodes
(Design and Automation), with Python 3.9 and 3.10 interpreters available for code envs.
Code env management is a pain point for the platform team; this tool shows which library is
installed in which code env, at which version, against what was requested, plus each env's
configuration and permissions.

Conda envs are out of scope (unused on CDP, deprecated in DSS 15.x): the conda parsing in the module is kept
as-is and will never be checked on a live node.

It is the companion of the **standard code env proposal** (`cdp-std-py310-2026q4` + ML flavour,
pinned requirements, governance). The proposal lives in a Claude doc:
https://claude.ai/artifact/13GwJ4wrvebur5s8G5CUXt

## Layout

```
src/codeenv_inventory.py         The module. Single file, copied as-is into a DSS project library.
dss/recipe_codeenv_inventory.py  Python recipe pasted into DSS: all nodes -> 5 datasets (+ optional folder).
dss/recipe_codeenv_inventory_local.py  Same outputs for the local node only: no node list, no secrets.
tests/                           pytest: fakes.py (fake DSS client, folder, and the DSS a recipe runs in), conftest.py,
                                 tests; test_recipe*.py run each recipe whole against fake dataiku modules.
scripts/check.py                 Every check a change must pass; .githooks/pre-commit runs it.
scripts/run_against_node.py      Workstation tool: run against a live node, write Excel + CSV to output/.
scripts/dump_code_env_raw.py     Workstation tool: save raw code env definitions as JSON (fixture material).
scripts/build_installer.py       Build dist/create_codeenv_inventory.sh (copy-paste install on a server).
CODING_STANDARDS.md              Public API, data model and code rules, read at review time.
docs/adr/                        Decisions, one file each. docs/agents/ configures the Matt Pocock skills.
.scratch/<feature>/issues/       Open work, one file per issue with a Status line.
claude-setup/                    Generic Dataiku engineer guide (the base coding standard) and its quality-gate hook,
                                 which .claude/settings.json runs after each edit.
```

## Commands

```powershell
uv sync                        # dev env (Python 3.10, see .python-version)
uv run scripts/check.py        # lint, format, types, tests on 3.10, 3.9 and pandas 1.3.5; --quick for 3.10 only
uv run pytest                  # tests only
uv run ruff format .           # format
git config core.hooksPath .githooks   # once per clone: every commit runs scripts/check.py
```

A change is done when `uv run scripts/check.py` passes.

## Code standards

`CODING_STANDARDS.md`: read it before reviewing a change, or before changing the public API, a dataset's
columns or the error handling. Its mechanical rules are checked by `scripts/check.py`.

## Hard constraints

- **Runs inside DSS.** The module must stay a single file with pandas as its only required dependency, and no
  CLI or client factory (both were removed on purpose); `packaging` and `openpyxl` are optional.
- **The module reads the node behind the client it is given** (ADR 0002). It has no code that chooses nodes or
  handles their URLs and API keys: the recipe owns the node list and builds the clients.
- **Python 3.9.** Annotations may use `X | Y` thanks to `from __future__ import annotations` (a required import);
  runtime code may not. The 3.9 test run and the gate catch the rest.
- **pandas 1.3.5 to 2.2.** Recipes can run in older code envs. Filter out empty frames before `pd.concat`
  (FutureWarning in 2.x, not caught by the tests), as `CodeEnvFrames.concat` does.
- **dataiku-api-client 13.2.4.** Read code envs with `client.get_code_env(lang, name).get_settings().get_raw()`.
  Managed folders are written with `upload_data(path, bytes)`, which works for every folder storage;
  never use `get_path()` (local filesystem folders only).
- API keys and hostnames stay out of the repo. Workstation scripts read `DKU_DSS_URL` / `DKU_API_KEY` from
  the environment. The DSS recipe reads its node list from the project variable `codeenv_inventory_nodes`
  (JSON list of `{"label", "url", "secret"}`, `url` null for the node running the recipe) and remote-node
  keys from the running user's secrets.

## DSS payload facts

Verified (docs, community, API client source):
- Requested packages: `specPackageList`. Installed packages: `actualPackageList` (pip freeze format).
- Design node: settings at the top level, with `desc.pythonInterpreter`, `desc.installCorePackages`,
  `desc.corePackagesSet`, `desc.installJupyterSupport`, `desc.owner`, top-level `permissions`
  (`group`, `use`, `update`, `manageUsers`) and `usableByAll`.
- Instance default env: general settings `codeEnvs.defaultPythonEnv`.
- `dataikuapi` 13.2.4 raises `DataikuException` on HTTP errors (403, unknown env) but plain `requests`
  exceptions when a node cannot be reached; the module wraps both (`NodeReadError`, `CodeEnvReadError`).
- `project.get_variables()` returns `{"standard": {...}, "local": {...}}` with JSON types kept (a list stays
  a list). How `dataiku.get_custom_variables()` returns a list variable is not documented for DSS 13.

**Assumed, not yet checked on a live node** (`.scratch/live-validation/issues/02-dump-automation-payloads.md`):
- Automation nodes: package lists under `versions[]` (versioned), `currentVersion` (single) or
  `noVersion` (plugin / external), owner at the top level.
- `containerConfs` / `allContainerConfs` location (looked up in version desc, env desc, then top level).
- Permission entries for a single user carry a `user` key.
- R `actualPackageList` format (parsed best-effort).
- The value stored for the "Pandas 2.2" core package set (expected `PANDAS22`).

## Status

Tested against the real `dataikuapi` 13.2.4 client over a faked HTTP layer, **not yet run against a live DSS
node**. Open work is under `.scratch/*/issues/`, starting with `.scratch/live-validation/`.

## Agent skills

### Issue tracker

Local markdown: issues and specs live as files under `.scratch/<feature>/` in this repo. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default roles (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`), recorded as a `Status:` line in each issue file. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root, created when needed. See `docs/agents/domain.md`.
