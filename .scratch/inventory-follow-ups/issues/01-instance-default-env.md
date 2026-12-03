# Show the node default env of each node

Status: resolved

CLAUDE.md lists a verified fact that nothing uses yet: the node default env for Python lives in the general
settings at `codeEnvs.defaultPythonEnv`. The inventory does not read it, so it cannot answer "which nodes still give
their projects the built-in env?", the check the platform team needs while rolling out the standard env.

Found by the code review of 2026-12-03 (Spec axis, open question). Grilled on 2026-12-03; the terms are in
GLOSSARY.md (node default env, built-in env).

## Agent Brief

**Category:** enhancement
**Summary:** a `nodes` table with one row per node, naming the node's default Python env.

**Current behavior:**
`get_all_code_env_frames` reads the code env list and each env. Nothing reads the general settings, and the
results have four tables: packages, configs, permissions, errors.

**Desired behavior:**
- A fifth table, `nodes`, with the columns `node` and `default_python_env`, one row per node in the run:
  - the code env's name when the node has a default set;
  - `BUILTIN` when it has none (missing key, null or empty string);
  - empty (None) when the value is unknown.
- `get_all_code_env_frames` reads the general settings once per node (`client.get_general_settings().get_raw()`,
  admin rights needed). When that fails, or the value has an unexpected shape, the node's `nodes` row stays empty
  and `errors` gets one node-level row (empty `env_lang` and `env_name`) saying the node default env could not be
  read and that it needs admin rights. The rest of the node is still read (ADR 0001).
- `error_frames(node_label, error)` (a node that could not be reached) also gives the node an empty `nodes` row.
- `get_code_env_frames` (one env) does not read the general settings: its `nodes` table is empty.
- `configs` does not change.
- The recipe writes the table to a required fifth output dataset, `codeenv_nodes`.

**Key interfaces:**
- `DATASET_COLUMNS["nodes"]`: `node`, `default_python_env`.
- `CodeEnvFrames.nodes`: a fifth DataFrame, merged by `CodeEnvFrames.concat`, written by
  `write_dss_datasets`, `write_csv_files` and `write_excel` like the other datasets.

**Acceptance criteria:**
- [ ] A node with a default set, with none set, and with unreadable general settings each give the expected
  `nodes` row; the unreadable case also gives one node-level `errors` row and still fills `configs`.
- [ ] An unreachable node merged with `CodeEnvFrames.concat` keeps its `nodes` row with an empty value.
- [ ] `get_code_env_frames` leaves `nodes` empty.
- [ ] The recipe writes `codeenv_nodes`; README "Use it in DSS", the recipe docstring, the module docstring and
  CODING_STANDARDS.md (public API, data model) list five datasets.
- [ ] `uv run scripts/check.py` passes.

**Out of scope:**
- Each project's own code env choice (per project, so usage data: the README promises no usage lookup).
- R: the key of R's default is unverified. Check it with the live-node dumps (live-validation issue 02).
- A check for a node default env that names a code env missing from the node (a join of `nodes` with `configs`
  shows it).
