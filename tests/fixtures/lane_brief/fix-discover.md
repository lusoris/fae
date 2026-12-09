# Fixture: A fix brief with the discover-form command and the required review class passes.

task: fix
label: fixture-fix-discover

python3 -I -B -m unittest discover -s tests -p test_lane_brief_policy.py

Check for doc-omits-behaviour when describing the code.
