# Fixture: An impl brief forbids a module-form command even with a verbosity option before the path.

task: impl
label: fixture-impl-verbose-module

Run `python3 -I -B -m unittest -v tests/test_workflow_pins.py`.

Check for doc-omits-behaviour when describing the code.
