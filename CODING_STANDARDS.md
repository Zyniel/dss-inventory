# Coding standards: dss-inventory

Read this before reviewing a change (the Standards axis of a code review) and before changing the public API,
a dataset's columns or the error handling. Where this file and the base standard differ, this file wins.

## Base standard

`claude-setup/dataiku-python-engineer.md`, sections 2, 4, 5 and 6. This project differs in two places: lines go
up to 120 characters, and tests use the hand-written fakes in `tests/fakes.py` (the guide's `create_autospec`
does not apply).

## Checked by tooling, so not reviewed by hand

`uv run scripts/check.py` (the pre-commit hook and CI run it) and `claude-setup/dss_python_gate.py` (Claude runs it
after each edit and each Bash command) enforce these:

- Python 3.9 syntax and features: ruff `target-version = "py39"`, the gate, the tests on Python 3.9.
- pandas 1.3.5: the tests run against it.
- ruff, configured in `pyproject.toml`: a docstring on every function outside tests (D), no `print` in the
  library (T20), a broad `except` that does not re-raise says why in `# noqa: BLE001 - <reason>` (BLE),
  lazy logging arguments (LOG, G).
- `mypy --strict`. An untyped third-party package gets a targeted override in `pyproject.toml`, never a global
  ignore.
- `tests/test_module_rules.py`: entry points that use the library call `logging.basicConfig`; every file of the
  library imports only pandas and `packaging` at load time; `dataiku` is imported only in `outputs.write_dss_datasets`.

## Public API

Keep it stable. A change to a name, a signature, a raised exception or a table's columns is a finding unless
the issue asks for it, and then README.md changes with it.

- `read_node(client, node_label, areas)`: reads the areas of the node behind the client, in order, and returns one
  `Inventory`. **Raises** `AreaReadError` when an area cannot be read; the areas after it are not read.
- Areas: `Node()` fills `inventory_nodes` with the node type and default env; **raises** `AreaReadError` when a
  call is refused (the general settings need admin rights) or answers an unexpected value. `CodeEnvs(languages=("PYTHON",), name_pattern=None,
  include_raw_desc=False)` fills `codeenv_packages`, `codeenv_configs` and `codeenv_permissions`: an env that cannot
  be read or parsed becomes an `inventory_errors` row and the read goes on (ADR 0001); **raises** `AreaReadError`
  when the env list itself cannot be read, and `re.error` at construction for an invalid `name_pattern`. Progress
  goes to the package loggers. An area has `name`, `tables`, `read(client, node_label)` and `views(inventory)`
  (the `Area` protocol).
- `codeenvs.read_one(client, env_name, env_lang="PYTHON", node_label="local", include_raw_desc=False)`: one code
  env, the three code env tables. **Raises** `CodeEnvReadError` when the env cannot be read (unknown env, missing
  rights), naming node, language and env, chained to the DSS error.
- `Inventory`: tables by name (`inventory["codeenv_packages"]`, `UnknownTableError` for another name), with
  `table_names`, `tables`, `areas`, `as_dict()`. `Inventory.concat([...])` merges areas and nodes;
  `Inventory.from_error(node_label, area, error)` is what a caller records for an area it could not read: the
  area's tables, empty, one error row, and the node's row with its label only when the area fills `inventory_nodes`.
- Exceptions: every error the package raises derives from `InventoryError`: `AreaReadError`, `CodeEnvReadError`,
  `UnknownTableError` (also a `ValueError`), `DestinationError` (`TypeError`).
- Views on `codeenv_packages`, in `codeenvs`: `find_package`, `package_matrix`, `version_spread`, `requested_issues`.
- Outputs: `write_dss_datasets(inventory, dataset_names=None)` (every table to the dataset of the same name, or the
  tables of `{table: dataset}`), `write_csv_files(inventory, destination, ...)`, `write_excel(inventory,
  destination, ...)`. A destination is a local path (str / Path) or a `dataiku.Folder`. CSV files are UTF-8 with
  `;` separators, without a BOM unless `include_bom=True`.

`client` is always passed in: `dataiku.api_client()` inside DSS, or `dataikuapi.DSSClient(url, key)`
for a remote node. Choosing nodes is the caller's job (ADR 0002): the node list lives in the recipe, not in the
package.

## Data model

- Each table is a `Table` (name, columns, date columns) defined next to its area's row builders: `NODES_TABLE` and
  `ERRORS_TABLE` in `inventory.py`, the code env tables in `codeenvs/rows.py`. It is the single source of truth
  for the columns and their order. Adding a column means: the `Table`, the row builder, and a test
  (`assert_tables_keep_their_columns` covers the order). A table name starts with its area (`codeenv_`), or with
  `inventory_` for a table every area shares.
- Tables keep their columns when empty. Views (matrix, spread, issues) are written only when they have rows. The
  matrix is never written to a DSS dataset (its columns change per run).
- Shared identity columns: `node`, `env_lang`, `env_name` (+ `version_id` in packages and configs);
  `inventory_nodes` has `node` only. `inventory_errors` names the `area` and the `object` (`PYTHON/<env name>`),
  `object` empty when a whole area failed.
- `inventory_nodes` has one row per node the caller read, nodes recorded with `Inventory.from_error(..., Node(),
  ...)` included, their other columns empty. `node_type` is what DSS reports (`DESIGN`, `AUTOMATION`, `DEPLOYER`);
  `default_python_env` is a code env name or `BUILTIN` (no default set: projects get the built-in env).
- README.md defines every package status in a table, in the same words as the `STATUS_*` comment block;
  `test_readme_defines_every_status` fails when a status is missing from it. The same goes for build outcomes
  (`BUILD_OUTCOME_*`, `test_readme_defines_every_build_outcome`).
- Dates are naive UTC (`datetime64[ns]`, no time zone: Excel rejects aware ones, DSS reads naive ones as UTC), and
  keep that type when empty (`DATE_COLUMNS`). A date the server writes in its own time zone is converted, or left
  empty when its offset cannot be told.
- The build columns of `codeenv_configs` come from the env's build logs, an undocumented format: they are empty
  where the logs are not read (Automation nodes, R envs) or not there, and an unreadable or unrecognised log adds an
  `inventory_errors` row. Never a guess (ADR 0003).
- `codeenv_permissions` is per env, never per version. Owner and "usable by all" are rows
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
- Logging: the package logs through `logging.getLogger(__name__)`. Entry points (recipe, scripts) print only
  their results (paths, counts).
- Errors: package exceptions derive from `InventoryError` and name the node, area, env or argument involved;
  the package is the boundary that wraps DSS errors, chained with `raise ... from error`. Scripts catch
  `AreaReadError` / `CodeEnvReadError`, print the message with the node URL, and exit 1.
- Failure scope (ADR 0001): the package absorbs only the failure of one object (an env that cannot be read or
  parsed, its build log) as an error row. An area that cannot be read raises `AreaReadError`
  and the caller decides: the node-list recipe records it with `Inventory.from_error` and goes on, the local-node
  recipe fails. Setup errors and bugs fail the job.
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
