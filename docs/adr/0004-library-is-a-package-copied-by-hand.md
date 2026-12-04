# The library is a package, copied by hand into a project library

The inventory began as one file, `src/codeenv_inventory.py`, so that installing it meant pasting one file into a DSS
project library. Code envs are now one area of a platform audit among several, and one file would keep growing past
what a junior to intermediate developer reads in one sitting, with its shared parts (tables, error rows, writers)
shaped for code envs. The library becomes one package, `src/dss_inventory/`, organised by area (`codeenvs/`, and the
node's own row in `node.py`), and someone copies it by hand into `lib/python/dss_inventory/` of the project that runs
it. What made the single file run anywhere stays: it never imports `dataikuapi`, and it imports `dataiku` only when it
writes a dataset. Its required dependencies are pandas and, since the restructuring, `packaging`: the fallback
version comparison it replaced checked exact pins only. `packaging` is not a DSS core package; it comes with the
built-in env and with Jupyter support (`ipykernel` 6.23.3 requires it, on 13.0.0 and 13.4.4), so the code env that
runs the inventory needs one of those, or `packaging` requested.

## Considered options

- **One file** (until 2026-12-04): one copy to install, but every new area would grow it, and its shared parts carry
  code env names.
- **A DSS plugin**: the same package as the plugin's `python-lib/`, recipes with parameters, its own code env. It
  costs a plugin release process and the right to develop plugins; to reconsider if the inventory runs on a
  schedule for the whole platform.
- **A wheel in a dedicated code env**: clean versions, but every update means rebuilding the code env.
- **An installer script** (`scripts/build_installer.py`, a bash script that recreated the files by copy-paste on a
  server): deleted, installing is manual.

## Consequences

- Installing means recreating the package's files in the project library, so the package stays near ten files,
  none much above 400 lines.
- `tests/test_module_rules.py` checks every file of the package: load-time imports, and `dataiku` only in
  `outputs.write_dss_datasets`.
- The rest of the restructuring (an inventory of named tables, areas, the examples) is planned in
  `.scratch/platform-inventory-package/spec.md`.
