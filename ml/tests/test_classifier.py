import hashlib
import json
from pathlib import Path

import pytest

from radar_ml.inference import ArtifactError, LinearClassifier
from radar_ml.preprocessing import EmailInput, strip_quoted, tokens
from radar_ml.synthetic import FAMILIES, generate
from radar_ml.taxonomy import LABELS

ARTIFACTS = Path(__file__).resolve().parents[1] / "artifacts"
REGISTRY = json.loads((ARTIFACTS / "registry.json").read_text())
CURRENT = REGISTRY["artifacts"][REGISTRY["current"]]


@pytest.fixture(scope="module")
def clf() -> LinearClassifier:
    return LinearClassifier.load(ARTIFACTS / CURRENT["path"], CURRENT["sha256"])


def test_registry_hash_matches_artifact():
    raw = (ARTIFACTS / CURRENT["path"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == CURRENT["sha256"]


def test_tampered_artifact_is_rejected(tmp_path: Path):
    path = tmp_path / "model.json"
    path.write_bytes((ARTIFACTS / CURRENT["path"]).read_bytes() + b" ")
    with pytest.raises(ArtifactError, match="hash"):
        LinearClassifier.load(path, CURRENT["sha256"])


def test_wrong_format_or_taxonomy_rejected():
    with pytest.raises(ArtifactError):
        LinearClassifier({"format": "pickle"})
    with pytest.raises(ArtifactError, match="taxonomy"):
        LinearClassifier({"format": "radar-linear-v1", "taxonomy_version": "0.0.1"})


def test_outputs_cover_every_label_with_probabilities(clf: LinearClassifier):
    pred = clf.predict(EmailInput(subject="Hello", body="Just checking in."))
    assert set(pred.scores) == {label.value for label in LABELS}
    assert all(0.0 <= s <= 1.0 for s in pred.scores.values())
    assert pred.model_version == REGISTRY["current"]


@pytest.mark.parametrize(
    ("email", "expected"),
    [
        (
            EmailInput(
                "Interview invitation: Backend Engineer",
                "We'd like to invite you to an interview for the Backend Engineer position on Thursday at 2pm. Please confirm your availability.",
                "talent@northwind.example.com",
                "Priya",
            ),
            {"job_application"},
        ),
        (
            EmailInput(
                "Your verification code",
                "Your verification code is 482913. It expires in 10 minutes. Never share this code.",
                "no-reply@accounts.example.com",
            ),
            {"security_account"},
        ),
        (
            EmailInput(
                "48h only: 40% off everything",
                "Black week sale! 40% off all shoes with code SAVE40. Shop now.",
                "deals@shop.example.com",
                list_unsubscribe=True,
            ),
            {"promotions"},
        ),
        (
            EmailInput(
                "Your flight to Lisbon: check-in open",
                "Check-in is now open for your flight to Lisbon on Friday departing 08:35. Boarding pass attached.",
                "noreply@air.example.com",
            ),
            {"travel"},
        ),
    ],
)
def test_clear_cases(clf: LinearClassifier, email: EmailInput, expected: set[str]):
    assert expected <= set(clf.predict(email).labels)


def test_invariance_to_person_names(clf: LinearClassifier):
    base = "Hi {n}, are you coming to Sunday lunch? Mum is making lasagne. Let me know by Friday!"
    a = clf.scores(EmailInput("Sunday lunch?", base.format(n="Ada"), "x@family.example.com", "X"))
    b = clf.scores(EmailInput("Sunday lunch?", base.format(n="Kwame"), "x@family.example.com", "X"))
    assert max(abs(a[k] - b[k]) for k in a) < 0.02


def test_unsubscribe_footer_raises_bulk_labels(clf: LinearClassifier):
    body = "Here are this week's top stories on design systems, curated by our editors."
    plain = clf.scores(EmailInput("This week in design", body, "news@digest.example.com"))
    bulk = clf.scores(
        EmailInput(
            "This week in design",
            body + " Unsubscribe | Manage preferences",
            "news@digest.example.com",
            list_unsubscribe=True,
        )
    )
    assert bulk["newsletters"] + bulk["promotions"] > plain["newsletters"] + plain["promotions"]


def test_uncertain_labels_are_near_threshold(clf: LinearClassifier):
    pred = clf.predict(EmailInput("Quick question", "Can you send me the file?"))
    for label in pred.uncertain:
        assert abs(pred.scores[label] - clf.thresholds[label]) < clf.margin + 1e-4


def test_tiny_scores_on_low_threshold_labels_are_not_uncertain(clf: LinearClassifier):
    t = 0.1
    clf.thresholds["personal"], saved = t, clf.thresholds["personal"]
    try:
        assert not clf.is_uncertain("personal", 0.04)
        assert clf.is_uncertain("personal", 0.07) and clf.is_uncertain("personal", 0.15)
    finally:
        clf.thresholds["personal"] = saved


def test_synthetic_splits_never_share_templates():
    rows = generate(per_family=40)
    seen: dict[tuple[str, int], set[str]] = {}
    for r in rows:
        seen.setdefault((r["family"], r["template"]), set()).add(r["split"])
    assert all(len(splits) == 1 for splits in seen.values())
    assert {r["split"] for r in rows} == {"train", "validation", "test"}
    assert {lab for f in FAMILIES for lab in f.labels} == set(LABELS)


def test_generator_is_deterministic_and_fictional():
    assert generate(per_family=5) == generate(per_family=5)
    for r in generate(per_family=5):
        assert r["sender_address"].endswith((".example.com", ".test"))


def test_preprocessing_is_deterministic_and_strips_quotes():
    email = EmailInput(
        "Re: plan",
        "Sounds good, see you at 3pm.\n\nOn Mon, Ada wrote:\n> old text\n> more",
        "a@b.example.com",
        "A",
    )
    assert tokens(email) == tokens(email)
    assert "old" not in tokens(email)
    assert strip_quoted("keep\n> drop") == "keep"
    assert "amounttoken" in tokens(EmailInput("Invoice", "Total $42.00 due"))
