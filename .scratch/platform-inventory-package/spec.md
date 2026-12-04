# Platform inventory: review of the code env module, and its restructuring into a package

Status: ready-for-agent

Reviewed at b555ad9. The decisions below were grilled on 2026-12-04 and are settled; the migration plan follows from
them.

## Problem Statement

The inventory was built to answer one question: which library is installed in which code env, at which version,
against what was requested. The platform team now wants it to help maintain and audit the whole CDP platform, where
code envs are one area among several.

The code is one 1,600-line file, `src/codeenv_inventory.py`, kept single on purpose (CLAUDE.md, hard constraints)
because it is copied by hand into a DSS project library. Its generic parts (tables with fixed schemas, merging
nodes, the error rows of ADR 0001, the dataset, CSV and Excel writers) carry code env names and code env tables. A
second area would either copy those parts or grow the file well past what a junior to intermediate developer can
read.

Nothing runs in production yet (live-validation 01 and 04 are open), so this is the cheapest moment to change the
public interface.

## User Stories

1. As a platform team member, I want every table of every area to keep its columns, also when empty, so that the
   flows and dashboards built on them survive a node being down.
2. As a platform team member, I want one errors table for every area, so that I watch one place for gaps.
3. As a platform team member, I want the same node to give the same package statuses whichever code env runs the
   inventory, so that two runs can be compared.
4. As a developer, I want to add an area without touching the writers, the merge or the error rows, so that a new
   area is one subpackage and its tests.
5. As a developer, I want no file much above 400 lines, so that each one can be read in one sitting.

## Technical review

Read: the module, both recipes, the scripts, the tests, ADRs 0001 to 0003, CODING_STANDARDS.md. `uv run pytest`
(166 tests), `ruff check` and `mypy` passed. A design review: no correctness bug turned up in the read, but it was
not a line-by-line bug hunt (`/code-review` is).

### What to keep

- **Fixed schemas.** One source of truth for the columns, frames that keep their columns and date types when empty,
  and a test that holds the row builders to it.
- **Failure scope (ADR 0001).** Error rows that name the exception type, narrow enough that setup errors and bugs
  still fail the job.
- **The client is given (ADR 0002).** Readers never choose nodes.
- **Pure parsing.** Requested lines, freeze lines, markers, build log banners: functions over strings and dicts,
  tested without a client.
- **Evidence over assumption.** Fixtures are the bytes a live node served; payload facts are Verified or Assumed;
  ADR 0003 leaves a cell empty rather than guess.
- **Checks as code.** `scripts/check.py` runs Python 3.10, 3.9 and pandas 1.3.5; `tests/test_module_rules.py` turns
  standards into AST tests.

### Findings

Line numbers are in `src/codeenv_inventory.py` at b555ad9 unless a file is named.

- **R1. The generic parts are shaped for code envs.** `CodeEnvFrames` (:1036) has five fixed fields,
  `InventoryRows` (:979) five fixed lists, `DATASET_COLUMNS` (:269) is one module-level dict, `report_frames` (:1483)
  adds the code env views to every report, the writers default to `codeenv` file names (:1556, :1591), and every
  exception derives from `CodeEnvInventoryError`. Dealt with by step 2.
- **R2. Node facts are read by the code env reader.** `get_all_code_env_frames` fills `nodes` (:1350). Step 2 moves
  them to a node area.
- **R3. No column records the node type.** The code env reader infers Design or Automation from the definition's
  shape (`split_versions` :636, `has_readable_build_logs` :1228). It keeps doing so (areas stay independent);
  step 3 records `node_type` from `get_instance_info()` in the node area.
- **R4. The failure scope is hand-written at each call site.** Five `try` blocks (:1252, :1269, :1294, :1318,
  :1357) each build their own error row. Step 2 keeps the blocks the library needs and builds every error row in one
  place; the node and area levels become the caller's.
- **R5. The interface is defined only in prose.** 75 top-level functions and classes, none private, no `__all__`.
  Step 1 gives the package an `__init__` that is its interface.
