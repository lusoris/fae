task: fix
python3 -I -m unittest discover -s tests
python3 -I -m \
  unittest tests.test_workflow_pins
