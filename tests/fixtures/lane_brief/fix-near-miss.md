# Fixture: A fix brief still requires discovery when the command has a singular directory, an extra space, or uppercase DISCOVER.

task: fix
label: fixture-fix-near-miss

Missing final s: `python3 -I -B -m unittest discover -s test -p 'test_lane_brief_policy.py'`.
Double space: `python3 -I -B -m unittest  discover -s tests -p 'test_lane_brief_policy.py'`.
Uppercase subcommand: `python3 -I -m unittest DISCOVER -s tests`.
