# dss-inventory

A read-only inventory of the Dataiku DSS code envs on ARVAL's CDP platform, for the platform team that manages them.

## Language

**Inventory**:
The record of a node's code envs: their configuration, their requested and installed packages, and their permissions.
_Avoid_: Audit, scan, report (a report is one way to write the inventory out)

**Node**:
One DSS instance, Design or Automation, whose code envs are inventoried.
_Avoid_: Server, host, instance

**Node label**:
The name under which a node appears in the inventory, chosen by whoever reads it.
_Avoid_: Node name, hostname

**Node list**:
The nodes the DSS recipe inventories in one run, and how to reach each of them.
_Avoid_: Node config, NODES

**Local node**:
The node the inventory runs on, reached without a URL or an API key.
_Avoid_: Current node, home node

**Remote node**:
A node other than the local node, reached through its URL with an API key.
_Avoid_: External node, other node

**Node default env**:
The code env a node gives to projects that do not choose one; the built-in env when none is set.
A project's own choice comes first, so this is the fallback, not necessarily the env a recipe runs in.
_Avoid_: Instance default, default env (it reads as a project's choice)

**Built-in env**:
The Python environment DSS ships with. It is not a code env, so it has no packages, configuration or permissions
in the inventory.
_Avoid_: Builtin code env, DSS env

**Build**:
An attempt to install a code env's requested packages: its creation, an update, or a rebuild. A failed attempt is
a build too.
_Avoid_: Update (DSS's name for the button that starts one), save (a save changes the settings and builds nothing)

**Rebuild**:
A build that first deletes the code env, then creates it again ("Rebuild env" in DSS).
_Avoid_: Reinstall, recreate

**Save date**:
Not recorded by DSS: a save of a code env's settings leaves no date the API serves. Whether the requested packages
changed since the last build is told by comparing them with what that build installed.
_Avoid_: Last update date, last modified date
