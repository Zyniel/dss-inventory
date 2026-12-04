# dss-inventory

Inventory of Dataiku DSS 13.2 nodes, for maintaining and auditing the platform. It reads a node area by area and
returns pandas DataFrames with fixed columns. Two areas today:

- **Node**: the node's own row, with its **type** and its **default env**.
- **CodeEnvs**: for one code env or for all code envs of a node, **requested vs installed packages**,
  **configuration** (with creation and latest build) and **permissions**.

Read-only: two API calls per node for its type and its default env, then up to three per code env (its definition, its log list,
its latest build log); no usage lookup.

## Use it in DSS

1. Copy the folder `src/dss_inventory/`, with its `codeenvs/` sub-folder, into the project library as
   `lib/python/dss_inventory/` (`Libraries`): create the folders, then each file with its content.
2. Create a Python recipe with no input and 5 dataset outputs
   (`codeenv_packages`, `codeenv_configs`, `codeenv_permissions`, `inventory_nodes`, `inventory_errors`)
   and paste one of the two example recipes of `examples/dss/` into it. They are examples of use, not part of the
   library: adapt them (areas, dataset names, report folder) as the project needs. Run the recipe in DSS's
   built-in env or in a code env with pandas and `packaging`: Jupyter support installs `packaging`, the core
   packages alone do not.
   - `recipe_inventory_local.py` reads the node running the recipe, with no node list and no user
     secrets. Set `NODE_LABEL` in it (the node's name in the `node` column) and skip step 3.
   - `recipe_inventory.py` reads every node of a node list (step 3).
3. With the node-list recipe, list the nodes to read in the project variable `inventory_nodes`
   (`url` null for the node running the recipe):
   ```json
   {"inventory_nodes": [
     {"label": "design-dev", "url": null, "secret": null},
     {"label": "automation-dev", "url": "https://automation-dev:11200", "secret": "DSS_KEY_AUTOMATION_DEV"}
   ]}
   ```
   Store each remote node's API key as a user secret under the name given in `secret`.
4. Run it as an admin, or a user with *Manage all code envs* on every node it reads. Without admin rights the node
   area cannot read the default env: the node-list recipe writes a row in `inventory_errors`, keeps the node's row
   in `inventory_nodes` with its label only, and still reads its code envs; the local-node recipe fails, unless
   `inv.Node()` is removed from its `AREAS`. Reading an env's logs is assumed to need the same right as reading the
   env (only tested with an admin key).
5. Optional: add a managed folder output and set `REPORT_FOLDER` in the recipe to get a dated
   Excel workbook and CSV files. The CSVs are UTF-8 with `;` separators and, since 2026-12-03, no BOM.
   To open them in Excel, use the workbook from the same run, or set `CSV_INCLUDE_BOM = True` in the recipe
   (without a BOM, French Excel garbles accents when a CSV is opened by double-click).

A code env that cannot be read or parsed becomes a row in `inventory_errors` and the run goes on. So does a build log
that cannot be read or recognised: the env keeps its rows, with empty build columns. An area of a node that cannot be
read (its code env list or one of the node's calls refused, a node down or rejecting its API key) raises
`AreaReadError`: the node-list recipe
records it as a row in `inventory_errors` and goes on with the next node, the local-node recipe fails. A missing or
invalid node list (unknown key, `secret` without `url`, `url` not starting with http(s)://, duplicate label) or a
missing user secret fails the job ([ADR 0001](docs/adr/0001-partial-inventory-with-error-rows.md)).

In a notebook:

```python
import dataiku
import dss_inventory as inv

client = dataiku.api_client()
inventory = inv.read_node(client, "design-dev", [inv.Node(), inv.CodeEnvs()])  # the node and all its code envs
inventory["codeenv_packages"]  # env_name, package, requested_spec, installed_version, status, ...
inv.codeenvs.find_package(inventory["codeenv_packages"], "pandas")
inv.codeenvs.package_matrix(inventory["codeenv_packages"], ["pandas", "numpy"])
inv.codeenvs.read_one(client, "cdp-std-py310-2026q4")  # one code env
```

`CodeEnvs(languages=["PYTHON", "R"], name_pattern="^cdp-", include_raw_desc=True)` narrows or widens the code env
area. `Inventory.concat([...])` merges nodes; `write_dss_datasets`, `write_csv_files` and `write_excel` write an
inventory, the last two with the views of each area (`codeenv_matrix`, `codeenv_version_spread`,
`codeenv_requested_issues`).

## The five tables

| Table | One row per | Key columns |
|---|---|---|
| `codeenv_packages` | code env (x version) x package | `requested_spec`, `installed_version`, `status` |
| `codeenv_configs` | code env (x version) | `python_interpreter`, `core_packages_set`, `env_owner`, `usable_by_all`, and the [creation and build columns](#creation-and-build-columns) |
| `codeenv_permissions` | code env x grantee | `grantee_type`, `grantee`, `can_use`, `can_update`, `can_manage_users` |
| `inventory_nodes` | node | `node_type` (`DESIGN`, `AUTOMATION` or `DEPLOYER`), `default_python_env`: the env projects get when they choose none, `BUILTIN` for DSS's built-in env; both empty for a node recorded as an error |
| `inventory_errors` | code env, or area of a node, that could not be read | `area`, `object` (`PYTHON/<env name>`, empty for a whole area), `error` |

Each table's columns are fixed by its `Table` in the package (`codeenvs.PACKAGES_TABLE`, `NODES_TABLE`...), and kept
even when it has no rows. A table is written to the dataset of the same name unless the recipe renames it.

Statuses in `codeenv_packages` (the same definitions as the `STATUS_*` constants of `dss_inventory.codeenvs`):

| Status | Meaning |
|---|---|
| `OK` | requested and installed, at a version the request allows |
| `OUT_OF_SPEC` | requested and installed, at a version the request does not allow |
| `UNCHECKED` | requested, but not checkable: URL, editable, odd specifier, unknown version or marker |
| `NOT_INSTALLED` | requested, and absent from the env's installed package list |
| `NO_INSTALLED_LIST` | requested, and the env has no installed package list (usually an env never built) |
| `NOT_REQUESTED` | not requested, but installed: a core package, a dependency, or installed another way |
| `NOT_APPLICABLE` | requested only under environment markers that are false for this env |

Environment markers are evaluated for the env's Python on Linux. A marker that cannot be evaluated (custom interpreter, or a variable DSS does not record such as
`platform_machine`) gives `UNCHECKED`, never a guess from the machine running the inventory.

## Creation and build columns

The last seven columns of `codeenv_configs` say how fresh an env is. Dates are in UTC, whatever the time zone of the node.

| Column | Meaning |
|---|---|
| `created_date`, `created_by` | when the env was created, and by whom (a login) |
| `last_build_date` | when the latest build attempt ended: the creation, an update or a rebuild, failed or not |
| `last_build_by` | who started it: a login, or `api:<key id>` for a script using an API key |
| `last_build_outcome` | `SUCCESS` or `FAILED` (below) |
| `last_rebuild_date` | when the env was last rebuilt from scratch ("Rebuild env" in DSS); empty if never |
| `spec_changed_since_build` | whether the requested list, or the packages DSS adds to it (core packages, Jupyter support), changed since the latest build attempt: a save that was never built. Comments and line order don't count |

Outcomes in `last_build_outcome` (the same definitions as the `BUILD_OUTCOME_*` constants of `dss_inventory.codeenvs`):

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

Against a live node (writes to `output/`, git-ignored). The node URL and API key come from `DKU_DSS_URL` and
`DKU_API_KEY`, all from one source: the file given with `--env-file` (`NAME = "value"` lines), else the environment,
else `.env`. `.env` and `.env.*` are git-ignored, so a node can have its own file:

```powershell
$env:DKU_DSS_URL = "https://<node>:<port>"
$env:DKU_API_KEY = "<key>"
uv run python scripts/run_against_node.py --node-label design-dev
uv run python scripts/run_against_node.py --node-label automation-dev --env-file .env.automation-dev
```
