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
- Every broad `except Exception` carries `# noqa: BLE001 - <reason>` (ruff rule BLE is enabled for this).
