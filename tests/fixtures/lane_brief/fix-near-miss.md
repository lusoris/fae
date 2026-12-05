# Fixture: A fix brief refuses the first malformed discovery mention before checking for required strings.

task: fix
label: fixture-fix-near-miss

Missing final s: `python3 -I -B -m unittest discover -s test -p 'test_lane_brief_policy.py'`.
Double space: `python3 -I -B -m unittest  discover -s tests -p 'test_lane_brief_policy.py'`.
Uppercase subcommand: `python3 -I -m unittest DISCOVER -s tests`.

Check for doc-omits-behaviour when describing the code.
