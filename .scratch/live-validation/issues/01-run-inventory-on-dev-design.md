# Run the inventory on the dev Design node and compare with the DSS UI

Status: ready-for-human

The inventory has only run against fakes and a faked HTTP layer. Run it once on a real node:

    $env:DKU_DSS_URL = "https://<dev design node>:<port>"
    $env:DKU_API_KEY = "<admin or 'Manage all code envs' key>"
    uv run python scripts/run_against_node.py --node-label design-dev

Then pick three or four envs (one Python 3.9, one 3.10, one with a URL or editable requirement, one never built)
and compare `output/design-dev/` with the DSS UI: *Requested packages* and *Actually installed packages* tabs,
owner and permissions.

Then check the build columns of `codeenv_configs` on the same envs, as they were checked on DSS 13.4.4 only
(`.scratch/codeenv-build-dates/spec.md`): in each env's *Logs* tab, the build logs are named `createPythonEnv.log`
and `updateEnvAccordingToSpec.log`, and their step banners read `* <title>`, `*`, `* <AC:user:...> at
YYYY/MM/DD HH:MM:SS.mmm`. Compare `last_build_outcome` with the env's latest update in the UI (one env with a
failed update if there is one), `spec_changed_since_build` with an env saved but not updated, and
`last_rebuild_date` with a known rebuild. Note the largest `updateEnvAccordingToSpec.log` size (the `totalSize` of
`scripts/dump_code_env_raw.py`'s `.logs.json`): the library downloads it whole, once per env and run.

Then check that `packaging` is installed in every code env a recipe may run the inventory in: the library imports it
at load time since the package restructuring. On 13.4.4 it comes with DSS's core packages (`packaging==26.3` in
`actualPackageList`, even in an env with nothing requested); `codeenvs.find_package(inventory["codeenv_packages"],
"packaging")` lists the envs that lack it. Also note `node_type` in `inventory_nodes` (`DESIGN` expected).

Human only: needs network access to the node and an API key.

Done when: every compared env matches the UI, or each difference is written up here under `## Comments` (one
line per difference, with the env name and what DSS shows), ready to become a bug issue.
