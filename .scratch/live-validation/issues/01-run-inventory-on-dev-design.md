# Run the inventory on the dev Design node and compare with the DSS UI

Status: ready-for-human

The inventory has only run against fakes and a faked HTTP layer. Run it once on a real node:

    $env:DKU_DSS_URL = "https://<dev design node>:<port>"
    $env:DKU_API_KEY = "<admin or 'Manage all code envs' key>"
    uv run python scripts/run_against_node.py --node-label design-dev

Then pick three or four envs (one Python 3.9, one 3.10, one with a URL or editable requirement, one never built)
and compare `output/design-dev/` with the DSS UI: *Requested packages* and *Actually installed packages* tabs,
owner and permissions.

Human only: needs network access to the node and an API key.

Done when: every compared env matches the UI, or each difference is written up here under `## Comments` (one
line per difference, with the env name and what DSS shows), ready to become a bug issue.
