# Fixture: A fix brief satisfies discovery with a command after the 20-line task window.

task: fix
label: fixture-fix-discover-late

Context line 06.
Context line 07.
Context line 08.
Context line 09.
Context line 10.
Context line 11.
Context line 12.
Context line 13.
Context line 14.
Context line 15.
Context line 16.
Context line 17.
Context line 18.
Context line 19.
Context line 20.
Context line 21.

python3 -I -B -m unittest discover -s tests -p test_lane_brief_policy.py

Check for doc-omits-behaviour when describing the code.
