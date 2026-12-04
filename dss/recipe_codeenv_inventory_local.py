"""DSS Python recipe: code env inventory of the node running it, with no node list and no user secrets.

The quickest way to try the inventory, or to run it where one node is enough. It writes the same five datasets as
recipe_codeenv_inventory.py, which reads several nodes in one run: switch to it to add remote nodes.

Setup
    1. Copy the folder src/dss_inventory/ into the project library (Libraries > lib/python/dss_inventory/).
    2. Create a Python recipe with no input and 5 dataset outputs:
       codeenv_packages, codeenv_configs, codeenv_permissions, codeenv_nodes, codeenv_errors.
    3. Set NODE_LABEL below to the name this node gets in the node column, e.g. "design-dev".
    4. Run it as a user (or a scenario "Run as" user) who is admin or has "Manage all code envs".
       Without admin rights the node's default env stays empty in codeenv_nodes, with a row in codeenv_errors.
    5. Optional: add a managed folder output and set REPORT_FOLDER to its name or id
       to also get an Excel workbook and CSV files, one sub-folder per run date.
       The CSVs are UTF-8 without a BOM; set CSV_INCLUDE_BOM to True if people open them
       in Excel by double-click (or have them open the workbook instead).

Failures (docs/adr/0001): a code env that cannot be read or parsed becomes a row in codeenv_errors and the job
goes on. A code env list that cannot be read (NodeReadError) fails the job: with a single node there is nothing
left to inventory, and on the node running the recipe it points to a setup problem such as missing rights.

codeenv_packages: one row per code env (x version) x package, with requested_spec, installed_version and status.
codeenv_nodes: one row, with default_python_env: the code env projects get when they choose none,
BUILTIN for DSS's built-in env, empty when it could not be read.
"""

from __future__ import annotations

import logging
from datetime import date

import dataiku

import dss_inventory as cei

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

# Name of this node in the node column of every dataset, e.g. "design-dev"
NODE_LABEL = "local"

# Code env languages to read: add "R" to include R code envs
LANGUAGES = ["PYTHON"]

OUTPUT_DATASETS = {
    "packages": "codeenv_packages",
    "configs": "codeenv_configs",
    "permissions": "codeenv_permissions",
    "nodes": "codeenv_nodes",
    "errors": "codeenv_errors",
}

# Managed folder output for the Excel + CSV snapshot, by name or id (e.g. "codeenv_reports"); None for none
REPORT_FOLDER = None

# True if people open the CSVs in Excel by double-click (accents need a BOM there)
CSV_INCLUDE_BOM = False


frames = cei.get_all_code_env_frames(dataiku.api_client(), node_label=NODE_LABEL, languages=LANGUAGES)
cei.write_dss_datasets(frames, OUTPUT_DATASETS)

if REPORT_FOLDER:
    report_folder = dataiku.Folder(REPORT_FOLDER)
    run_date = date.today().isoformat()
    print(cei.write_excel(frames, report_folder, sub_path=run_date))
    for written_path in cei.write_csv_files(frames, report_folder, sub_path=run_date, include_bom=CSV_INCLUDE_BOM):
        print(written_path)

print(frames.packages["status"].value_counts())
