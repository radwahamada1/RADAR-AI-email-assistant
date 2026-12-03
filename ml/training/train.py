"""Train, evaluate and package the RADAR classifier (reproducible: fixed seeds, hashed data).

    uv run --package radar-ml --extra train python ml/training/train.py

Outputs:
  ml/data/manifests/synthetic-v1.json         dataset manifest (counts + content hash)
  ml/artifacts/<version>/model.json           inference artifact (JSON, no pickle)
  ml/artifacts/<version>/metrics.json         evaluation report
  ml/artifacts/registry.json                  version → sha256 (backend verifies at load)
  docs/ML_MODEL_CARD.md                       generated model card

All metrics are on SYNTHETIC data with held-out templates. They show that the pipeline works
and how well the model generalises to unseen *phrasing*. They are not real-world accuracy.
"""

from __future__ import annotations

import hashlib
import json
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, hamming_loss, precision_recall_fscore_support

from radar_ml.inference import FORMAT, LinearClassifier
from radar_ml.preprocessing import EmailInput, tokens
from radar_ml.synthetic import generate
from radar_ml.taxonomy import LABELS, TAXONOMY_VERSION

ROOT = Path(__file__).resolve().parents[2]
VERSION = "radar-clf-1.0.0-synthetic"
SEED = 20261126
LABEL_NAMES = [label.value for label in LABELS]

# Rung 0: keyword/header rules (the floor any learned model must beat clearly).
RULES: dict[str, list[str]] = {
    "business": ["contract", "proposal", "client", "vendor", "budget", "roadmap", "board"],
    "customer_support": ["ticket", "support", "case", "help desk", "troubleshoot"],
    "events": ["invite", "invitation", "webinar", "meetup", "conference", "rsvp", "workshop"],
    "finance": ["invoice", "payment", "receipt", "refund", "statement", "salary", "$", "€", "£"],
    "job_application": ["application", "interview", "recruiter", "candidate", "position", "hiring"],
    "newsletters": ["newsletter", "issue", "digest", "this week", "roundup", "edition"],
    "personal": ["mum", "birthday", "miss you", "dinner", "party", "photos"],
    "promotions": ["% off", "sale", "discount", "offer", "shop now", "free shipping"],
    "reminders": ["reminder", "don't forget", "due", "renew", "expires"],
    "security_account": [
        "sign-in",
        "password",
        "verification code",
        "security",
        "confirm your email",
    ],
    "travel": ["flight", "hotel", "boarding", "itinerary", "check-in", "booking", "train"],
}


def to_input(row: dict[str, Any]) -> EmailInput:
    return EmailInput(
        subject=row["subject"],
        body=row["body"],
        sender_address=row["sender_address"],
        sender_name=row["sender_name"],
        list_unsubscribe=row["list_unsubscribe"],
        precedence=row["precedence"],
    )


def label_matrix(rows: list[dict[str, Any]]) -> np.ndarray:
    return np.array([[1 if lab in r["labels"] else 0 for lab in LABEL_NAMES] for r in rows])


def rules_predict(rows: list[dict[str, Any]]) -> np.ndarray:
    out = []
    for r in rows:
        text = f"{r['subject']} {r['body']}".lower()
        out.append([1 if any(k in text for k in RULES[lab]) else 0 for lab in LABEL_NAMES])
    return np.array(out)


def metrics(y: np.ndarray, pred: np.ndarray) -> dict[str, Any]:
    p, r, f, s = precision_recall_fscore_support(y, pred, zero_division=0)
    return {
        "micro_f1": round(float(f1_score(y, pred, average="micro", zero_division=0)), 4),
        "macro_f1": round(float(f1_score(y, pred, average="macro", zero_division=0)), 4),
        "subset_accuracy": round(float((y == pred).all(axis=1).mean()), 4),
        "hamming_loss": round(float(hamming_loss(y, pred)), 4),
        "per_label": {
            lab: {
                "precision": round(float(p[i]), 4),
                "recall": round(float(r[i]), 4),
                "f1": round(float(f[i]), 4),
                "support": int(s[i]),
            }
            for i, lab in enumerate(LABEL_NAMES)
        },
    }


def bootstrap_ci(y: np.ndarray, pred: np.ndarray, n: int = 1000) -> tuple[float, float]:
    rng = np.random.default_rng(SEED)
    scores = []
    for _ in range(n):
        idx = rng.integers(0, len(y), len(y))
        scores.append(f1_score(y[idx], pred[idx], average="micro", zero_division=0))
    lo, hi = np.percentile(scores, [2.5, 97.5])
    return round(float(lo), 4), round(float(hi), 4)


