task: fix
python3 -I -m unittest discover -s tests
python3 -I -B -m unittest discover -s tests -p test_*.py

Check for doc-omits-behaviour when describing the code.
