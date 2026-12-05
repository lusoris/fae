# Fixture: A fix brief with discovery also refuses a module command targeting testsuite_probe.

task: fix
label: fixture-fix-testsuite-prefix

python3 -I -B -m unittest discover -s tests -p test_lane_brief_policy.py
Run `python3 -I -m unittest testsuite_probe`.

Check for doc-omits-behaviour when describing the code.
