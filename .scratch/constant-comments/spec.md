# Readable comments on the module's constants

Status: resolved

## Problem Statement

The constants at the top of the module (type aliases, defaults, regex patterns, the four sets of values written
into the datasets, the built-in env marker and the column lists) are documented by comments that are hard to read.
The module is meant to be read by junior to intermediate developers, and these constants are where a reader
learns what the datasets contain, so this is the first page they read. Four problems:

1. **Two comment positions in one group.** Most values have their meaning at the end of the line, but some have it
   on the lines above (the `UNCHECKED` status, the built-in env marker, most patterns). The reader cannot read the
   meanings down one column.
2. **Fragments instead of sentences.** A status is defined as "requested, installed, version matches the spec":
   three facts joined by commas that the reader has to rebuild into a sentence. One definition is a guess with a
   question mark ("never built?").
3. **Typing notes mixed with meaning.** The header of the line kinds explains what the kinds are, then adds a note
   about how `Final` keeps literal types for mypy, which most readers do not need there.
4. **Length.** Nine comment lines run 101 to 115 characters, and each end-of-line comment starts at a different
   column.

A second, related gap: the README lists the seven package statuses but defines only `NOT_APPLICABLE` (and
`UNCHECKED` for unevaluable markers). The people who read the `packages` dataset read the README, not the module,
so they have no definition of most statuses.

## Solution

The constants block is re-commented with one layout and one wording rule, without changing a single name or value:

- Each set of values (package statuses, requested line kinds, install sources, grantee types) is defined by one
  comment block above its constants: a header line saying what the values are, where they appear and which
  function sets them, then one row per value with the meanings aligned in one column. The constants follow with no
  comment of their own.
- Each single constant (type alias, default, pattern, built-in env marker) has one comment line above it.
- Comments say what a value means. Why the code assigns it lives in the function that does, not next to the
  constant.

The README's status sentence becomes a table with the same definitions as the module, and a test keeps the two
in step. `CODING_STANDARDS.md` records the layout rule and the exception it makes to the base guide's "comments
explain why, not what".

## User Stories

1. As a junior developer opening the module, I want every value of a set defined in one aligned column, so that I
   can read all the statuses in one glance instead of hunting along ragged line ends.
2. As a junior developer, I want each definition worded as a clause with the same structure as its neighbours, so
   that I can compare two statuses without rebuilding comma-separated fragments.
3. As a junior developer, I want each group's header to tell me which dataset column the values go into, so that I
   can connect a constant to what I see in the `packages` or `permissions` dataset.
4. As a junior developer, I want each group's header to name the function that assigns the values, so that I know
   where to read the logic when a definition is not enough.
5. As a junior developer, I want a definition, not a guess, so that I can trust the comment ("never built?" tells
   me the author was not sure).
6. As a junior developer, I want the typing note about `Final` and `Literal` kept apart from what the values mean,
   so that I can skip it unless I am changing the types.
7. As a junior developer, I want each regex pattern to have one comment line above it with an example of what it
   matches, so that I can understand the pattern without decoding it.
8. As a junior developer, I want the type aliases `Row` and `Payload` explained on the line above them, so that
   their comments follow the same rule as every other constant.
9. As a junior developer, I want the built-in env marker defined like every other constant, so that I don't have
   to work out why its comment sits in a different place.
10. As a maintainer adding a status, I want a table row to fill in and a rule to follow, so that the new value is
    documented like the others without a design decision.
11. As a maintainer adding a status, I want a failing test if I forget to add it to the README, so that the dataset
    readers never see an undefined status.
12. As a maintainer changing how a status is assigned, I want the reasoning to live only in the function that
    assigns it, so that I update one place and the constant's definition stays true.
13. As a reviewer, I want the comment rule written in `CODING_STANDARDS.md`, so that I can point to it when a change
    adds a trailing comment or a reasoning paragraph to a constant.
