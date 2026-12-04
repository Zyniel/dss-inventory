# Partial inventory: read errors become rows, everything else fails the job

The inventory reads every code env of up to 15 DSS nodes, and the payload shapes of Automation nodes are still
assumed. A code env that cannot be read or parsed, or a node that cannot be reached, becomes a row in
`codeenv_errors` and the run continues: a partial inventory that lists its gaps is more useful than none. This
deliberately departs from the engineer guide's "fail fast" rule (`claude-setup/dataiku-python-engineer.md`, section 5),
so the exception is kept narrow: setup errors (a missing user secret, an invalid node list) and bugs outside the
per-env read and parse fail the job, so a misconfiguration cannot hide behind a successful run.

## Considered options

- **Catch everything per node** (the first version): a wrong secret name turned a whole node into one error row
  while the job showed success.
- **Fail fast everywhere** (the guide's default): one unexpected env on one node would block the inventory of all
  nodes.

## Consequences

- A bug in the payload parser shows up as error rows, not as a failed job: `codeenv_errors` is the table to watch,
  and its rows carry the exception type and message.
- A node that rejects the API key (wrong key in the user secret, or missing rights) is a node that cannot be read:
  an error row, not a failed job. Telling a rejected key apart would rely on HTTP statuses that `dataikuapi`
  13.2.4 does not expose (its `DataikuException` keeps only the DSS error type and message). A missing secret
  still fails the job.
- The local-node recipe (`dss/recipe_codeenv_inventory_local.py`) reads a single node, so its `NodeReadError`
  fails the job: there is no other node to inventory, and on the node running the recipe an unreadable env list
  points to a setup problem (missing rights). An env that cannot be read or parsed is still an error row there.
- A broad `except Exception` that does not re-raise carries `# noqa: BLE001 - <reason>` (ruff rule BLE is enabled
  for this). One that re-raises, wrapping the DSS error with the node and env named, needs no `noqa`: ruff does
  not flag it.
