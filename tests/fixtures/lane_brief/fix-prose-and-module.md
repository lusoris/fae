# Fixture: A discovery mention in prose is refused before the later module-form command.

task: fix
label: fixture-fix-prose-and-module

The usual discovery form is `-m unittest discover -s tests`.

Run `python3 -I -m unittest tests.test_workflow_pins`.

Check for doc-omits-behaviour when describing the code.
