# Deploy the recipe on the dev Design node

Status: ready-for-human
Blocked by: 01

Follow README.md, "Use it in DSS": copy the package into the project library, create the recipe with its five
dataset outputs, set the project variable `codeenv_inventory_nodes`, store each remote node's API key as a user
secret, run the recipe. The recipe has not run in DSS since the node list moved to a project variable.

Start with the node running the recipe alone (`"url": null`), then add the other nodes one by one.

Human only: needs DSS access, user secrets and recipe runs.

Done when: the recipe runs on all listed nodes, and `inventory_errors` holds only rows that are understood
(written up here under `## Comments`).
