# Fixture: A tab after the colon still selects impl and rejects a module-only command.

task:	impl
label: fixture-impl-module-only

Run `python3 -I -m unittest tests.test_workflow_pins`.

Check for doc-omits-behaviour when describing the code.
