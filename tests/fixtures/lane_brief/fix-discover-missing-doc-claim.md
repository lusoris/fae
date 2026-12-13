# Fixture: A fix brief with a discovery command is refused when it omits the required documentation review class.

task: fix
label: fixture-fix-discover-missing-doc-claim

python3 -I -B -m unittest discover -s tests -p test_lane_brief_policy.py
