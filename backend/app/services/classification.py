"""Loads the RADAR classifier artifact once per process and classifies parsed emails.

The artifact path comes from ``ml/artifacts/registry.json`` (repo checkout or container image).
Its SHA-256 is verified at load; a missing or tampered artifact disables classification (the
rest of RADAR keeps working) and is logged once.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

from app.core.logging import get_logger
from app.integrations.gmail.parser import ParsedMessage
from radar_ml.inference import ArtifactError, LinearClassifier, Prediction
from radar_ml.preprocessing import EmailInput

log = get_logger("radar.classifier")


def _registry_candidates() -> list[Path]:
    here = Path(__file__).resolve()
    env = os.environ.get("RADAR_CLASSIFIER_REGISTRY")
    return [
        p
        for p in [
            Path(env) if env else None,
            here.parents[3] / "ml/artifacts/registry.json",
            Path.cwd() / "ml/artifacts/registry.json",
            Path.cwd().parent / "ml/artifacts/registry.json",
        ]
        if p
    ]


@lru_cache(maxsize=1)
def get_classifier() -> LinearClassifier | None:
    for registry_path in _registry_candidates():
        if not registry_path.is_file():
            continue
        try:
            registry = json.loads(registry_path.read_text())
            entry = registry["artifacts"][registry["current"]]
            clf = LinearClassifier.load(registry_path.parent / entry["path"], entry["sha256"])
            log.info("classifier_loaded", version=clf.model_version)
            return clf
        except (ArtifactError, KeyError, OSError, ValueError) as exc:
            log.error("classifier_load_failed", error=str(exc)[:200])
            return None
    log.warning("classifier_unavailable", reason="registry.json not found")
    return None


def to_input(msg: ParsedMessage) -> EmailInput:
    return EmailInput(
        subject=msg.subject or "",
        body=msg.text,
        sender_address=msg.sender.address if msg.sender else "",
        sender_name=(msg.sender.name or "") if msg.sender else "",
        list_unsubscribe=msg.list_unsubscribe,
        precedence=msg.precedence,
        auto_submitted=msg.auto_submitted,
    )


def classify(msg: ParsedMessage) -> Prediction | None:
    clf = get_classifier()
    return clf.predict(to_input(msg)) if clf else None
