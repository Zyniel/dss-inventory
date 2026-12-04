"""Example DSS Python recipe: inventory of the node running it (the node and its code envs), no node list or secrets.

The quickest way to try the inventory, or to run it where one node is enough. It writes the same five datasets as
recipe_inventory.py, which reads several nodes in one run: switch to it to add remote nodes.

Setup
    1. Copy the folder src/dss_inventory/ into the project library (Libraries > lib/python/dss_inventory/).
    2. Create a Python recipe with no input and 5 dataset outputs:
       codeenv_packages, codeenv_configs, codeenv_permissions, inventory_nodes, inventory_errors.
       Run it in the built-in env or a code env with packaging (Jupyter support installs it).
    3. Set NODE_LABEL below to the name this node gets in the node column, e.g. "design-dev".
    4. Run it as a user (or a scenario "Run as" user) who is admin or has "Manage all code envs".
       Without admin rights the node area fails the job: remove inv.Node() from AREAS to read the code envs only
       (inventory_nodes is then not written).
    5. Optional: add a managed folder output and set REPORT_FOLDER to its name or id
       to also get an Excel workbook and CSV files, one sub-folder per run date.
       The CSVs are UTF-8 without a BOM; set CSV_INCLUDE_BOM to True if people open them
       in Excel by double-click (or have them open the workbook instead).

Failures (docs/adr/0001): a code env that cannot be read or parsed becomes a row in inventory_errors and the job
goes on. An area that cannot be read (AreaReadError, e.g. the code env list) fails the job: on the node running the
recipe it points to a setup problem such as missing rights.

codeenv_packages: one row per code env (x version) x package, with requested_spec, installed_version and status.
inventory_nodes: one row, with node_type (DESIGN, AUTOMATION, DEPLOYER) and default_python_env: the code env
projects get when they choose none, BUILTIN for DSS's built-in env.
"""

from __future__ import annotations

import logging
from datetime import date

import dataiku

import dss_inventory as inv

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

# Name of this node in the node column of every dataset, e.g. "design-dev"
NODE_LABEL = "local"

# Code env languages to read: add "R" to include R code envs
LANGUAGES = ["PYTHON"]

# The areas read, in order: the node's own row (admin rights needed), then its code envs
AREAS: list[inv.Area] = [inv.Node(), inv.CodeEnvs(languages=LANGUAGES)]

# Managed folder output for the Excel + CSV snapshot, by name or id (e.g. "codeenv_reports"); None for none
REPORT_FOLDER = None

# True if people open the CSVs in Excel by double-click (accents need a BOM there)
CSV_INCLUDE_BOM = False


inventory = inv.read_node(dataiku.api_client(), NODE_LABEL, AREAS)
inv.write_dss_datasets(inventory)  # each table to the dataset of the same name

if REPORT_FOLDER:
    report_folder = dataiku.Folder(REPORT_FOLDER)
    run_date = date.today().isoformat()
    print(inv.write_excel(inventory, report_folder, sub_path=run_date))
    for written_path in inv.write_csv_files(inventory, report_folder, sub_path=run_date, include_bom=CSV_INCLUDE_BOM):
        print(written_path)

print(inventory["codeenv_packages"]["status"].value_counts())