14. As a reviewer applying the base guide's "comments explain why, not what", I want the exception for value
    definitions written down, so that I don't raise a finding against comments that are correct.
15. As a reviewer, I want the change to touch comments and layout only, so that a passing `scripts/check.py` proves
    no behaviour moved.
16. As a platform team member reading the `packages` dataset, I want every status defined in the README, so that I
    know what `NO_INSTALLED_LIST` or `UNCHECKED` means for an env I manage.
17. As a platform team member, I want the README and the module to define a status in the same words, so that what
    I read in the docs matches what a developer reads in the code.
18. As a platform team member, I want `UNCHECKED` defined to cover all of its causes (a request that is not a plain
    version spec, an unknown installed version, a marker the inventory cannot evaluate), so that I know it means
    "could not check", never "wrong".
19. As a platform team member, I want `NOT_REQUESTED` defined as installed without being requested, so that I don't
    assume every such package is a core package or a dependency.
20. As a developer reading the module inside DSS (the module is copied into a project library without the README),
    I want the module to stay the full source of the definitions, so that I don't need the repo to understand it.
21. As a developer reading the conda pattern, I want its comment to follow the same layout, so that the block reads
    as one page, while the conda parsing itself stays as-is.
22. As an agent implementing this spec, I want the meaning of each status fixed here, so that I rewrite the wording
    without re-deriving or changing the semantics.

## Implementation Decisions

**Scope**

- The constants block at the top of the module: the two type aliases, the defaults, the regex patterns, the four
  value sets, the built-in env marker and the column lists. Comments inside functions are not touched.
- The comments inside the verbose requirement pattern stay where they are: they are part of the regex and explain
  each part next to it.
- The conda pin pattern's comment follows the layout; the pattern itself is untouched (conda is out of scope).

**Comments and layout only**

- No name, value, type or `Final` changes; no `Enum`, class or attribute docstring; no new constant. Lines inside a
  group may be reordered. The public API does not change.

**Layout**

- No trailing comment on a module-level constant. A column of trailing comments cannot be aligned: `ruff format`
  collapses the space before an end-of-line comment to two spaces (checked).
- A value set: one comment block directly above the group. First line: what the values are, the dataset column they
  go in, and the function that sets them (`compute_status` for statuses, `parse_requested_line` for line kinds,
  `parse_installed_line` for install sources, `build_permission_rows` and `read_grant` for grantee types). Then one
  row per value,
  in the same order as the constants below: the value as it appears in the dataset, then its meaning, meanings
  aligned in one column.
- A single constant: one comment line directly above it, a full sentence. A pattern's comment gives a short example
  of what it matches (as the release and interpreter patterns already do).
- The note that `Final` keeps each value's literal type, so mypy checks the constants against the `Literal` alias,
  moves to one line above the alias it concerns, separate from the group's header.
- Every comment line fits in the project's 120 characters. A definition that needs a second line has let reasoning
  in: move the reasoning to the function.

**Wording**

- A definition says what the value means to someone reading the dataset. Rows of one set share one structure (for
  statuses: requested or not, installed or not, then what is known about the version).
- No question marks, no guesses. The PEP terms (spec, specifier, environment marker) and the glossary terms (node,
  code env, built-in env) are kept.

**What vs why**

- A constant's comment defines the value. The reasoning (why an unevaluable marker gives `UNCHECKED`, why a false
  marker gives `NOT_APPLICABLE`) stays in `compute_status`'s docstring, which already covers it, and is removed from
  the constant's comment.

