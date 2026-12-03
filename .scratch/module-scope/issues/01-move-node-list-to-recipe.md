# Move the node list out of the module, into the recipe

Status: ready-for-agent

The module inventories the code envs of the node behind the client it is given; it then shapes, merges and writes
the results. Choosing which nodes to read, their URLs and API keys, and building their clients is the caller's
job. The node list (`NodeSpec`, `read_node_list`) is recipe configuration that crept into the module in 210a66a.
Decided in a grilling session on 2026-12-03; vocabulary in `GLOSSARY.md` (node, node list, local and remote node).

## Decisions

- **Moves to `dss/recipe_codeenv_inventory.py`:** `NodeSpec`, `read_node_list`, `read_node_spec`,
  `optional_text`, `NODE_LIST_VARIABLE`, `NODE_KEYS`, `NODE_LIST_EXAMPLE` and `NodeListError`. Same names, same
  behaviour, same messages.
- **`NodeListError`** becomes `class NodeListError(ValueError)` in the recipe, no longer derived from
  `CodeEnvInventoryError` (the base of the errors the module raises).
- **Every check stays:** not a list, missing label, unknown keys, `secret` without `url` and the reverse, `url`
  not starting with `http(s)://`, duplicate labels. An invalid node list still fails the job (ADR 0001).
- **Stays in the module:** `node_label` and the `node` column, `DEFAULT_NODE_LABEL = "local"`, `NodeReadError`,
  `CodeEnvFrames.concat`, `error_frames`, and the docstring line saying a `dataikuapi.DSSClient` works too.
- **Tests:** `tests/test_recipe.py` runs the whole recipe with `runpy.run_path`, with fake `dataiku` and
  `dataikuapi` modules built on `FakeClient`. The node-list cases move there as recipe runs that fail with
  `NodeListError`; end-to-end runs cover two nodes with an unreachable remote node (error row, four datasets
  written) and a missing user secret (job fails). No `if __name__ == "__main__"` guard: how DSS runs a recipe
  is not checked, and a false guard would make the recipe do nothing.
- **Recorded in:** a CLAUDE.md hard constraint (no node list in the module), ADR 0002, and the public API section
  of CODING_STANDARDS.md (no `read_node_list`, no `NodeListError`).

## Done when

- `src/codeenv_inventory.py` has no node-list code; the recipe has it, unchanged in behaviour.
- The node-list tests live in `tests/test_recipe.py` and run the recipe; `tests/test_codeenv_inventory.py` has none.
- `dist/create_codeenv_inventory.sh` is rebuilt.
- `uv run scripts/check.py` passes.

## Comments

2026-12-03: implemented in the session that decided it. The node list now lives in the recipe, and
`tests/test_recipe.py` runs the recipe against `FakeDSS` (14 tests). `dist/` was rebuilt (it is git-ignored),
and the full `check.py` passes on 3.10, on 3.9 and on 3.9 with pandas 1.3.5. Not committed yet.
