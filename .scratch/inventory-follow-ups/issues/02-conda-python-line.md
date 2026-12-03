# Conda envs: a requested `python=3.x` line may show as NOT_INSTALLED

Status: wontfix

Conda envs are out of scope: not used on CDP and deprecated in DSS 15.x. The conda parsing is kept as-is.

A conda spec often pins the interpreter itself (`python=3.10`). The inventory converts it to `python==3.10.*` and
looks for `python` in the installed list, which is in pip freeze format and never lists the interpreter. Such a
line would then show as `NOT_INSTALLED` and appear in `requested_issues`.

Needs a real conda env definition first (`scripts/dump_code_env_raw.py --env <conda env>`): check whether DSS
stores `python=...` in `specCondaEnvironment`, and what `actualPackageList` holds for conda envs. If the line is
there, compare it with the env's `python_interpreter` instead of the installed list.

Noticed while fixing the conda findings of the 2026-12-03 code review; not seen on a live node.
