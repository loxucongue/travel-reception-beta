from copy import deepcopy
from beta.catalog_release import default_configuration
from scripts.advisor_contact_completion_20261211 import contact_completion


def test_contact_completion_replaces_one_method_without_changing_scope_or_permissions():
    source=default_configuration('test');before=deepcopy(source)
    candidate=contact_completion(source)
    assert source==before
    replacement=candidate['skills']['contact']
    assert replacement!=before['skills']['contact']
    candidate['skills']['contact']=deepcopy(before['skills']['contact'])
    assert candidate==before