- **R6. The seam to DSS is untyped.** `client: Any` and `Destination = Any` (:1517). Step 2 adds a `Protocol` for
  the calls each area makes and one for a folder.
- **R7. Results depend on the code env the inventory runs in.** Without `packaging`, ranges and markers give
  `UNCHECKED` and exact pins go through a fallback (:503 to :540). Step 4 makes `packaging` required.
- **R8. The recipes repeat each other.** Accepted: they are examples of use, each standalone. The repetition shrinks
  once dataset names default to table names (step 5).
- **R9. The rules tests name one file** (`tests/test_module_rules.py`:16 and :22). Step 1 turns them into rules
  over the package.
- **R10. Reads are sequential.** Out of scope: measure first (live-validation 01).

## Decisions

Settled on 2026-12-04.

**Structure.** One package, `dss_inventory`, organised by area. Two areas: node and code envs. No next area is
planned. Areas do not depend on each other: nothing passes from one to another, so they run in any order and can be
left out.

**Interface.**

```python
import dataiku
import dss_inventory as inv

client = dataiku.api_client()
inventory = inv.read_node(client, "design-dev", [inv.Node(), inv.CodeEnvs(languages=["PYTHON"])])
inventory["codeenv_packages"]  # a DataFrame, fixed columns, also when empty
inventory["inventory_errors"]  # error rows of every area read

merged = inv.Inventory.concat([inventory_a, inventory_b])
inv.write_dss_datasets(merged)  # each table to the dataset of the same name, or a dict
inv.write_excel(merged, dataiku.Folder("reports"), sub_path=run_date)

inv.codeenvs.read_one(client, "cdp-std-py310-2026q4")
inv.codeenvs.views.find_package(merged["codeenv_packages"], "pandas")
```

An area is an object with a `name`, its `tables`, `read(client, node_label) -> Inventory` and
`views(inventory) -> {name: DataFrame}`. Options are arguments of its constructor. An `Inventory` keeps the
schema of each of its tables and the areas that filled them, so `concat` keeps every column and the writers add each
area's views.

**Tables.** Area tables carry their area's prefix; the two shared ones are `inventory_*`:

| Table | Columns | Change from today |
|---|---|---|
| `codeenv_packages` | as `packages` | name only |
| `codeenv_configs` | as `configs` | name only |
| `codeenv_permissions` | as `permissions` | name only |
| `inventory_nodes` | `node`, `node_type`, `default_python_env` | from `nodes`; filled by the node area |
| `inventory_errors` | `node`, `area`, `object`, `error` | from `errors`; `object` is empty or e.g. `PYTHON/legacy` |

**Failures.** The library absorbs only the failure of one object: an env that cannot be read or parsed is an error
row and its area goes on (ADR 0001). Anything bigger raises `AreaReadError`, naming the node and the area: a refused
area listing, or any refused call of the node area. There is no check that a node can be reached, and `read_node`
stops at the first area that raises. What a raised error means is the caller's decision;
`Inventory.from_error(node_label, area, error)` records one as rows (the area's tables, empty, one error row, and a
nodes row with the label only when the area is the node area).

**Runtime.** pandas and `packaging` are required; `openpyxl` stays optional (the workbook only). Python 3.9, pandas
1.3.5 to 2.2. The library never imports `dataikuapi`, and imports `dataiku` only inside `write_dss_datasets`.

**Callers.** The recipes are examples of use, not the library: `examples/dss/`, run whole by the tests. The node
list, the secrets and the clients stay in them (ADR 0002 unchanged); the project variable becomes `inventory_nodes`.
`scripts/` stays developer tooling.

**Deployment.** Copy `src/dss_inventory/` by hand into the project library (`lib/python/`); the package stays near
ten files for that reason. `scripts/build_installer.py` is deleted. A plugin is reconsidered only if the inventory
runs on a schedule for the whole platform.

**Interface change.** The public interface breaks now, with no compatibility layer: `codeenv_inventory`,
`CodeEnvFrames`, `get_all_code_env_frames` and `get_code_env_frames` go.

