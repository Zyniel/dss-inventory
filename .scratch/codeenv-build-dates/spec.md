# Creation, build and rebuild metrics in the code env inventory

Status: ready-for-agent

## Problem Statement

The platform team cannot tell from the inventory how fresh a code env is: when it was created, when DSS last tried
to build it, whether that build worked, when it was last rebuilt from scratch, or whether someone changed its
requested list without building it since. Today the answers are spread over each env's page in the DSS UI, one env
and one node at a time, across 15 nodes.

The request was for a "latest update date" (the Save on the env's settings page) and a "rebuild date". A probe on a
live node (2026-12-04, see Further Notes) showed that DSS records no save date: `desc.versionTag` keeps its
creation value after saves from the API and from the UI, and the audit trail, which does log saves, is served by the
API only as its last 1,000 lines. What DSS does record is the creation (in the definition) and every build attempt
(in the env's logs). The question a save date was meant to answer, "was the list changed and not built?", can be
answered by comparing the current requested list with the list the latest build installed.

## Solution

Seven columns are added at the end of the `configs` dataset, for every code env the inventory reads:

| Column | Meaning |
|---|---|
| `created_date` | when the env was created |
| `created_by` | who created it |
| `last_build_date` | when the latest build attempt ended: the creation build, an update or a rebuild, failed or not |
| `last_build_by` | who started the latest build attempt |
| `last_build_outcome` | `SUCCESS` or `FAILED` |
| `last_rebuild_date` | when the env was last rebuilt from scratch; empty if never |
| `spec_changed_since_build` | whether the requested list changed since the latest build attempt |

Dates are in UTC. The module fills the columns, so both recipes, the notebook API, the CSV files and the Excel
workbook get them. Reading them costs at most two more API calls per env (its log list, then one log), on top of
the one that reads its definition.

## User Stories

1. As a platform team member, I want each env's creation date and creator, so that I can tell old envs from new
   ones and know whom to ask about an env.
2. As a platform team member, I want the date of each env's latest build attempt, so that I can find envs that
   have not been built for months (before a platform upgrade, or before a security fix in a dependency).
3. As a platform team member, I want failed attempts to count as build attempts, so that an env someone tried and
   failed to update does not look untouched.
4. As a platform team member, I want to know whether the latest build attempt succeeded, so that I can list the
   envs left broken by a failed update without opening each one.
5. As a platform team member, I want to know who started the latest build (a user's login, or the API key a
   script used), so that I know whom to ask about a failure.
6. As a platform team member, I want the date of the last deliberate rebuild, so that I can check which envs
   follow the rebuild schedule of the standard env proposal.
7. As a platform team member, I want an env that was never rebuilt to show an empty rebuild date rather than its
   creation date, so that "never rebuilt" stays visible.
8. As a platform team member, I want a flag on envs whose requested list changed since their latest build
   attempt, so that I can find saves that were never built.
9. As a platform team member, I want a comment-only edit not to set that flag, so that the flag means "the env
   would install something different".
10. As a platform team member, I want a change of core package set or Jupyter support to set that flag, so that
    every settings change that needs a build shows up.
11. As a platform team member, I want all dates in UTC, whatever the timezone of each DSS server, so that dates
    from different nodes compare directly.
12. As a platform team member, I want the new columns in the Excel workbook and the CSV files, so that I can
    filter and sort on them without DSS.
13. As a DSS project designer, I want the dates stored as dates in the `codeenv_configs` dataset, so that DSS
    recipes and charts can filter and sort on them.
14. As a platform team member, I want an env whose logs cannot be read to keep its other rows and get an error
    row naming it, so that one unreadable log does not hide the rest of the inventory.
15. As a platform team member, I want the log-based columns left empty where the inventory cannot read them
    reliably (Automation nodes, R envs, envs DSS never built), so that an empty cell means "unknown" and never a
    guess.
16. As a notebook user, I want `get_code_env_frames` for one env to return the same columns as the all-envs
    call, so that both calls describe an env the same way.
17. As a recipe maintainer, I want no new setting in either recipe, so that existing recipes get the columns by
    updating the module alone.
18. As a reviewer, I want README, glossary, coding standards, `CLAUDE.md` and the module docstring to describe
    the new columns, their sources and the extra API calls, so that no document still claims one API call per env.
19. As the person running the live validation, I want the 13.2.4 check written into the live-validation issue,
    so that the facts verified on 13.4.4 get checked on the CDP version.

## Implementation Decisions

### Columns

- **`CONFIG_COLUMNS` gains seven columns at its end, in this order:** `created_date`, `created_by`,
  `last_build_date`, `last_build_by`, `last_build_outcome`, `last_rebuild_date`, `spec_changed_since_build`.
  `raw_desc_json`, when asked for, stays the last column. `packages`, `permissions`, `nodes` and `errors` don't
  change.
- **Types.** The three date columns hold naive UTC timestamps (`datetime64[ns]`, no timezone: Excel rejects
  timezone-aware datetimes, and DSS reads naive datetimes as UTC), `NaT` when unknown, and keep that type when
  every value is missing and when the frame is empty. `spec_changed_since_build` is a boolean, or empty when
  unknown. The other three are text, empty when unknown.
- **Outcome values are constants** `BUILD_OUTCOME_SUCCESS = "SUCCESS"` and `BUILD_OUTCOME_FAILED = "FAILED"`,
  defined by one comment block (header line naming the column and the function that sets them, one row per
  value), as the coding standards require. README defines both values in a table, in the same words.

### Sources (verified on DSS 13.4.4, Design node)

- **Creation:** `desc.creationTag.lastModifiedOn` (epoch milliseconds) and `desc.creationTag.lastModifiedBy.login`
  of the definition the module already reads. They are looked up with the module's usual order (version desc,
  env desc, top level), so an Automation env gets them wherever its tags turn out to live. No extra call.
- **Log list:** `client.get_code_env(lang, name).list_logs()`. Each entry has `name`, `lastModified` (epoch ms,
  UTC), `totalSize` and more. The two build logs are `createPythonEnv.log` (the creation build, written once) and
  `updateEnvAccordingToSpec.log` (every update and rebuild, appended at each attempt, never overwritten). Any
  other log name is ignored.
- **`last_build_date`:** the later `lastModified` of the two build logs.
- **The latest build log** is the update log when it exists, otherwise the creation log. The module downloads it
  with `get_log(name)` (full text; the 13.2.4 client has no tail option). At most two extra calls per env.
- **Log text format.** Each step of a build opens with a banner:

  ```
  *
  * install packages
  *
  * <AC:user:admin> at 2026/12/03 15:22:57.703
  *
  * command : ...
  ```

  The step title is the `* <title>` line two lines above the `* <AC:...> at ...` line. Titles seen:
  `create empty env`, `install packages`, `list packages`, `install jupyter support`, `clear environment`. In the
  update log, each attempt first writes `Installing from Pip requirements:` followed by the exact list it is about
  to install (the env's requested list, then DSS's mandatory list), before its `install packages` banner. A
  rebuild writes `clear environment` and `create empty env` banners before that list.
- **`last_build_by`:** the actor of the latest build log's last banner: the login for `AC:user:<login>`,
  `api:<key id>` for `AC:api:<key id>` (the key's id, not its secret). `created_by` is the plain login from the
  creation tag.
- **`last_build_outcome`:** `SUCCESS` when a `list packages` banner follows the last `install packages` banner of
  the latest build log, `FAILED` otherwise. A failed install stops before DSS refreshes the installed list, and
  pip's `ERROR:` lines cannot be trusted because pip also prints them in some successful installs. In the update
  log this is the same as asking whether the text after the last `Installing from Pip requirements:` has a
  `list packages` banner; stated with banners, the rule also covers an env that only has its creation log.
- **`last_rebuild_date`:** the time of the update log's last `clear environment` banner; empty when there is
  none, or when the env only has its creation log.
- **Banner times are server-local, with no timezone.** The module works out the offset per env: the gap between
  the latest build log's `lastModified` (UTC) and the time of its last banner, rounded to the nearest 15 minutes.
  The last step runs for well under a second, so a gap more than 5 minutes away from a multiple of 15 minutes
  means the offset cannot be trusted, and `last_rebuild_date` is left empty. A rebuild and the latest build on
  opposite sides of a daylight-saving change come out one hour off; accepted.
- **`spec_changed_since_build`:** compares the current requested list (`specPackageList`) followed by the
  mandatory list (`mandatoryPackageList`, read from the definition) with the list after the update log's last
  `Installing from Pip requirements:`. Both sides go through `clean_lines` (comments, inline comments and blank
  lines dropped) and are compared as sorted lists: order doesn't count, the rest of each line is compared as
  text. The comparison is with the latest attempt, failed or not; `last_build_outcome` reports failures. An env
  whose latest build log is the creation log only had its mandatory packages installed: the flag is true when its
  requested list has at least one line. The probe matched the logged list with requested plus mandatory lines on
  all three envs of the node.

### Which envs get log-based columns

- **Only Python envs with the Design definition shape** (one block, no `versions`, `currentVersion` or
  `noVersion`) have their logs read. Automation-shaped envs and R envs make no extra call: their log names are
  unverified, so `last_build_*`, `last_rebuild_date` and `spec_changed_since_build` stay empty, with no error row.
  `created_date` and `created_by` are filled for every env whose definition has a creation tag.
- **An env with neither build log** (an external env, or one DSS never built) gets empty log-based columns and no
  error row.

### Errors (ADR 0001)

- **A log list or log that cannot be read** (`DataikuException`, a `requests` error, anything the client raises)
  leaves the env's rows in place with empty log-based columns, and adds one `errors` row naming the node, language
  and env, with the cause (for example "Cannot read the build logs: <type>: <message>").
- **A build log with no recognisable banner** does the same, with an error row saying which log was not
  recognised. A banner with an actor or date in an unexpected form counts as not recognised.
- **Both `get_all_code_env_frames` and `get_code_env_frames`** follow these rules. `get_code_env_frames` still
  raises `CodeEnvReadError` when the definition itself cannot be read; an unreadable log is not an unreadable env.
- The broad `except` around the log read carries `# noqa: BLE001 - <reason>`, like the other per-env reads.

### Docs and files that move with the code

- **README:** the new columns (configs row of the DataFrames table), the outcome values table, dates in UTC,
  "one API call per code env" becomes "up to three", and the rights note (the log calls are assumed to need the
  same right as reading the env; tested with an admin key only).
- **Module docstring:** the "one GET per code env" line and the configs description.
- **`CODING_STANDARDS.md`:** a data model bullet: dates are naive UTC, and log-based columns are empty where the
  logs are not read or not recognised.
- **`GLOSSARY.md`:** **Build** (an attempt to install an env's requested list: the creation build, an update or a
  rebuild, failed attempts included) and **Rebuild** (a build that first deletes the env, "Rebuild env" in DSS),
  each with _Avoid_: "update" (DSS's button name for a build) and "save date" (DSS records none).
- **`CLAUDE.md`, DSS payload facts:** a "Verified on a live DSS 13.4.4 Design node" list (creation tag, log list
  fields, build log names, appended update log, banner format, logged requested list, no save date), and the
  "Assumed" list gains: the same on 13.2.4, Automation and R logs, rights of a non-admin user, container image
  builds in the update log.
- **ADR 0003:** "Build metrics come from the code env logs": why the logs and not the definition (no save date in
  DSS), why the log text is parsed despite being an undocumented format, and what keeps that safe (empty cells and
  error rows, never a guess; fixtures from a real node).
- **`.scratch/live-validation/issues/01-run-inventory-on-dev-design.md`:** add the check on a 13.2.4 node (log
  names, banner format, outcome and change flag against the UI) and the size of the largest update log.
- **`scripts/dump_code_env_raw.py`** keeps its extension from the investigation (log lists and the env list) and
  is committed with this feature.
- **Recipes:** no change.

## Testing Decisions

- **Seam: the public readers** `get_all_code_env_frames` and `get_code_env_frames`, through `FakeClient` in
  `tests/fakes.py`. `FakeCodeEnv` gains `list_logs()` and `get_log(name)`, each able to fail like `get_settings()`
  does today. A good test checks the `configs` values a reader gets, not how the log was parsed.
- **Fixtures from the real node:** the probe's definitions and logs (`output/probe/`, git-ignored), anonymised
  (API key id replaced; the login `admin` can stay), copied under `tests/fixtures/`. They cover a successful
  update, a rebuild, a failed update, a creation-only env, and a requested list with comments.
- **Cases to cover:**
  - creation columns from the creation tag, also on an Automation-shaped env;
  - `last_build_date` is the later of the two logs' `lastModified`, as a naive UTC timestamp;
  - outcome `SUCCESS` after an update, `FAILED` after a failed one, and `SUCCESS` again after a later success;
  - `last_build_by` for a user and for an API key;
  - `last_rebuild_date` from the last `clear environment` banner; empty when never rebuilt;
  - timezone offset: banners one or two hours ahead of `lastModified` give the same UTC rebuild time; a gap far
    from a multiple of 15 minutes leaves it empty;
  - `spec_changed_since_build`: false when the logged list matches, false for a comment-only change or a reordered
    list, true for an added requirement, true for a changed mandatory list, true for a creation-only env with
    requested lines, false for one without;
  - an Automation-shaped env and an R env make no log calls and get empty log-based columns;
  - an env with no build log gets empty columns and no error row;
  - a log list that raises, a log that raises, and a log with no banner each keep the env's rows and add one
    error row;
  - `get_code_env_frames` returns the same columns, and puts a log failure in `errors` instead of raising;
  - date columns keep `datetime64[ns]` when all empty and in an empty frame (also after `CodeEnvFrames.concat`),
    and the Excel workbook still writes (no timezone-aware values).
- **Prior art:** `test_config_row_content`, `test_unparseable_env_becomes_one_error_row`,
  `test_columns_follow_dataset_definitions`, `test_empty_result_keeps_every_schema`, and the fixture-driven tests of
  `parse_requested_line` and `parse_installed_line`.
- **The recipe tests** (`test_recipe.py`, `test_recipe_local.py`) keep passing; their fake DSS clients answer the
  new calls.
- Done when `uv run scripts/check.py` passes: lint, format, `mypy --strict`, tests on Python 3.10, 3.9 and pandas
  1.3.5.

## Out of Scope

- **A save or "last change" date.** DSS doesn't record one; the audit trail is served only as its last 1,000 lines.
  `spec_changed_since_build` answers the question it was meant for.
- **Who saved an env**, for the same reason.
- **A build count or build history**, although the update log holds the whole history.
- **Log parsing on Automation nodes and for R envs**, until the dump of `.scratch/live-validation` issue 02 shows
  their logs.
- **A size guard on downloaded logs**, until the 13.2.4 check measures the largest update log.
- **The outcome of steps other than the package install** (Jupyter kernel install, container image builds).
- **`isUptodate`** from `list_code_envs()`: `False` on every env of the probe, even right after a successful build.
- **Tracking changes across runs** (a dated history of `configs` in DSS).

## Further Notes

- **Where the facts come from.** On 2026-12-04, on a local DSS 13.4.4 Design node (its log paths show
  `dataiku-dss-13.4.4`; CDP runs 13.2.4), `test-codeenv` was saved (spec changed, then unchanged), updated, rebuilt,
  given a requirement that cannot install, updated (failed), then restored. After each step its definition, log
  list and env list entry were dumped (`output/probe/`, git-ignored). Results: `versionTag` and `creationTag` never
  moved; `specPackageList` changed with each save and nothing else did; the update log's `lastModified` moved at
  every attempt, including the failed one; a rebuild wrote the update log, not the creation log; the update log
  kept every attempt. `cdp-analytics-39` had been edited and updated twice from the UI (`AC:user:admin` in its log,
  first attempt failed on a pasted title line) and its `versionTag` still equals its creation time, which shows UI
  saves don't move it either.
- **Confirmed by a second run** at 10:54 UTC (`output/probe-rerun/`), after a dump with another API key ran just
  after the first probe (it only read, and overwrote `output/probe/0-baseline/`; the probe's own `0-start`
  snapshot holds the state before the first run). Same results at every step. Applied to the update log at the
  end (eight attempts over both runs), the rules of this spec give the expected outcome per attempt
  (`SSFSSSFS`), the actor, the rebuild time (banner 10:54:27.655 for a rebuild started at 10:54:27.648) and a
  0-second offset on this UTC server; on `cdp-analytics-39` they give `FS`, with `admin` as the actor. The
  "saved, not built" case was checked on its own: a comment-only save left `spec_changed_since_build` false,
  saving an extra `six` without building made it true, restoring the list made it false again; `versionTag`
  never moved.
- **`creationTag` never moved** in 23 snapshots of the three envs, nor after adding a requirement and saving, then
  adding another and saving again, without building (API saves), nor after a save of permissions and "usable by
  all", nor after turning Jupyter support off and on again with an update each time. Both Jupyter updates were
  written into the update log; no separate Jupyter log appeared. Not tested: a change of interpreter or core
  package set, container image builds, DSS upgrades.
- **A plain Save in the DSS UI, checked directly** (11:51 UTC, `test` added to `test-codeenv`'s list, no update):
  the UI saves through its own endpoint (`/api/code-envs/design/save`, audit event `admin-code-env-save`, not the
  public API's `admin-code-envs-update`). Only `specPackageList` changed; `creationTag`, `versionTag` and both log
  dates stayed as they were, and `spec_changed_since_build` turned true. The list was then emptied again.
- **Known blind spots, accepted:**
  - a rebuild that fails while creating the empty env happens before its `install packages` banner, so the
    outcome shows the previous attempt's;
  - one hour off across a daylight-saving change (see Sources);
  - DSS may also write container image builds into the update log, which would move `last_build_date`; no env
    seen so far uses container configs.
- **`test-codeenv` after the probes:** spec restored (empty) and built; the first rebuild upgraded `wcwidth` from
  0.9.5 to 0.9.6, the second changed nothing.
