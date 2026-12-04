# CLAUDE.md: dss-inventory

## What this is

A read-only inventory of **Dataiku DSS nodes** for ARVAL's CDP platform, to maintain and audit it: DSS 13.2.4 on
15 nodes (Design and Automation), with Python 3.9 and 3.10 interpreters available for code envs. It reads a node
area by area; the two areas are the node itself (`node.py`) and its **code envs** (`codeenvs/`), and no other is
planned. Code env management is a pain point for the platform team; this tool shows which library is
installed in which code env, at which version, against what was requested, plus each env's
configuration and permissions.

Conda envs are out of scope (unused on CDP, deprecated in DSS 15.x): the conda parsing in the library is kept
as-is and will never be checked on a live node.

It is the companion of the **standard code env proposal** (`cdp-std-py310-2026q4` + ML flavour,
pinned requirements, governance). The proposal lives in a Claude doc:
https://claude.ai/artifact/13GwJ4wrvebur5s8G5CUXt

## Layout

```
src/dss_inventory/               The library: a package copied by hand into a DSS project library (ADR 0004).
                                 codeenvs/ reads code envs; node.py the node's own row; inventory.py the tables
                                 and errors; outputs.py the datasets, CSV and Excel files.
examples/dss/recipe_inventory.py  Example of use, a Python recipe pasted into DSS: listed nodes -> 5 datasets
                                 (+ optional folder). Not the library: the node list, secrets and clients live here.
examples/dss/recipe_inventory_local.py  Same outputs for the local node only: no node list, no secrets.
tests/                           pytest: fakes.py (fake DSS client, folder, and the DSS a recipe runs in), conftest.py,
                                 tests; test_recipe*.py run each example recipe whole against fake dataiku modules.
tests/fixtures/dss-13.4.4/       Definitions and build logs of three envs, the exact bytes a DSS 13.4.4 node served.
scripts/check.py                 Every check a change must pass; .githooks/pre-commit and CI run it.
scripts/run_against_node.py      Workstation tool: run against a live node, write Excel + CSV to output/.
scripts/dump_code_env_raw.py     Workstation tool: save raw code env definitions, log lists and the env list as JSON
                                 (fixture material).
scripts/node_settings.py         Node URL and API key of the two workstation tools: --env-file, else the environment,
                                 else .env.
CODING_STANDARDS.md              Public API, data model and code rules, read at review time.
docs/adr/                        Decisions, one file each. docs/agents/ configures the Matt Pocock skills.
.scratch/<feature>/issues/       Open work, one file per issue with a Status line.
claude-setup/                    Generic Dataiku engineer guide (the base coding standard) and its quality-gate hook,
                                 which .claude/settings.json runs after each edit and each Bash command.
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

- **Runs inside DSS.** The library is one package, `src/dss_inventory/`, copied by hand into a project library
  (ADR 0004): keep it near ten files, none much above 400 lines. pandas and `packaging` are its required
  dependencies (`packaging` comes with the built-in env and with Jupyter support, not with the core packages: run
  the recipe in one of those or request it), `openpyxl` is optional, and it has
  no CLI or client factory (both were removed on purpose).
- **The library reads the node behind the client it is given** (ADR 0002). It has no code that chooses nodes or
  handles their URLs and API keys: the caller (an example recipe) owns the node list and builds the clients.
- **Python 3.9.** Annotations may use `X | Y` thanks to `from __future__ import annotations` (a required import);
  runtime code may not. The 3.9 test run and the gate catch the rest.
- **pandas 1.3.5 to 2.2.** Recipes can run in older code envs. Filter out empty frames before `pd.concat`
  (FutureWarning in 2.x, not caught by the tests), as `Inventory.concat` does.
- **dataiku-api-client 13.2.4.** Read code envs with `client.get_code_env(lang, name).get_settings().get_raw()`,
  and their logs with `list_logs()` and `get_log(name)` on the same handle (no tail option in 13.2.4).
  Managed folders are written with `upload_data(path, bytes)`, which works for every folder storage;
  never use `get_path()` (local filesystem folders only).
- API keys and hostnames stay out of the repo. Workstation scripts read `DKU_DSS_URL` / `DKU_API_KEY` from
  one source: the file given with `--env-file`, else the environment, else `.env` (`.env` and `.env.*` are
  git-ignored). The node-list example recipe reads its node list from the project variable `inventory_nodes`
  (JSON list of `{"label", "url", "secret"}`, `url` null for the node running the recipe) and remote-node
  keys from the running user's secrets.

## DSS payload facts

Verified (docs, community, API client source):
- Requested packages: `specPackageList`. Installed packages: `actualPackageList` (pip freeze format).
- Design node: settings at the top level, with `desc.pythonInterpreter`, `desc.installCorePackages`,
  `desc.corePackagesSet`, `desc.installJupyterSupport`, `desc.owner`, top-level `permissions`
  (`group`, `use`, `update`, `manageUsers`) and `usableByAll`.
- Instance default env: general settings `codeEnvs.defaultPythonEnv`.
- Node type: `client.get_instance_info().node_type` (`nodeType` of `GET /instance-info`): `DESIGN`, `AUTOMATION` or
  `DEPLOYER`.
- `dataikuapi` 13.2.4 raises `DataikuException` on HTTP errors (403, unknown env) but plain `requests`
  exceptions when a node cannot be reached; the library wraps both (`AreaReadError`, `CodeEnvReadError`).
- `project.get_variables()` returns `{"standard": {...}, "local": {...}}` with JSON types kept (a list stays
  a list). How `dataiku.get_custom_variables()` returns a list variable is not documented for DSS 13.

Verified on a live DSS 13.4.4 Design node (2026-12-04, `.scratch/codeenv-build-dates/spec.md`, Further Notes):
- Creation: `desc.creationTag.lastModifiedOn` (epoch ms) and `.lastModifiedBy.login`; they never move.
  `desc.versionTag` never moves either, so DSS records no save date (UI and API saves alike).
- `list_logs()` entries: `name`, `lastModified` (epoch ms, UTC), `totalSize`... Build logs: `createPythonEnv.log`
  (creation, written once) and `updateEnvAccordingToSpec.log` (every update, rebuild and Jupyter toggle, appended).
- Build log steps open with a banner: `* <title>`, `*`, `* <AC:user:<login>|AC:api:<key id>> at
  YYYY/MM/DD HH:MM:SS.mmm` in the server's own time zone. A failed install has no `list packages` step after it;
  a rebuild starts with `clear environment`.
- Each update attempt logs `Installing from Pip requirements:` then `specPackageList` + `mandatoryPackageList`,
  sometimes glued to the end of the previous line.
- `get_log()` text is decoded as ISO-8859-1 by `requests` (text/plain, no charset): non-ASCII comes out garbled.
- `isUptodate` in the env list is always false: useless.

Verified on local Docker DSS 13.0.0 and 13.4.4 Design nodes (2026-12-04, `.scratch/live-validation/issues/01-run-inventory-on-dev-design.md`, Comments):
- `packaging` is not a core package: `minimal-requirements-PANDAS13/PANDAS22-noconda.txt` hold pandas, numpy,
  python-dateutil, pytz, urllib3 and requests only. Jupyter support installs `ipykernel==6.23.3` for PYTHON39 and
  PYTHON310 (`resources/code-envs/python/PYTHON3x/ipykernel-requirements-noconda.txt`, which overrides the top-level
  list's 5.5.6), and that requires `packaging`. The built-in env has it (24.0 on 13.0.0, 24.2 on 13.4.4).
- `get_instance_info().node_type` is `DESIGN` on both; an admin API key reads every area.

**Assumed, not yet checked on a live node** (`.scratch/live-validation/issues/02-dump-automation-payloads.md`):
- Automation nodes: package lists under `versions[]` (versioned), `currentVersion` (single) or
  `noVersion` (plugin / external), owner at the top level.
- `containerConfs` / `allContainerConfs` location (looked up in version desc, env desc, then top level).
- Permission entries for a single user carry a `user` key.
- R `actualPackageList` format (parsed best-effort).
- The value stored for the "Pandas 2.2" core package set (expected `PANDAS22`).
- The 13.4.4 log facts above, on 13.2.4; Automation and R env logs (not read by the module); the rights a non-admin
  user needs to read logs; whether container image builds write to the update log.
- `get_instance_info()` needs no admin rights (the node area fails on the general settings for a non-admin user
  anyway).

## Status

Tested against fakes, and run with the real `dataikuapi` 13.2.4 client on local Docker DSS 13.0.0 and 13.4.4 Design
nodes (2026-12-04, issue 01 Comments; 13.0.0 had no code env). **Not yet run against a CDP node** (13.2.4) nor any
Automation node. Open work is under `.scratch/*/issues/`, starting with `.scratch/live-validation/`. Live runs on
this workstation: `.scratch/live-validation/local-docker-nodes.md` (nodes, ports, settings files, API keys).

## Agent skills

### Issue tracker

Local markdown: issues and specs live as files under `.scratch/<feature>/` in this repo. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default roles (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`), recorded as a `Status:` line in each issue file. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root, created when needed. See `docs/agents/domain.md`.
