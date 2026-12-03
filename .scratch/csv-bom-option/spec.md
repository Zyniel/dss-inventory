# Optional BOM in the CSV files of a report

Status: resolved

## Problem Statement

Every CSV file the inventory writes (the four datasets and the views, to a local directory or a managed folder)
starts with a UTF-8 byte order mark (BOM). The BOM was added so that French Excel shows accented characters
correctly when someone double-clicks a CSV. Nothing lets a caller turn it off.

Most readers of these files are not Excel: Python's `csv` module, DSS datasets built on files in a managed
folder, shell tools, diffs between two dated runs. Unless a reader strips the BOM, it ends up glued to the first
column name, so the first column (`node` for the four datasets) gets a different name and lookups by name fail.
(pandas' `read_csv` strips it on its own; Python's `csv` module, reading plain UTF-8, does not.) The people who want Excel already get a workbook, written in the same run as the
CSVs by both the DSS recipe and the workstation script.

## Solution

CSV files are written without a BOM by default. A caller who wants the BOM asks for it:

- in a notebook or any Python caller, with a keyword argument on the CSV writer;
- in the DSS recipe, with one setting next to the report folder setting;
- in the workstation script, with a command-line flag.

The rest of the CSV format stays the same: UTF-8, semicolon separator, header row, no index column, same file
names, same tables.

## User Stories

1. As a platform team member, I want the CSV files of a report to have no BOM by default, so that the tools I
   read them with see the first column name exactly as the inventory defines it.
2. As a platform team member, I want to read a report CSV with Python's `csv` module and plain UTF-8 and get a
   `node` column, so that I don't have to remember `encoding="utf-8-sig"`.
3. As a platform team member, I want to diff the CSVs of two dated runs without a stray invisible character on
   the first line, so that the diff shows only real changes.
4. As a DSS project designer, I want to build a dataset on the CSV files of the report folder and get clean
   column names, so that downstream recipes can refer to `node` without renaming it.
5. As a platform team member who opens CSVs in French Excel by double-click, I want to turn the BOM back on, so
   that accented characters (in error messages, group or user names) display correctly.
6. As a recipe maintainer, I want the BOM setting to be one constant next to `REPORT_FOLDER` in the recipe,
   so that I configure the report in one place.
7. As a recipe maintainer, I want the BOM setting to be ignored when no report folder is set, so that a run
   without a report folder behaves exactly as before.
8. As a recipe maintainer, I want the recipe's default to match the module's default (no BOM), so that the
   recipe does not quietly contradict the module.
9. As a recipe maintainer, I want the comment on the BOM setting to say when to turn it on, so that I don't
   have to read the module to decide.
10. As a developer running the workstation script against a node, I want a `--csv-bom` flag, so that I can
    produce Excel-friendly CSVs when I need them.
11. As a developer running the workstation script, I want the script without the flag to write CSVs without a
    BOM, so that its output matches what the recipe writes by default.
12. As a notebook user, I want an `include_bom` keyword on the CSV writer, named like `include_views` and
    `include_raw_desc`, so that the options read the same way across the module.
13. As a notebook user, I want my existing calls to the CSV writer (positional or keyword) to keep working
    unchanged, so that adding the option breaks nothing.
14. As a notebook user, I want the BOM setting to apply to every CSV file one call writes (the four datasets
    and the views), so that a report is consistent.
15. As a notebook user, I want the same result whether I write to a local directory or a managed folder, so
    that the destination does not change the file content.
16. As a platform team member, I want an empty dataset's CSV (header only) to follow the same BOM setting, so
    that empty and full files are read the same way.
17. As a platform team member, I want the CSV content to stay UTF-8 with or without the BOM, so that non-ASCII
    characters are never lost or replaced.
18. As a platform team member, I want the separator to stay `;`, so that my existing readers and Excel's French
    locale keep splitting columns correctly.
19. As a platform team member, I want the Excel workbook to stay exactly as it is, so that the file meant for
    Excel is not affected by a CSV option.
20. As a platform team member, I want the DSS datasets to stay exactly as they are, so that the change is
    limited to report files.
21. As a recipe maintainer with a scheduled inventory, I want the README to say that the CSV default changed
    and how to get the BOM back, so that the change in my report folder is not a surprise.
22. As a reader of an older report folder, I want the earlier dated sub-folders left as they are, so that past
    snapshots are not rewritten.
23. As a reviewer, I want the module docstring, README, recipe docstring and coding standards to describe the
    new option and default, so that no document still claims the CSVs always carry a BOM.
24. As a server administrator installing by copy-paste, I want the installer built from the updated module and
    recipe, so that the server gets the new option without extra steps.

## Implementation Decisions

- **CSV writer (public API).** `write_csv_files` gains a keyword parameter `include_bom: bool = False`, placed
  last, after `include_views`, so existing positional calls keep their meaning. The name follows the module's
  existing `include_views` and `include_raw_desc`.
- **Default changes on purpose.** The default goes from "always a BOM" to "no BOM". The coding standards treat a
  change to a public signature or behaviour as a finding unless an issue asks for it; this spec asks for it, so
  README.md changes with it.
