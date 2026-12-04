# dss-inventory

Code env inventory for Dataiku DSS 13.2: for one code env or for all code envs of a node,
get pandas DataFrames of **requested vs installed packages**, **configuration**, **permissions** and each
node's **default env**.

Read-only: up to three API calls per code env (its definition, its log list, its latest build log), plus one per
node for its default env; no usage lookup.

## Use it in DSS

1. Copy `src/codeenv_inventory.py` into the project library (`Libraries > lib/python/`).
2. Create a Python recipe with no input and 5 dataset outputs
   (`codeenv_packages`, `codeenv_configs`, `codeenv_permissions`, `codeenv_nodes`, `codeenv_errors`)
   and paste one of the two recipes into it:
   - `dss/recipe_codeenv_inventory_local.py` reads the node running the recipe, with no node list and no user
     secrets. Set `NODE_LABEL` in it (the node's name in the `node` column) and skip step 3.
   - `dss/recipe_codeenv_inventory.py` reads every node of a node list (step 3).
3. With the node-list recipe, list the nodes to read in the project variable `codeenv_inventory_nodes`
   (`url` null for the node running the recipe):
   ```json
   {"codeenv_inventory_nodes": [
     {"label": "design-dev", "url": null, "secret": null},
     {"label": "automation-dev", "url": "https://automation-dev:11200", "secret": "DSS_KEY_AUTOMATION_DEV"}
   ]}
   ```
   Store each remote node's API key as a user secret under the name given in `secret`.
4. Run it as an admin, or a user with *Manage all code envs* on every node it reads. Without admin rights, each
   node's default env stays empty in `codeenv_nodes`, with a row in `codeenv_errors`. Reading an env's logs is
   assumed to need the same right as reading the env (only tested with an admin key).
5. Optional: add a managed folder output and set `REPORT_FOLDER` in the recipe to get a dated
   Excel workbook and CSV files. The CSVs are UTF-8 with `;` separators and, since 2026-12-03, no BOM.
   To open them in Excel, use the workbook from the same run, or set `CSV_INCLUDE_BOM = True` in the recipe
   (without a BOM, French Excel garbles accents when a CSV is opened by double-click).

A node or code env that cannot be read (including a node that rejects its API key) becomes a row in
`codeenv_errors` and the run goes on. So does a build log that cannot be read or recognised: the env keeps its rows,
with empty build columns. A missing or invalid node list (unknown key, `secret` without `url`, `url`
not starting with http(s)://, duplicate label) or a missing user secret fails the job
([ADR 0001](docs/adr/0001-partial-inventory-with-error-rows.md)). The local-node recipe reads a single node, so
a code env list it cannot read fails the job instead of becoming an error row.

In a notebook:

```python
import dataiku
import codeenv_inventory as cei

client = dataiku.api_client()
frames = cei.get_code_env_frames(client, "cdp-std-py310-2026q4")  # one code env
frames = cei.get_all_code_env_frames(client, node_label="design-dev")  # all code envs
frames.packages  # env_name, package, requested_spec, installed_version, status, ...
cei.find_package(frames.packages, "pandas")
cei.package_matrix(frames.packages, ["pandas", "numpy"])
```

## The five DataFrames

| DataFrame | One row per | Key columns |
|---|---|---|
| `packages` | code env (x version) x package | `requested_spec`, `installed_version`, `status` |
| `configs` | code env (x version) | `python_interpreter`, `core_packages_set`, `env_owner`, `usable_by_all`, and the [creation and build columns](#creation-and-build-columns) |
| `permissions` | code env x grantee | `grantee_type`, `grantee`, `can_use`, `can_update`, `can_manage_users` |
| `nodes` | node (all code envs only) | `default_python_env`: the env projects get when they choose none, `BUILTIN` for DSS's built-in env, empty when unknown |
| `errors` | code env or node that could not be read | `error` |

Columns are fixed by `DATASET_COLUMNS` in the module, and kept even when a DataFrame is empty.

Statuses in `packages` (the same definitions as the `STATUS_*` constants in the module):

| Status | Meaning |
|---|---|
| `OK` | requested and installed, at a version the request allows |
| `OUT_OF_SPEC` | requested and installed, at a version the request does not allow |
| `UNCHECKED` | requested, but not checkable: URL, editable, odd specifier, unknown version or marker |
| `NOT_INSTALLED` | requested, and absent from the env's installed package list |
| `NO_INSTALLED_LIST` | requested, and the env has no installed package list (usually an env never built) |
| `NOT_REQUESTED` | not requested, but installed: a core package, a dependency, or installed another way |
| `NOT_APPLICABLE` | requested only under environment markers that are false for this env |

Environment markers are evaluated for the env's Python on Linux. A marker that cannot be evaluated (custom interpreter, no `packaging`, or a variable DSS does not record such as
`platform_machine`) gives `UNCHECKED`, never a guess from the machine running the inventory.

## Creation and build columns

The last seven columns of `configs` say how fresh an env is. Dates are in UTC, whatever the time zone of the node.

| Column | Meaning |
|---|---|
| `created_date`, `created_by` | when the env was created, and by whom (a login) |
| `last_build_date` | when the latest build attempt ended: the creation, an update or a rebuild, failed or not |
| `last_build_by` | who started it: a login, or `api:<key id>` for a script using an API key |
| `last_build_outcome` | `SUCCESS` or `FAILED` (below) |
| `last_rebuild_date` | when the env was last rebuilt from scratch ("Rebuild env" in DSS); empty if never |
| `spec_changed_since_build` | whether the requested list, or the packages DSS adds to it (core packages, Jupyter support), changed since the latest build attempt: a save that was never built. Comments and line order don't count |

Outcomes in `last_build_outcome` (the same definitions as the `BUILD_OUTCOME_*` constants in the module):

| Outcome | Meaning |
|---|---|
| `SUCCESS` | DSS listed the installed packages after the last package install of the latest build log |
| `FAILED` | the last package install stopped before DSS listed the installed packages, or none was reached |

DSS records no date for a plain Save of an env's settings: `spec_changed_since_build` answers "was it changed and
not built?" instead. The creation columns come from the env's definition. The build columns come from its build
logs, read for Python envs of Design nodes only: they stay empty on Automation nodes, for R envs and for an env DSS
never built ([ADR 0003](docs/adr/0003-build-metrics-come-from-the-code-env-logs.md)). `last_rebuild_date` also stays
empty when the node's time zone cannot be told from its logs.

## Develop

```powershell
uv sync
git config core.hooksPath .githooks   # once per clone: every commit runs the full check
uv run scripts/check.py               # lint, format, types, tests on Python 3.10, 3.9 and pandas 1.3.5
```

Coding rules: [CODING_STANDARDS.md](CODING_STANDARDS.md).

Against a live node (writes to `output/`, git-ignored):

```powershell
$env:DKU_DSS_URL = "https://<node>:<port>"
$env:DKU_API_KEY = "<key>"
uv run python scripts/run_against_node.py --node-label design-dev
```

To move the DSS files onto a server by copy-paste: `uv run python scripts/build_installer.py`,
then run `dist/create_codeenv_inventory.sh` there.
