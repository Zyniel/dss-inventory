# Dump raw code env definitions from an Automation node

Status: ready-for-human

The payload shapes of Automation nodes are assumed, never seen (CLAUDE.md, "DSS payload facts", Assumed):
`versions[]`, `currentVersion`, `noVersion`, `containerConfs`, user permission entries, R lists.

    $env:DKU_DSS_URL = "https://<dev automation node>:<port>"
    $env:DKU_API_KEY = "<admin key>"
    uv run python scripts/dump_code_env_raw.py --node-label automation-dev --env <name>

Dump at least: one versioned env (several bundles deployed), one single-version env, one plugin env, one R env,
and one env with a permission granted to a single user. Files land in `output/raw/` (git-ignored).

On this node and on the dev Design node, also look at the `codeEnvs` block of the general settings
(`client.get_general_settings().get_raw()["codeEnvs"]`, admin key). The inventory reads `defaultPythonEnv` and
takes a missing, null or empty value as the built-in env: check that, and note the key of R's default env.

Human only: needs network access to the node and an API key.

Done when: the dumps exist, anonymised (owner, user and group names, internal hosts replaced), copied to
`tests/fixtures/raw/<lang>__<env>.json`.
