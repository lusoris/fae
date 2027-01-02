# Contributing to bullshift

Thank you for contributing! This repository adheres strictly to the
**High-Integrity Systems Standard (HISS)** and modernized **NASA JPL
Power-of-10** rules.

## Core Directives & Verification

All changes must pass local verification before submitting:

```bash
make verify-all
```

### Test Dependencies

`make test` and `make verify-all` require `lua5.1`, `luajit` and `lua5.4` on
PATH by default. CI always requires all three. Only `BULLSHIFT_LUA_REQUIRED=1`
turns missing-runtime skips into failures. Use `make test BULLSHIFT_LUA_REQUIRED=0`
to run with the available runtimes and skip unavailable checks with a reason.
Direct Python runs keep those skips when the variable is unset or has any
value other than `1`.

`make test` (invoked by `make verify-all`) runs the workflow pin oracle tests
in `tests/test_pin_oracle.py`, which require PyYAML and fail rather than skip
when it is missing, and the tests of the release `modDesc.xml` check, which
require defusedxml. Install both hash-pinned packages from
`requirements-test.txt` in an active virtual environment:

```bash
python3 -m pip install --require-hashes -r requirements-test.txt
```

Alternatively, install the distribution packages: `python-yaml` and
`python-defusedxml` on Arch Linux, `python3-yaml` and `python3-defusedxml` on
Debian and Ubuntu, or `python3-pyyaml` and `python3-defusedxml` on Fedora.

`make test` requires the actionlint 1.7.12 release binary on PATH. The tests
hash it against the release digest and report a named failure for a missing
binary, a mise shim, or a Go-built binary. Install it with
`mise use --global aqua:rhysd/actionlint@1.7.12` and evaluate the output of
`mise activate` for your shell or link the binary into a PATH directory.
PATH must reach the installed binary itself. A mise shim resolves to mise and
fails the digest check.

`requirements-test.txt` and `.config/semgrep/requirements.txt` are compiled
from `requirements-test.in` and `.config/semgrep/requirements.in` by the
`uv pip compile` command in each lock header. Renovate keeps both locks current
through its `pip-compile` manager; a `packageRules` entry in `renovate.json` turns
`pip_requirements` off for these two files only, so other requirements files keep
their updates. To change a
dependency by hand, edit its `.in` file and rerun the lock's header command
from the repository root, keeping any comments above the `uv` header.

### Modernized NASA JPL Power-of-10 Rules

1. **Simple Control Flow (HISS-01)**: Recursion is strictly banned; call graph
   must be an acyclic DAG; zero `goto`.
2. **Bounded Loops (HISS-02)**: All loops must have a statically verifiable
   scalar upper bound. Network and disk I/O require `context.Context` timeout.
3. **Deterministic Memory (HISS-03)**: Zero dynamic heap allocations
   (`malloc` / `free`) in hot simulation or rendering loops.
4. **Function Length Cap (HISS-04)**: No function may exceed
   **60 lines of code** ($\le 60$ LOC).
5. **Assertion Density (HISS-15)**: Functions must assert preconditions, state
   invariants, and postconditions.
6. **Data Scope**: Variables must be declared at the smallest possible scope.
7. **Checked Errors (HISS-07)**: Check return values of all non-void functions;
   zero `.unwrap()` or unchecked errors.
8. **Static Execution (HISS-08)**: Dynamic code evaluation (`eval` / `exec`)
   and banned unsafe libc calls (`gets` / `strcpy` / `sprintf`) are prohibited.
9. **Pointer Safety (HISS-09)**: Pointer arithmetic must be bounded; all
   `unsafe` blocks require `// SAFETY:` justifications.
10. **Zero-Warning Hygiene (HISS-10)**: Zero compiler, linter, or formatting
    warnings tolerated across all builds.

### 3D Testing Discipline (HISS-15)

Every public function requires:

- **Positive tests**: Expected valid operational inputs.
- **Negative tests**: Invalid inputs, expected error returns.
- **Boundary tests**: Zero, one, max limits, off-by-one bounds.

### Commit Messages

We enforce Conventional Commits:

- `feat:` New features
- `fix:` Bug fixes
- `chore:` Maintenance and governance
- `feat!:` / `fix!:` Breaking API changes (must include `Migration:` footer)

Some policy files have owner scopes, listed in `.config/scope-owners.txt`. A
branch may change such a file only when at least one first-parent non-merge
commit on the branch names one of those scopes, for example `chore(lanes): ...`
for `.config/lane-brief.yaml`. `tests/test_scope_owners.py` runs its filesystem
calls under a deadline and a live-worker cap (refusing symlinked configuration
files), validates the working-tree map against `git ls-files`, requires every
present map to keep the `.config/scope-owners.txt` self row with `scopes` among
its scopes, resolves the target branch ref (`refs/remotes/origin/main` by
default) and `HEAD` once and peels those object IDs to commits (raising a Git
error when a present ref, including a dangling symbolic ref or unborn `HEAD`,
does not peel to a commit), reads UTF-8 commit subjects with `--no-notes`,
checks the net change from their merge base to the pinned `HEAD` commit against
the `.config/scope-owners.txt` blobs at both the merge base and `HEAD`
(treating an absent map as empty; removing a merge-base map at `HEAD` is a
fault, while adding one where the merge base lacks it is allowed), requires a
`scopes` commit when a merge-base row is dropped or changes scopes at `HEAD`
(while added rows follow the self row's scopes), counts a rename as a change to
the old path and requires a `HEAD` owner row for any destination Git's rename
detection pairs with an owned merge-base path, reports owner-map and scope
faults together, and skips the branch check when `BULLSHIFT_SCOPE_BASE` is unset or
empty and `refs/remotes/origin/main` or `HEAD` is absent. `BULLSHIFT_SCOPE_BASE`
names the target branch (`<branch>` or `refs/heads/<branch>`, checked as
`refs/remotes/origin/<branch>`), and the `Lua specs` job sets it for pull
requests and merge groups; unset or empty means `main`. When `BULLSHIFT_SCOPE_BASE`
names a branch, an absent target ref or `HEAD` is an error instead of a skip
(and an invalid branch name raises `ValueError`). The check
runs in `make verify-all` (the `test` target) and, for a ready pull request,
in the advisory `Branch policy` workflow, which runs the default-branch copy of
the check against the head and does not block a merge, so still run
`make verify-all` before pushing a change to an owned file. That workflow also
checks the `docs/adr/README.md` rows against the record files. Before running
`make verify-all` in a shallow clone (`git rev-parse --is-shallow-repository`
prints `true`), run `git fetch --unshallow` and check that the same command
then prints `false`: a plain fetch keeps the shallow boundary, so the
first-parent walk can stop before a scoped commit while the net diff still
lists its file, and the check can then report a scope fault the branch does
not have (`git fetch --unshallow` fails in a complete clone). Then, in every
clone, run `git fetch origin +refs/heads/main:refs/remotes/origin/main`; when
`origin` is a fork, run
`git fetch <canonical-remote> +refs/heads/main:refs/remotes/origin/main`. That
refspec writes `refs/remotes/origin/main` in single-branch clones and replaces
a stale fork `refs/remotes/origin/main`. Without `refs/remotes/origin/main`
(when `BULLSHIFT_SCOPE_BASE` is unset or empty), the branch check is skipped and the
skip is reported.
