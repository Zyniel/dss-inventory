# Build the DSS views on codeenv_packages

Status: ready-for-human
Blocked by: 04

Two views on the `codeenv_packages` dataset, built in DSS:

- a Pivot recipe: package x env_name -> installed_version (the module's `package_matrix`, which is never written
  to a dataset because its columns change per run)
- a filter like `requested_issues()`: requested packages whose status is neither OK nor NOT_APPLICABLE

Done when: both views exist in the project and are described in README.md.
