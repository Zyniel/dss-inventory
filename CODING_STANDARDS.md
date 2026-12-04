# Coding standards: dss-inventory

Read this before reviewing a change (the Standards axis of a code review) and before changing the public API,
a dataset's columns or the error handling. Where this file and the base standard differ, this file wins.

## Base standard

`claude-setup/dataiku-python-engineer.md`, sections 2, 4, 5 and 6. This project differs in two places: lines go
up to 120 characters, and tests use the hand-written fakes in `tests/fakes.py` (the guide's `create_autospec`
does not apply).

## Checked by tooling, so not reviewed by hand

`uv run scripts/check.py` (the pre-commit hook runs it) and `claude-setup/dss_python_gate.py` (Claude runs it
after each edit) enforce these:

- Python 3.9 syntax and features: ruff `target-version = "py39"`, the gate, the tests on Python 3.9.
- pandas 1.3.5: the tests run against it.
- ruff, configured in `pyproject.toml`: a docstring on every function outside tests (D), no `print` in the
  module (T20), a broad `except` that does not re-raise says why in `# noqa: BLE001 - <reason>` (BLE),
  lazy logging arguments (LOG, G).
- `mypy --strict`. An untyped third-party package gets a targeted override in `pyproject.toml`, never a global
  ignore.
- `tests/test_module_rules.py`: entry points that use the library call `logging.basicConfig`; every file of the
  library imports only pandas at load time; `dataiku` is imported only in `outputs.write_dss_datasets`.

## Public API

Keep it stable. A change to a name, a signature, a raised exception or a dataset column is a finding unless
the issue asks for it, and then README.md changes with it.

- `get_code_env_frames(client, env_name, env_lang="PYTHON", node_label="local", include_raw_desc=False)`:
  one code env, with an empty `nodes`. **Raises** `CodeEnvReadError` when the env cannot be read (unknown env, missing rights),
  naming node, language and env, chained to the DSS error.
- `get_all_code_env_frames(client, node_label="local", languages=("PYTHON",), name_pattern=None, include_raw_desc=False)`:
  all code envs. An env that cannot be read or parsed becomes a row in `errors`; the run continues
  (ADR 0001). Also reads the node default env into `nodes` (admin rights needed; otherwise an `errors` row).
  **Raises** `NodeReadError` when the env list itself cannot be read. Progress goes to the module logger.
- Exceptions: every error the module raises derives from `CodeEnvInventoryError`: `CodeEnvReadError`,
  `NodeReadError`, `UnknownTableError` (also a `ValueError`), `DestinationError` (`TypeError`).
- `CodeEnvFrames`: dataclass with `packages`, `configs`, `permissions`, `nodes`, `errors` DataFrames;
  `CodeEnvFrames.concat([...])` merges nodes; `error_frames(node_label, error)` records a failed node.
- Views on `frames.packages`: `find_package`, `package_matrix`, `version_spread`, `requested_issues`.
- Outputs: `write_dss_datasets(frames, {table: dataset})`, `write_csv_files(frames, destination, ...)`,
  `write_excel(frames, destination, ...)`. A destination is a local path (str / Path) or a `dataiku.Folder`.
  CSV files are UTF-8 with `;` separators, without a BOM unless `include_bom=True`.

`client` is always passed in: `dataiku.api_client()` inside DSS, or `dataikuapi.DSSClient(url, key)`
for a remote node. Choosing nodes is the caller's job (ADR 0002): the node list lives in the recipe, not in the
module.

## Data model

- `DATASET_COLUMNS` is the single source of truth for the columns and their order. Adding a column
  means: the constant, the row builder, and a test (`test_columns_follow_dataset_definitions`).
- The five datasets keep their columns when empty. Views (matrix, spread, issues) are written only
  when they have rows. The matrix is never written to a DSS dataset (its columns change per run).
- Shared identity columns: `node`, `env_lang`, `env_name` (+ `version_id` in packages and configs); `nodes` has
  `node` only.
- `nodes` has one row per node in the run, unreachable nodes included. `default_python_env` is a code env name,
  `BUILTIN` (no default set: projects get the built-in env) or empty (unknown).
- README.md defines every package status in a table, in the same words as the `STATUS_*` comment block;
  `test_readme_defines_every_status` fails when a status is missing from it. The same goes for build outcomes
  (`BUILD_OUTCOME_*`, `test_readme_defines_every_build_outcome`).
- Dates are naive UTC (`datetime64[ns]`, no time zone: Excel rejects aware ones, DSS reads naive ones as UTC), and
  keep that type when empty (`DATE_COLUMNS`). A date the server writes in its own time zone is converted, or left
  empty when its offset cannot be told.
- The build columns of `configs` come from the env's build logs, an undocumented format: they are empty where the
  logs are not read (Automation nodes, R envs) or not there, and an unreadable or unrecognised log adds an
  `errors` row. Never a guess (ADR 0003).
- `permissions` is per env, never per version. Owner and "usable by all" are rows
  (`grantee_type` = owner / everyone) next to group and user grants.
- Package names are compared after PEP 503 normalisation (`normalize_package_name`).

## Code

- Readable by junior to intermediate developers: linear loops, named variables, small functions with one job.
- Constant comments: a set of values (statuses, line kinds, install sources, grantee types) is defined by one
  comment block above its constants: a header line (what the values are, their column, the function that sets
  them), then one row per value with the meanings aligned in one column. A single constant that needs a comment gets
  one line above it. No comment at the end of a constant's line: `ruff format` can't keep those aligned. A
  constant's comment says what its value means, the exception this project makes to the base guide's "comments
  explain why, not what"; why the code assigns the value stays in the function that does.
- Logging: the module logs through `logging.getLogger(__name__)`. Entry points (recipe, scripts) print only
  their results (paths, counts).
- Errors: module exceptions derive from `CodeEnvInventoryError` and name the node, env or argument involved;
  the module is the boundary that wraps DSS errors, chained with `raise ... from error`. Scripts catch
  `NodeReadError` / `CodeEnvReadError`, print the message with the node URL, and exit 1.
- Failure scope (ADR 0001): an env that cannot be read or parsed, or a node that cannot be reached, becomes an
  error row; setup errors and bugs fail the job. The local-node recipe reads one node, so a `NodeReadError` fails
  its job.
- Data: row builders return plain dicts and DataFrames are built once at the end; parse results are
  `TypedDict`s.
- Tests: never a live node. Every bug fix starts with a test that fails before the fix.

## Judgement rules from past reviews

- **The inventory describes the node, not the machine running it.** A value the node does not record
  (`platform_machine`, the Python or the packages of the env running the inventory) never stands in for the
  node's own: the result says it could not check (`UNCHECKED`) instead of guessing.
- **Docs move with the code.** A change that makes a statement in README.md, CLAUDE.md, an ADR or this file
  untrue updates that statement in the same change; a stale statement is a finding.
- **Conda envs are out of scope** (unused on CDP, deprecated in DSS 15.x). The existing conda parsing stays
  as-is and its tests keep running; don't raise, fix or extend conda findings. A conda bug is wontfix.
