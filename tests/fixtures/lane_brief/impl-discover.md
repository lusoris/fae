# Fixture: An impl brief with the discover-form command must pass.

task: impl
label: fixture-impl-discover

python3 -I -B -m unittest discover -s tests -p test_lane_brief_policy.py
