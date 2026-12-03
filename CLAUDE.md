# CLAUDE.md: dss-inventory

## What this is

A read-only inventory of **Dataiku DSS code envs** for ARVAL's CDP platform: DSS 13.2.4 on 15 nodes
(Design and Automation), with Python 3.9 and 3.10 interpreters available for code envs.
Code env management is a pain point for the platform team; this tool shows which library is
installed in which code env, at which version, against what was requested, plus each env's
configuration and permissions.

It is the companion of the **standard code env proposal** (`cdp-std-py310-2026q4` + ML flavour,
pinned requirements, governance). The proposal lives in a Claude doc:
https://claude.ai/artifact/13GwJ4wrvebur5s8G5CUXt

## Layout

```
src/codeenv_inventory.py         The module. Single file, copied as-is into a DSS project library.
dss/recipe_codeenv_inventory.py  Python recipe pasted into DSS: all nodes -> 4 datasets (+ optional folder).
tests/                           pytest: fakes.py (fake DSS client and folder), conftest.py, tests.
scripts/run_against_node.py      Workstation tool: run against a live node, write Excel + CSV to output/.
scripts/dump_code_env_raw.py     Workstation tool: save raw code env definitions as JSON (fixture material).
scripts/build_installer.py       Build dist/create_codeenv_inventory.sh (copy-paste install on a server).
docs/adr/                        Decisions, one file each. docs/agents/ configures the Matt Pocock skills.
claude-setup/                    Generic Dataiku engineer guide (the base coding standard) and its quality-gate hook.
```

## Commands

```powershell
uv sync                     # dev env (Python 3.10, see .python-version)
uv run pytest               # all tests
uv run ruff check .         # lint
uv run ruff format .        # format
uv run mypy                 # strict type check of src/, scripts/ and dss/ (3.9 compat comes from ruff + 3.9 tests)
```

Compatibility checks, to run before calling a change done:

```powershell
uv run --isolated --python 3.9 pytest   # --isolated keeps .venv on 3.10
uv run --isolated --no-project --python 3.9 --with "pandas==1.3.5" --with "numpy<1.22" --with "openpyxl==3.0.10" --with packaging --with pytest pytest
```

## Public API (keep it stable)

- `get_code_env_frames(client, env_name, env_lang="PYTHON", node_label="local", include_raw_desc=False)`:
  one code env. **Raises** `CodeEnvReadError` when the env cannot be read (unknown env, missing rights),
  naming node, language and env, chained to the DSS error.
- `get_all_code_env_frames(client, node_label="local", languages=("PYTHON",), name_pattern=None, include_raw_desc=False)`:
  all code envs. An env that cannot be read or parsed becomes a row in `errors`; the run continues
  (ADR 0001). **Raises** `NodeReadError` when the env list itself cannot be read. Progress goes to the
  module logger.
- `read_node_list(project.get_variables())`: the recipe's nodes, from the project variable
  `codeenv_inventory_nodes`, as `NodeSpec(label, url, secret)`. **Raises** `NodeListError`.
- Exceptions: every error the module raises derives from `CodeEnvInventoryError`: `CodeEnvReadError`,
  `NodeReadError`, `NodeListError` (also a `ValueError`), `UnknownTableError` (`ValueError`),
  `DestinationError` (`TypeError`).
- `CodeEnvFrames`: dataclass with `packages`, `configs`, `permissions`, `errors` DataFrames;
  `CodeEnvFrames.concat([...])` merges nodes; `error_frames(node_label, error)` records a failed node.
- Views on `frames.packages`: `find_package`, `package_matrix`, `version_spread`, `requested_issues`.
- Outputs: `write_dss_datasets(frames, {table: dataset})`, `write_csv_files(frames, destination, ...)`,
  `write_excel(frames, destination, ...)`. A destination is a local path (str / Path) or a `dataiku.Folder`.

`client` is always passed in: `dataiku.api_client()` inside DSS, or `dataikuapi.DSSClient(url, key)`
for another node.

## Data model rules

- `DATASET_COLUMNS` is the single source of truth for the columns and their order. Adding a column
  means: the constant, the row builder, and a test (`test_columns_follow_dataset_definitions`).
- The four datasets keep their columns when empty. Views (matrix, spread, issues) are written only
  when they have rows. The matrix is never written to a DSS dataset (its columns change per run).
- Shared identity columns: `node`, `env_lang`, `env_name` (+ `version_id` in packages and configs).
- `permissions` is per env, never per version. Owner and "usable by all" are rows
  (`grantee_type` = owner / everyone) next to group and user grants.
- Package names are compared after PEP 503 normalisation (`normalize_package_name`).

## Hard constraints

