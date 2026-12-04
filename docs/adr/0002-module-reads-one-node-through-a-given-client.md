# The module reads one node through a client it is given; the node list belongs to the recipe

The library (the module until 2026-12-04, now the `dss_inventory` package) inventories whatever node the `client`
passed to it points at, area by area, then shapes, merges and writes the results. Which nodes to read, their URLs and API keys, and how to build their clients are the
caller's business: the DSS recipe keeps the node list (the project variable `inventory_nodes`, named
`codeenv_inventory_nodes` until 2026-12-04, and its checks) next to the user secrets and the clients it builds. This extends the earlier removal of the CLI and the
client factory: the module does not choose nodes, it reads the one its client points at.

## Considered options

- **Node list in the module** (210a66a to 2026-12-03): importable and unit-tested as it was, but it made the
  module know about project variables, URLs and user secrets, which no other caller (notebooks, scripts) uses.
- **A second library file next to the module**: still testable on import, but one more file to copy into
  `lib/python/` and into the installer, for code only the recipe runs.

## Consequences

- The recipe, an example of use in `examples/dss/` since 2026-12-04, is tested by running it whole
  (`tests/test_recipe.py`, `runpy` with fake `dataiku` and `dataikuapi` modules), which also covers its wiring:
  secrets, clients, the per-area `AreaReadError` catch.
- An invalid node list raises a recipe error (a `ValueError`), not an `InventoryError`.
- `read_node` and the areas take the node label from the caller; `codeenvs.read_one` keeps the default label
  `"local"`, so a caller that builds a client for a remote node passes its label.
