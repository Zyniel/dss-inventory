# Show which code env is the instance default

Status: needs-triage

CLAUDE.md lists a verified fact that nothing uses yet: the instance default Python env lives in the general
settings at `codeEnvs.defaultPythonEnv`. The inventory does not read it, so `configs` cannot answer "which env do
recipes get when they pick none?".

Question to settle before building: is a boolean column `is_instance_default` in `configs` what the platform team
wants, or a separate one-row-per-node table? Reading general settings needs admin rights
(`client.get_general_settings()`), which the "Manage all code envs" users of the recipe may not have: decide what
happens then (column left empty, or one row in `errors`).

Found by the code review of 2026-12-03 (Spec axis, open question).
