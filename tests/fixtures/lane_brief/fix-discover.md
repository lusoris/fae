# Fixture: A fix brief with the discover-form command must pass.

task: fix
label: fixture-fix-discover

Run `python3 -I -B -m unittest discover -s tests -p 'test_lane_brief_policy.py'`.
