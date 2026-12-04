# dss-inventory

A read-only inventory of the Dataiku DSS nodes of ARVAL's CDP platform, code envs first, for the platform team that
maintains and audits them.

## Language

**Inventory**:
The record of what a node holds, area by area: today the node's own row (its default env) and its code envs (their
configuration, requested and installed packages, and permissions). Facts only: judging them is an audit.
_Avoid_: Scan, report (a report is one way to write the inventory out)

**Area**:
One part of a node the inventory reads, with its own tables: the node itself, its code envs. An area that cannot be
read raises; one object of it that cannot be read (a code env) is an error row.
_Avoid_: Module, section, domain, scope

**Audit**:
Judging an inventory through checks, each producing findings. Not built yet: the inventory is its input, and facts
and judgements stay apart.
_Avoid_: Inventory (the facts an audit judges), scan

**Check**:
One rule an audit applies to an inventory, such as "every requested package is pinned".
_Avoid_: Test, rule, validation

**Finding**:
What a check reports about one object: which object, which check, what is wrong.
_Avoid_: Issue (an issue is a work item in `.scratch/`), error (an error row says what could not be read)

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
