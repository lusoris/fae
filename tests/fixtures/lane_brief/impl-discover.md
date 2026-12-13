# Fixture: An impl brief with the discover-form command and the required review class passes.

task: impl
label: fixture-impl-discover

python3 -I -B -m unittest discover -s tests -p test_lane_brief_policy.py

Check for doc-omits-behaviour when describing the code.