def tune_thresholds(y: np.ndarray, probs: np.ndarray) -> dict[str, float]:
    grid = np.round(np.arange(0.10, 0.91, 0.05), 2)
    out = {}
    for i, lab in enumerate(LABEL_NAMES):
        best = max(
            grid,
            key=lambda t: (f1_score(y[:, i], probs[:, i] >= t, zero_division=0), -abs(t - 0.5)),
        )
        out[lab] = float(best)
    return out


def main() -> int:
    random.seed(SEED)
    np.random.seed(SEED)
    rows = generate(seed=SEED)
    data_hash = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    splits = {s: [r for r in rows if r["split"] == s] for s in ("train", "validation", "test")}
    manifest = {
        "dataset": "synthetic-v1",
        "generator": "radar_ml.synthetic.generate",
        "seed": SEED,
        "sha256": data_hash,
        "counts": {s: len(v) for s, v in splits.items()},
        "label_counts": {
            s: {lab: sum(lab in r["labels"] for r in v) for lab in LABEL_NAMES}
            for s, v in splits.items()
        },
        "split_rule": "per family: last body template = test, second-to-last = validation, rest = train",
    }
    (ROOT / "ml/data/manifests").mkdir(parents=True, exist_ok=True)
    (ROOT / "ml/data/manifests/synthetic-v1.json").write_text(json.dumps(manifest, indent=2) + "\n")

    vectorizer = TfidfVectorizer(
        analyzer=lambda row: tokens(to_input(row)), min_df=2, max_features=20000, sublinear_tf=True
    )
    x_train = vectorizer.fit_transform(splits["train"])
    x_val, x_test = vectorizer.transform(splits["validation"]), vectorizer.transform(splits["test"])
    y_train, y_val, y_test = (label_matrix(splits[s]) for s in ("train", "validation", "test"))

    models = []
    for i, _lab in enumerate(LABEL_NAMES):
        clf = LogisticRegression(
            C=4.0, class_weight="balanced", solver="liblinear", max_iter=3000, random_state=SEED
        )
        clf.fit(x_train, y_train[:, i])
        models.append(clf)

    def probs(x: Any) -> np.ndarray:
        return np.column_stack([m.predict_proba(x)[:, 1] for m in models])

    thresholds = tune_thresholds(y_val, probs(x_val))
    p_test = probs(x_test)
    pred_test = np.column_stack(
        [p_test[:, i] >= thresholds[lab] for i, lab in enumerate(LABEL_NAMES)]
    ).astype(int)
    model_metrics = metrics(y_test, pred_test)
    model_metrics["micro_f1_ci95"] = bootstrap_ci(y_test, pred_test)
    rules_metrics = metrics(y_test, rules_predict(splits["test"]))

    vocab = {tok: int(i) for tok, i in vectorizer.vocabulary_.items()}
    artifact = {
        "format": FORMAT,
        "model_version": VERSION,
        "taxonomy_version": TAXONOMY_VERSION,
        "labels": LABEL_NAMES,
        "vocabulary": dict(sorted(vocab.items(), key=lambda kv: kv[1])),
        "idf": [round(float(v), 8) for v in vectorizer.idf_],
        "sublinear_tf": True,
        "weights": {
            lab: [
                [int(j), round(float(w), 8)]
                for j, w in enumerate(models[i].coef_[0])
                if abs(w) > 1e-6
            ]
            for i, lab in enumerate(LABEL_NAMES)
        },
        "intercepts": {
            lab: round(float(models[i].intercept_[0]), 8) for i, lab in enumerate(LABEL_NAMES)
        },
        "thresholds": thresholds,
        "uncertainty_margin": 0.1,
        "training": {"dataset_sha256": data_hash, "seed": SEED},
    }
    out_dir = ROOT / "ml/artifacts" / VERSION
    out_dir.mkdir(parents=True, exist_ok=True)
    model_path = out_dir / "model.json"
    model_path.write_text(json.dumps(artifact, separators=(",", ":")))
    sha = hashlib.sha256(model_path.read_bytes()).hexdigest()

    # Parity: pure-Python inference must reproduce sklearn's probabilities.
    pure = LinearClassifier.load(model_path, sha)
    diffs, latencies = [], []
    for row, expected in zip(splits["test"], p_test, strict=True):
        start = time.perf_counter()
        scores = pure.scores(to_input(row))
        latencies.append((time.perf_counter() - start) * 1000)
        diffs.extend(abs(scores[lab] - float(expected[i])) for i, lab in enumerate(LABEL_NAMES))
    parity = max(diffs)
    if parity > 1e-5:
        print(f"PARITY FAILURE: max diff {parity}", file=sys.stderr)
        return 1

    report = {
        "model_version": VERSION,
        "dataset": manifest,
        "evaluation_split": "test (held-out templates)",
        "model": model_metrics,
        "rules_baseline": rules_metrics,
        "thresholds": thresholds,
        "parity_max_abs_diff": parity,
        "latency_ms": {
            "p50": round(statistics.median(latencies), 3),
            "p95": round(sorted(latencies)[int(len(latencies) * 0.95)], 3),
        },
        "vocabulary_size": len(vocab),
        "artifact_sha256": sha,
        "artifact_bytes": model_path.stat().st_size,
        "real_world_evaluation": "NOT AVAILABLE: no consented real gold set yet (see ML_STRATEGY §3.4)",
    }
    (out_dir / "metrics.json").write_text(json.dumps(report, indent=2) + "\n")
    registry = {
        "current": VERSION,
        "artifacts": {VERSION: {"path": f"{VERSION}/model.json", "sha256": sha}},
    }
    (ROOT / "ml/artifacts/registry.json").write_text(json.dumps(registry, indent=2) + "\n")
    write_model_card(report)
    print(
        json.dumps(
            {
                k: report[k]
                for k in ("model_version", "artifact_sha256", "parity_max_abs_diff", "latency_ms")
            },
            indent=2,
        )
    )
    print(
        "model micro-F1",
        model_metrics["micro_f1"],
        model_metrics["micro_f1_ci95"],
        "| rules micro-F1",
        rules_metrics["micro_f1"],
    )
    return 0


