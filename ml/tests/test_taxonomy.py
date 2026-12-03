import re

from radar_ml.taxonomy import LABEL_SPECS, LABELS, TAXONOMY_VERSION, Label, spec_for


def test_every_enum_member_has_exactly_one_spec():
    assert len(LABEL_SPECS) == len(Label)
    assert set(LABELS) == set(Label)
    assert len(set(LABELS)) == len(LABELS)


def test_label_count_matches_approved_taxonomy():
    # 10 original labels + Security & Account (approved in Phase 0 review).
    assert len(LABELS) == 11
    assert Label.SECURITY_ACCOUNT in LABELS


def test_label_values_are_stable_snake_case_identifiers():
    for label in LABELS:
        assert re.fullmatch(r"[a-z]+(_[a-z]+)*", label.value)


def test_specs_have_display_names_and_definitions():
    for label in LABELS:
        spec = spec_for(label)
        assert spec.display_name.strip()
        assert len(spec.definition) > 20


def test_taxonomy_version_is_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", TAXONOMY_VERSION)