- **Runs inside DSS.** The module must stay a single file, with no CLI and no client factory
  (both were removed on purpose). Runtime dependencies: pandas only; `packaging` and `openpyxl`
  are optional and imported where used. `dataiku` is imported lazily, only in `write_dss_datasets`.
- **Python 3.9.** No `match`, no `zip(strict=...)`, no runtime `X | Y` types (annotations are fine
  thanks to `from __future__ import annotations`).
- **pandas 1.3.5 to 2.2.** Recipes can run in older code envs. Avoid `DataFrame.map` (2.1+), the
  `lineterminator` argument of `to_csv` (renamed in 1.5), and concatenating empty frames
  (FutureWarning in 2.x: filter them out first, as `CodeEnvFrames.concat` does).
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

**Assumed, not yet checked on a live node** (first thing to validate with `scripts/dump_code_env_raw.py`):
- Automation nodes: package lists under `versions[]` (versioned), `currentVersion` (single) or
  `noVersion` (plugin / external), owner at the top level.
- `containerConfs` / `allContainerConfs` location (looked up in version desc, env desc, then top level).
- Permission entries for a single user carry a `user` key.
- R `actualPackageList` and conda `specCondaEnvironment` formats (parsed best-effort).
- The value stored for the "Pandas 2.2" core package set (expected `PANDAS22`).

## Code standards

Base standard: `claude-setup/dataiku-python-engineer.md`; read its sections 2, 4, 5 and 6 before writing or
reviewing Python here. This section wins where the two differ. Lint and type settings live in `pyproject.toml`.

- Readable by junior to intermediate developers: linear loops, named variables, small functions with one
  job, a docstring on every function outside tests.
- Logging: the module logs through `logging.getLogger(__name__)`. Entry points (recipe, scripts) configure
  it with `logging.basicConfig(level=logging.INFO)` and print only their results (paths, counts).
- Errors: module exceptions derive from `CodeEnvInventoryError` and name the node, env or argument
  involved; the module is the boundary that wraps DSS errors, chained with `raise ... from error`.
  Scripts catch `NodeReadError` / `CodeEnvReadError`, print the message with the node URL, and exit 1.
- Failure scope (ADR 0001): an env that cannot be read or parsed, or a node that cannot be reached,
  becomes an error row; setup errors and bugs fail the job. A broad `except Exception` that does not
  re-raise says why with `# noqa: BLE001 - <reason>`.
- Data: row builders return plain dicts and DataFrames are built once at the end; parse results are
  `TypedDict`s.
- Types: untyped third-party packages get a targeted mypy override in `pyproject.toml`.
- Tests: the hand-written fakes in `tests/fakes.py` (the guide's `create_autospec` does not apply), never
  a live node. Every bug fix starts with a test that fails before the fix.

## Agent skills

### Issue tracker

Local markdown: issues and specs live as files under `.scratch/<feature>/` in this repo. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default roles (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`), recorded as a `Status:` line in each issue file. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root, created when needed. See `docs/agents/domain.md`.

## Status (2026-12-03)

- Done: one-env and all-envs DataFrames, statuses, permissions, Automation versions, views,
  DSS dataset / CSV / Excel output to a local folder or managed folder, multi-node recipe.
- Code review of 2026-12-03 addressed: failure scope per ADR 0001, exception hierarchy, logging, node
  list in a project variable, conda / wheel URL / marker / inline comment / no-packaging edge cases,
  typed parse results. Open points are issues under `.scratch/inventory-follow-ups/issues/`.
- 113 tests pass on Python 3.9 and 3.10, with pandas 2.2 and pandas 1.3.5. ruff and `mypy --strict` clean.
- Review of the fixes (2026-12-03) addressed: unknown markers give UNCHECKED (no workstation values), conda
  `==X.*` checked without `packaging`, URL lines keep their marker, strict node list, dump script exit codes.
- Exercised against the real `dataikuapi` 13.2.4 client with a faked HTTP layer and real pip freeze outputs.
- **Not yet run against a live DSS node.** The recipe has not run in DSS since the node list moved to a
  project variable.

## Next steps

1. Run `scripts/run_against_node.py` on the dev Design node; compare a few envs with the DSS UI
   (Requested packages / Actually installed packages tabs).
2. Dump raw definitions from an Automation node (versioned and single-version envs, a plugin env)
   with `scripts/dump_code_env_raw.py`, check the assumed shapes, and turn anonymised samples into
   fixtures under `tests/fixtures/` with tests that load them.
3. Deploy the recipe on the dev Design node with the `codeenv_inventory_nodes` project variable, then
   add the other nodes to it (keys as user secrets).
4. Build DSS views on `codeenv_packages`: Pivot recipe (package x env_name -> installed_version),
   and a filter like `requested_issues()` (requested, status not OK nor NOT_APPLICABLE).
