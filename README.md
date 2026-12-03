# dss-inventory

Code env inventory for Dataiku DSS 13.2: for one code env or for all code envs of a node,
get pandas DataFrames of **requested vs installed packages**, **configuration** and **permissions**.

Read-only, one API call per code env, no usage lookup.

## Use it in DSS

1. Copy `src/codeenv_inventory.py` into the project library (`Libraries > lib/python/`).
2. Create a Python recipe with no input and 4 dataset outputs
   (`codeenv_packages`, `codeenv_configs`, `codeenv_permissions`, `codeenv_errors`)
   and paste `dss/recipe_codeenv_inventory.py` into it.
3. Run it as an admin, or a user with *Manage all code envs*.
4. Optional: add a managed folder output and set `REPORT_FOLDER` in the recipe to get a dated
   Excel workbook and CSV files.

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

## The four DataFrames

| DataFrame | One row per | Key columns |
|---|---|---|
| `packages` | code env (x version) x package | `requested_spec`, `installed_version`, `status` |
| `configs` | code env (x version) | `python_interpreter`, `core_packages_set`, `env_owner`, `usable_by_all` |
| `permissions` | code env x grantee | `grantee_type`, `grantee`, `can_use`, `can_update`, `can_manage_users` |
| `errors` | code env or node that could not be read | `error` |

Columns are fixed by `DATASET_COLUMNS` in the module, and kept even when a DataFrame is empty.

Statuses in `packages`: `OK`, `OUT_OF_SPEC`, `UNCHECKED`, `NOT_INSTALLED`, `NO_INSTALLED_LIST`, `NOT_REQUESTED`.

## Develop

```powershell
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

Against a live node (writes to `output/`, git-ignored):

```powershell
$env:DKU_DSS_URL = "https://<node>:<port>"
$env:DKU_API_KEY = "<key>"
uv run python scripts/run_against_node.py --node-label design-dev
```

To move the DSS files onto a server by copy-paste: `uv run python scripts/build_installer.py`,
then run `dist/create_codeenv_inventory.sh` there.
