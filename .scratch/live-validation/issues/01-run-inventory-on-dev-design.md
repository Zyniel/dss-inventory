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
at load time since the package restructuring. It is not a core package: on 13.0.0 and 13.4.4 it comes with Jupyter
support (`ipykernel==6.23.3`) and with the built-in env (see Comments); check that 13.2.4 is the same, and
`codeenvs.find_package(inventory["codeenv_packages"], "packaging")` lists the envs that lack it. Also note
`node_type` in `inventory_nodes` (`DESIGN` expected).

Human only: needs network access to the node and an API key.

Done when: every compared env matches the UI, or each difference is written up here under `## Comments` (one
line per difference, with the env name and what DSS shows), ready to become a bug issue.

## Comments

2026-12-04, before the CDP node: the package (branch `dss-inventory-package`, e254b5c) and `dataikuapi` 13.2.4,
run with `scripts/run_against_node.py` and an admin key against local Docker DSS Design nodes
(`dss-docker-bootstrap`). DSS 15.2.0 was not reachable from the host and was skipped.

- **13.4.4** (3 Python 3.9 envs, `PANDAS22`, Jupyter support): 145 package rows, 6 permission rows, no error.
  `inventory_nodes`: `DESIGN`, `BUILTIN`. Range specifiers (`numpy>=1.26,<2`, `plotly>=5.20,<6`) come out `OK`,
  which only `packaging` can check. Build columns as in the probe history: `test-codeenv` rebuilt at 12:32:55 UTC,
  last build 12:33:03, `SUCCESS`, and `spec_changed_since_build` true with its requested `test` never built
  (`NOT_INSTALLED`). Against the old module's run of 2026-12-03 22:47 on the same node, every row and value is the
  same except what changed on the node since (`test` requested, `wcwidth` 0.9.5 -> 0.9.6 after the rebuild).
- **13.0.0** (fresh, no code env): runs with no error; `inventory_nodes`: `DESIGN`, `BUILTIN`; the code env tables
  are empty, so nothing of that area was checked.
- **`packaging` is not a core package.** The core lists (`minimal-requirements-PANDAS13/PANDAS22-noconda.txt`) are
  pandas, numpy, python-dateutil, pytz, urllib3 and requests, on both versions. `packaging` comes in through
  `ipykernel==6.23.3`, which Jupyter support installs for PYTHON39 and PYTHON310 on both versions (`pip show
  packaging` in the 13.4.4 envs: required by ipykernel). The built-in env has it: 24.0 on 13.0.0, 24.2 on 13.4.4.
  So a recipe running the inventory in a code env without Jupyter support fails at import unless `packaging` is
  requested. README and the example recipes now say where to run it.
