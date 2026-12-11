from copy import deepcopy

from scripts.advisor_constraint_method_20261211 import constraint_method, PLANNING
from beta.catalog_release import default_configuration


def test_candidate_changes_only_planning_method_and_keeps_all_execution_policy():
    original = default_configuration('fixture-catalog')
    before = deepcopy(original)
    candidate = constraint_method(original)
    assert candidate['skills']['planning']['instructions'] == PLANNING
    candidate['skills']['planning']['instructions'] = before['skills']['planning']['instructions']
    assert candidate == before == original
