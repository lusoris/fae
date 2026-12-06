# Contributing to fae

Thank you for contributing! This repository adheres strictly to the
**High-Integrity Systems Standard (HISS)** and modernized **NASA JPL
Power-of-10** rules.

## Core Directives & Verification

All changes must pass local verification before submitting:

```bash
make verify-all
```

### Test Dependencies

`make test` (invoked by `make verify-all`) runs the workflow pin oracle tests
in `tests/test_pin_oracle.py`, which require PyYAML and fail rather than skip
when it is missing. Install the hash-pinned package from
`requirements-test.txt` in an active virtual environment:

```bash
python3 -m pip install --require-hashes -r requirements-test.txt
```

Alternatively, install the distribution package (`python-yaml` on Arch Linux,
`python3-yaml` on Debian and Ubuntu, or `python3-pyyaml` on Fedora).

`requirements-test.txt` and `.config/semgrep/requirements.txt` are compiled
from `requirements-test.in` and `.config/semgrep/requirements.in` by the
`uv pip compile` command in each lock header. Renovate keeps both locks current
through its `pip-compile` manager (`pip_requirements` is disabled). To change a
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
