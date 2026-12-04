# Build metrics come from the code env logs

The platform team asked for a "latest update date" (the Save of an env's settings) and a "rebuild date". DSS
records no save date: on a live 13.4.4 node, `desc.versionTag` kept its creation value after saves from the API and
from the UI, and the audit trail, which does log saves, is served by the API only as its last 1,000 lines. What DSS
records is the creation (`desc.creationTag`, in the definition) and every build attempt (in the env's logs). So the
creation columns of `configs` come from the definition, and the build columns (latest build date, actor and
outcome, last rebuild date, "spec changed since build") come from the env's build logs: their dates in
`list_logs()`, and the text of the latest one from `get_log()`. "Changed and not built", what a save date was
meant to show, is the current requested and mandatory lists compared with the list the latest build logged.

The log text is not a documented format. It is parsed anyway, because nothing else holds this information, and
kept safe by these rules:

- Only Python envs of Design nodes have their logs read, the only ones whose logs were seen. Automation-node and
  R envs get empty build columns, with no error row.
- A cell is left empty rather than guessed: no build log, a rebuild time whose time zone offset cannot be told.
- A log that cannot be read or holds no recognisable step banner keeps the env's rows and adds an `errors` row
  (ADR 0001).
- The tests run on the exact bytes a live node served (`tests/fixtures/dss-13.4.4/`), not on hand-written logs.

## Considered options

- **The audit trail** (`admin-code-env-save`, `admin-code-envs-update`): has saves and their authors, but the API
  serves only its last 1,000 lines, shared with every other event of the node, so older saves are lost.
- **`desc.versionTag`**: named like a save date, but never moves.
- **`isUptodate`** in the env list: false on every env, even right after a successful build.
- **pip's `ERROR:` lines for the outcome**: pip also prints them in some successful installs. The outcome uses
  the step banners instead: a failed install stops before DSS lists the installed packages.

## Consequences

- Up to three API calls per env instead of one: the definition, the log list, the latest build log in full (the
  13.2.4 client has no tail option). The update log grows with every build; its size on CDP is to be measured
  (`.scratch/live-validation/issues/01-run-inventory-on-dev-design.md`).
- Banner times are in the server's time zone. The offset is the gap between the log's last write (UTC) and its
  last banner, rounded to 15 minutes; a rebuild and a later build on opposite sides of a daylight saving change
  come out one hour off.
- A DSS upgrade that changes the banner format turns into error rows naming the log, not wrong values.
