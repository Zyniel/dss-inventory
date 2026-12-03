# The module reads one node through a client it is given; the node list belongs to the recipe

The module inventories the code envs of whatever node the `client` passed to it points at, then shapes, merges
and writes the results. Which nodes to read, their URLs and API keys, and how to build their clients are the
caller's business: the DSS recipe keeps the node list (`NodeSpec`, `read_node_list`, the project variable
`codeenv_inventory_nodes`) next to the user secrets and `client_for`. This extends the earlier removal of the CLI
and the client factory: the module has no notion of a local or remote node.

## Considered options

- **Node list in the module** (210a66a to 2026-12-03): importable and unit-tested as it was, but it made the
  module know about project variables, URLs and user secrets, which no other caller (notebooks, scripts) uses.
- **A second library file next to the module**: still testable on import, but one more file to copy into
  `lib/python/` and into the installer, for code only the recipe runs.

## Consequences

- The recipe is tested by running it whole (`tests/test_recipe.py`, `runpy` with fake `dataiku` and `dataikuapi`
  modules), which also covers its wiring: secrets, clients, the per-node `NodeReadError` catch.
- `NodeListError` is a recipe error (`ValueError`), not a `CodeEnvInventoryError`.
- The module's default node label stays `"local"`: a caller that builds a client for another node passes its label.
