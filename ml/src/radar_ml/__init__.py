"""RADAR machine-learning package.

Single source of truth for the label taxonomy and (from Phase 3) the preprocessing and
inference code used by both the training pipeline and the backend.
"""

from radar_ml.taxonomy import LABELS, TAXONOMY_VERSION, Label

__all__ = ["LABELS", "TAXONOMY_VERSION", "Label"]