**Status meanings** (fixed by this spec; the wording is the implementer's, the same in the module and the README)

- `OK`: requested and installed, and every request that applies allows the installed version.
- `OUT_OF_SPEC`: requested and installed, and a request that surely applies does not allow the installed version.
- `UNCHECKED`: requested, but the inventory cannot check it: the request is not a plain version spec (URL,
  editable, unparsed line or a specifier it cannot read), the installed version is unknown, or the request
  carries an environment marker the inventory cannot evaluate.
- `NOT_INSTALLED`: requested, and absent from the env's installed package list.
- `NO_INSTALLED_LIST`: requested, and the env has no installed package list at all (typically an env never built).
- `NOT_REQUESTED`: installed without being requested (a core package, a dependency, or a package installed another
  way).
- `NOT_APPLICABLE`: requested only under environment markers that are false for this env.

**README**

- The sentence listing the statuses becomes a two-column table (status, meaning) with the definitions above. The
  paragraph on unevaluable markers stays below it.
- Install sources, line kinds and grantee types stay defined in the module only.
- The module docstring's example table is checked against the new definitions (its `NOT_REQUESTED` note says
  "core or dependency").

**CODING_STANDARDS.md**

- A new rule under Code: constant comments follow the layout above (one block per value set, one line above a single
  constant, no trailing comment), a constant's comment defines its value, and the reasoning lives in the function
  that applies it. It is stated as this project's exception to the base guide's "comments explain why, not what".
- The Data model section notes that the README's status table is kept in step with the module by a test.

## Testing Decisions

- **The gate is the main seam.** `uv run scripts/check.py` must pass: ruff (lint, format, 120 characters), mypy
  `--strict` (the `Final` / `Literal` checks still hold), and pytest on Python 3.10, 3.9 and pandas 1.3.5. Since no
  name or value changes, the existing tests passing proves no behaviour moved.
- **One new test**, in the existing pytest suite: the README's status table names exactly the values of the
  module's `STATUS_*` constants, no more and no fewer. It tests the documented contract (what a dataset reader can
  look up), not the comment layout or wording.
- Prior art: the module-rule tests, which read the source files from the repo root and check a rule of
  `CODING_STANDARDS.md`; and `test_columns_follow_dataset_definitions`, which keeps `DATASET_COLUMNS` and the row
  builders in step the same way this test keeps the README and the statuses in step.
- No test on the comment layout or the wording: the layout rule is enforced in review through
  `CODING_STANDARDS.md` (a tokenize-based layout check was considered and declined).
- No live node is involved.

## Out of Scope

- Comments and docstrings inside functions, other than checking that `compute_status`'s docstring still holds the
  reasoning removed from the `UNCHECKED` comment.
- Renaming constants, changing values, turning a value set into an `Enum`, or adding attribute docstrings.
- README definitions of install sources, line kinds and grantee types.
- Glossary entries for statuses.
- A mechanical check of the comment layout.
- Constants in the tests, the scripts and the DSS recipe.
- Any change to the conda parsing.

## Further Notes

- Scope, comments-only, the diagnosis, the "what, not why" exception and the README table were settled in a
  grilling round. The layout (value-set table vs one line per constant), the wording rule, where the typing note
  goes and the `CODING_STANDARDS.md` rule were decided while writing this spec, on the recommendation that came
  out of that round; worth a read before an agent picks this up.
- The table layout for value sets was preferred to one comment line above each value because it gives the one
  aligned column of meanings that end-of-line comments cannot (`ruff format`), and keeps a set of seven statuses
  to nine comment lines instead of fourteen.

## Comments

Implemented (not yet committed). Where the result differs from the text above:

- Constants whose name says it all keep no comment (`DEFAULT_LANGUAGES`, `DEFAULT_NODE_LABEL`, `SDIST_SUFFIXES`,
  the verbose requirement pattern, the column lists). `CODING_STANDARDS.md` says "a single constant that needs a
  comment gets one line above it".
- The `LineKind` and `InstallSource` aliases moved below their constants, each with its typing note above it, so
  the meaning table sits directly on the constants it defines. An ast comparison with the previous version shows
  the same statements; only those two changed place.
- The status meanings are worded as clauses (lowercase, no final period), identical in the module and the README.