- **CSV bytes helper (internal).** The helper that turns a DataFrame into CSV bytes takes the same flag,
  defaulting to no BOM: plain UTF-8 when off, UTF-8 with BOM (`utf-8-sig`) when on. The encoding stays applied
  when the CSV text is turned into bytes, as today: pandas ignores `encoding` when `to_csv` returns a string, on
  both pandas 1.3.5 and 2.2. Its docstring stops claiming a BOM.
- **Everything else in the CSV format is unchanged:** semicolon separator, header row, no index column, pandas'
  default line terminator, file names `<sub_path>/<prefix>_<table>.csv`, the four datasets always written and
  the views only when they have rows.
- **Excel workbook and DSS datasets are not touched.**
- **DSS recipe.** A new constant next to `REPORT_FOLDER` (for example `CSV_INCLUDE_BOM = False`), with a
  comment saying to set it to `True` when the CSVs are opened in Excel by double-click. The recipe passes it to
  the CSV writer in its report-folder branch; it has no effect when `REPORT_FOLDER` is not set. It stays a recipe
  constant like `REPORT_FOLDER`, not a project variable.
- **Workstation script.** A `--csv-bom` flag (off by default) passed to the CSV writer.
- **Docs that move with the code:** the module docstring (Outputs paragraph), README (optional report folder
  step: CSVs have no BOM by default, how to turn it on, and that the workbook is the file for Excel), the recipe
  docstring (setup step 6), and the public API bullet for `write_csv_files` in the coding standards.
- **Installer.** No change to the installer build: it copies the module and the recipe, so rebuilding it picks
  up the change.
- **No ADR.** The choice is small and easy to reverse; the reason for the default lives in the README and the
  docstrings.

## Testing Decisions

- **One seam: the public CSV writer** (`write_csv_files`), chosen with the user. It is the existing seam for
  CSV output, and both destinations go through it: a local directory (pytest's `tmp_path`) and a managed folder
  (the `FakeFolder` fake, which records the bytes passed to `upload_data`). The recipe constant and the script
  flag only pass the value through and get no test of their own.
- **A good test checks the bytes a reader gets**, not how they were produced: whether the file starts with
  `EF BB BF`, that it decodes as UTF-8, that its header line is the dataset's columns (from `DATASET_COLUMNS`)
  joined by `;` with no stray character before the first one, and that it reads back to the same number of rows.
- **The tests' current CSV reader decodes with `utf-8-sig`, which accepts a file with or without a BOM**, so
  it cannot tell the two cases apart. The no-BOM tests must check the first bytes or decode with plain UTF-8, so
  a BOM that comes back fails them.
- **Cases to cover:**
  - default call, local directory: no BOM, header starts with the first column name;
  - default call, managed folder with a sub-path: no BOM (this replaces the current assertion that a BOM is
    present);
  - `include_bom=True`, both destinations: BOM present, content reads back to the same rows;
  - empty datasets (header-only files) follow the setting;
  - a value with non-ASCII characters (for example an error message with "é") reads back unchanged with and
    without the BOM, which guards against a switch to a non-UTF-8 encoding "for Excel".
- **Prior art:** the outputs section of the module tests (`test_write_csv_files_to_local_folder`,
  `test_write_csv_files_to_managed_folder_with_sub_path`, `test_empty_datasets_are_still_written`), which
  already use `tmp_path`, `FakeFolder` and the shared `frames` fixture.
- The recipe test (which runs the recipe whole with no report folder) must keep passing unchanged.
- Done when `uv run scripts/check.py` passes: lint, format, `mypy --strict`, tests on Python 3.10, 3.9 and
  pandas 1.3.5.

## Out of Scope

- A configurable separator, encoding (such as cp1252), line terminator or quoting.
- Any change to the Excel workbook or the DSS datasets.
- A test seam for the recipe's report-folder branch (the recipe's constants cannot be overridden from the recipe
  test today; the user chose not to add one for this change).
- Moving `REPORT_FOLDER` or the BOM setting to project variables.
- Rewriting reports already written: earlier dated sub-folders keep their BOM.

## Further Notes

- **Visible change for existing setups.** A scheduled recipe that writes a report folder will produce CSVs
  without a BOM from its next run. Someone who opens those CSVs in French Excel by double-click will see
  garbled accented characters. Most inventory values are ASCII (package names, versions, env names), so the
  garbling shows mainly in error messages and group or user names. The fix is to open the workbook from the
  same run, or to set the recipe constant to `True`.
- **Mixed history in a report folder.** Older dated sub-folders keep their BOM and newer ones don't. A reader
  that decodes with `utf-8-sig` handles both.

## Comments

2026-12-03: implemented as specified (`include_bom`, `CSV_INCLUDE_BOM`, `--csv-bom`). One correction found while
implementing: pandas' `read_csv` strips a UTF-8 BOM on its own; readers that decode plain UTF-8 (Python's `csv`
module, shell tools) are the ones that keep it in the first column name.
