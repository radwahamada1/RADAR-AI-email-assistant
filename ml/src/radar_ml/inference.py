"""Pure-Python inference for the RADAR linear classifier (no numpy/sklearn at runtime).

Artifact format (JSON, never pickle — loading cannot execute code):
    {"format": "radar-linear-v1", "model_version", "taxonomy_version", "labels": [...],
     "vocabulary": {token: index}, "idf": [...], "sublinear_tf": true,
     "weights": {label: [[index, weight], ...]}, "intercepts": {label: b},
     "thresholds": {label: t}, "uncertainty_margin": m}
TF-IDF replicates scikit-learn's TfidfVectorizer(sublinear_tf=True, norm="l2", smooth_idf=True);
a parity test checks this against sklearn's own probabilities.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from radar_ml.preprocessing import EmailInput, tokens
from radar_ml.taxonomy import TAXONOMY_VERSION

FORMAT = "radar-linear-v1"


class ArtifactError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Prediction:
    scores: dict[str, float]
    labels: list[str]  # score >= threshold
    uncertain: list[str]  # |score - threshold| < margin
    model_version: str


class LinearClassifier:
    def __init__(self, data: dict[str, Any]) -> None:
        if data.get("format") != FORMAT:
            raise ArtifactError(f"unsupported artifact format {data.get('format')!r}")
        if data.get("taxonomy_version") != TAXONOMY_VERSION:
            raise ArtifactError(
                f"artifact taxonomy {data.get('taxonomy_version')} != code {TAXONOMY_VERSION}"
            )
        self.model_version: str = data["model_version"]
        self.labels: list[str] = list(data["labels"])
        self.vocabulary: dict[str, int] = data["vocabulary"]
        self.idf: list[float] = data["idf"]
        self.sublinear_tf: bool = bool(data.get("sublinear_tf", True))
        self.weights: dict[str, dict[int, float]] = {
            label: {int(i): float(w) for i, w in pairs} for label, pairs in data["weights"].items()
        }
        self.intercepts: dict[str, float] = data["intercepts"]
        self.thresholds: dict[str, float] = data["thresholds"]
        self.margin: float = float(data.get("uncertainty_margin", 0.1))

    @classmethod
    def load(cls, path: str | Path, expected_sha256: str | None = None) -> LinearClassifier:
        raw = Path(path).read_bytes()
        if expected_sha256 and hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise ArtifactError("classifier artifact hash mismatch (tampered or wrong file)")
        return cls(json.loads(raw))

    def vectorize(self, email: EmailInput) -> dict[int, float]:
        counts = Counter(t for t in tokens(email) if t in self.vocabulary)
        vec: dict[int, float] = {}
        for token, count in counts.items():
            idx = self.vocabulary[token]
            tf = 1.0 + math.log(count) if self.sublinear_tf else float(count)
            vec[idx] = tf * self.idf[idx]
        norm = math.sqrt(sum(v * v for v in vec.values()))
        return {i: v / norm for i, v in vec.items()} if norm else vec

    def scores(self, email: EmailInput) -> dict[str, float]:
        vec = self.vectorize(email)
        out: dict[str, float] = {}
        for label in self.labels:
            w = self.weights[label]
            z = self.intercepts[label] + sum(v * w.get(i, 0.0) for i, v in vec.items())
            out[label] = 1.0 / (1.0 + math.exp(-z)) if z > -700 else 0.0
        return out

    def is_uncertain(self, label: str, score: float) -> bool:
        """Within ``margin`` above the threshold, or within min(margin, threshold/2) below it.
        The lower band scales with the threshold so near-zero scores on labels with low
        thresholds are not flagged."""
        t = self.thresholds[label]
        return t - min(self.margin, t / 2) <= score < t + self.margin

    def predict(self, email: EmailInput) -> Prediction:
        scores = self.scores(email)
        labels = [lab for lab in self.labels if scores[lab] >= self.thresholds[lab]]
        uncertain = [lab for lab in self.labels if self.is_uncertain(lab, scores[lab])]
        return Prediction(
            scores={k: round(v, 4) for k, v in scores.items()},
            labels=labels,
            uncertain=uncertain,
            model_version=self.model_version,
        )