**Vocabulary.** Area: one part of a node the inventory reads. Inventory: widened from code envs to every area. Audit:
judging an inventory, through checks that produce findings. The checks layer is a direction only: facts (areas) and
judgements stay apart, and `requested_issues()` stays a code env view.

## Layout

```
src/dss_inventory/
    __init__.py          the interface
    inventory.py         Table, Inventory, the shared tables, errors and error rows
    outputs.py           write_dss_datasets, write_csv_files, write_excel; a local path or a managed folder
    node.py              the node area: inventory_nodes
    codeenvs/
        __init__.py      the code env area: CodeEnvs, read_one
        requirements.py  requested and freeze lines, versions, markers, conda
        rows.py          definition shapes, configs, packages and permissions rows, package statuses
        build_logs.py    banners, outcome, time zone offset, spec changed (ADR 0003)
        views.py         find_package, package_matrix, version_spread, requested_issues
examples/dss/recipe_inventory.py         a node list read from the project variable inventory_nodes
examples/dss/recipe_inventory_local.py   the node running the recipe
```

## Migration plan

One commit per step on one branch, each passing `uv run scripts/check.py`, docs moved with the code.

0. Commit this spec on `local-node-recipe`, merge it into `master`, branch off.
1. **Pure move.** The module split into the layout above with today's names and behaviour; tests, recipes and
   scripts import `dss_inventory`; the rules tests cover the package; `build_installer.py` deleted. The CSV files
   written from the fake client and the 13.4.4 fixtures match byte for byte before and after. ADR 0004.
2. **Interface break.** `Table`, `Inventory`, `read_node`, the `Node` and `CodeEnvs` areas, `from_error`,
   `AreaReadError`, the new table names and the `inventory_errors` columns, default dataset names, `Protocol`s at the
   DSS seams. README, CODING_STANDARDS.md, GLOSSARY.md and ADR 0001 rewritten.
3. **Node area.** `inventory_nodes` gains `node_type`; a refused call raises instead of leaving an empty cell and an
   error row.
4. **`packaging` required.** The fallback version comparison and its tests go.
5. **Examples.** The recipes move to `examples/dss/`, use the new interface and the project variable
   `inventory_nodes`; README "Use it in DSS" describes the manual copy.

Live-validation 01 to 03 do not depend on the move. Run 04, deploying the recipe, after step 5.

## Testing Decisions

- The interface is the test surface: tests go through `read_node`, an area's `read` or `read_one` with the fake
  client. The parsing modules are internal seams with their own tests.
- The rules tests (AST) cover the package: outside pandas and `packaging`, only the standard library at load time;
  `dataiku` only inside `write_dss_datasets`; never `dataikuapi`; every entry point calls `logging.basicConfig`;
  README tables match the status and outcome constants.
- The Python 3.9 and pandas 1.3.5 runs stay.
- Replace, don't layer: a test made redundant by a test at the new interface is deleted.

## Out of Scope

- A next area (projects, users and groups, connections, plugins, licensing) and the checks layer.
- Bug fixes and new columns in the code env tables.
- Conda: wontfix (CODING_STANDARDS.md).
- Parallel reads (R10).
- The plugin.
- Automation-node payload shapes: live-validation 02.

## Further Notes

- Client source read for this spec (`dataikuapi` 13.2.4 in `.venv`): `DSSClient.get_instance_info()` calls
  `GET /instance-info` and exposes `node_type` (DESIGN, AUTOMATION or DEPLOYER). Not called on a live node: whether
  it needs admin rights is to check (live-validation 02).
- The three 13.4.4 fixture envs (Python 3.9, core package set `PANDAS22`) all have `packaging==26.3` installed, the
  one created with no requested package included: `packaging` comes with DSS's core packages there. To check on
  13.2.4 (live-validation 01).
- Both interpreters CDP offers are past their upstream end of life on 2026-12-04: Python 3.9 since October 2025
  (PEP 596), 3.10 since October 2026 (PEP 619).
