"""Tests for the shared cause catalogue."""

from catalog import load_catalog


def test_catalog_has_21_causes():
    assert len(load_catalog()) == 21


def test_each_group_has_the_expected_count():
    groups = [c.group for c in load_catalog().values()]
    assert groups.count("well") == 9
    assert groups.count("shared") == 6
    assert groups.count("planned") == 3
    assert groups.count("no_real_loss") == 3


def test_can_affect_respects_well_and_lift_type():
    causes = load_catalog()
    # Hydrates only affect gas wells, which is how the freeze red herring gets rejected
    assert causes["hydrates_freeze"].can_affect("gas", "natural_flow")
    assert not causes["hydrates_freeze"].can_affect("oil", "esp")
    # A power outage only stops electrically lifted wells
    assert causes["power_outage"].can_affect("oil", "esp")
    assert not causes["power_outage"].can_affect("gas", "natural_flow")
    # ESP failure needs an ESP
    assert not causes["esp_failure"].can_affect("oil", "rod_pump")


def test_every_cause_has_a_data_signature_with_records():
    for cause in load_catalog().values():
        assert cause.data_signature.records, f"{cause.id} has no typical records"
