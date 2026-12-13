# Fixture: A no-space fix header still selects fix and rejects a module-only command.

task:fix
label: fixture-fix-module-only

Run `python3 -I -m unittest tests.test_workflow_pins`.

Check for doc-omits-behaviour when describing the code.