def write_model_card(r: dict[str, Any]) -> None:
    m, b = r["model"], r["rules_baseline"]
    rows = "\n".join(
        f"| {lab} | {v['precision']:.3f} | {v['recall']:.3f} | {v['f1']:.3f} | {v['support']} | {b['per_label'][lab]['f1']:.3f} |"
        for lab, v in m["per_label"].items()
    )
    card = f"""# RADAR Classifier — Model Card

_Generated by `ml/training/train.py`. Do not edit by hand; re-run training instead._

| | |
|---|---|
| Version | `{r["model_version"]}` |
| Artifact | `ml/artifacts/{r["model_version"]}/model.json` ({r["artifact_bytes"] // 1024} KB, sha256 `{r["artifact_sha256"][:16]}…`) |
| Task | Multi-label email categorisation, 11 labels (taxonomy v{TAXONOMY_VERSION}) |
| Model | TF-IDF (subject + body unigrams/bigrams + header flags, sublinear tf, l2) → one logistic regression per label, per-label thresholds tuned on validation |
| Runtime | Pure Python, no numpy/sklearn; p50 {r["latency_ms"]["p50"]} ms, p95 {r["latency_ms"]["p95"]} ms per email (this machine) |
| Train/serve parity | max |p_sklearn − p_runtime| = {r["parity_max_abs_diff"]:.2e} on the test split |

## ⚠️ What these numbers mean

All results are on **synthetic data** produced by `radar_ml.synthetic` (fictional emails generated from templates; dataset sha256 `{r["dataset"]["sha256"][:16]}…`). The test split uses **body templates never seen in training**. It measures generalisation to unseen phrasing within known email types, which is easier than real mail.

**Real-world accuracy is unknown.** It will be measured on a consented, locally-labelled gold set (ML_STRATEGY §3.4) before any accuracy claim is made. In the product, low-confidence labels are shown as *uncertain*, and users can correct labels. Corrections are stored for evaluation.

## Results on held-out synthetic templates (n = {r["dataset"]["counts"]["test"]})

| Metric | Model | Rules baseline |
|---|---|---|
| Micro-F1 | **{m["micro_f1"]:.3f}** (95% CI {m["micro_f1_ci95"][0]:.3f}–{m["micro_f1_ci95"][1]:.3f}) | {b["micro_f1"]:.3f} |
| Macro-F1 | {m["macro_f1"]:.3f} | {b["macro_f1"]:.3f} |
| Subset accuracy | {m["subset_accuracy"]:.3f} | {b["subset_accuracy"]:.3f} |
| Hamming loss | {m["hamming_loss"]:.4f} | {b["hamming_loss"]:.4f} |

| Label | Precision | Recall | F1 | Support | Rules F1 |
|---|---|---|---|---|---|
{rows}

## Intended use and limitations
- **Intended use:** first-pass categorisation inside RADAR, used for filtering, priority scoring and to decide which emails are worth an LLM call. Not a decision-maker on its own.
- **Known limitations:**
  - template-based training data, English only;
  - no exposure to real newsletters, HTML-heavy marketing, threads or forwarded chains;
  - the sender domain is not used as a feature (deliberately, to avoid memorising senders);
  - expect lower accuracy on real mail until retrained with real labelled data.
- **Data:** no real emails were used. The generator uses fictional names and reserved domains.
- **Retraining:** `uv run --package radar-ml --extra train python ml/training/train.py`. It writes a new versioned artifact and updates `ml/artifacts/registry.json`; the backend verifies the hash at load.
"""
    (ROOT / "docs/ML_MODEL_CARD.md").write_text(card)


if __name__ == "__main__":
    raise SystemExit(main())
