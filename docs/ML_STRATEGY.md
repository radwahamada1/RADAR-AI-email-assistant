# RADAR — ML Strategy (Phase 0)

> Status: **Proposed.** No data has been collected and no model has been trained. This document contains **no performance numbers**; every metric RADAR reports later will come from a run whose config, data manifest hash and code commit are recorded in `ml/reports/<run_id>/`.

---

## 1. What the classifier is for (and not for)

**Job:** for every synced email, output a calibrated probability for each of N labels, cheaply (target p95 < 50 ms on one CPU core), deterministically, without network access.

**Downstream uses:** filtering in the Smart Inbox, a priority-score feature, and the **LLM gate** (skip the LLM for confidently-promotional mail).

**Not its job:** priority, "action required", deadlines, entities. Those are either deterministic features or LLM extraction. Keeping the classifier to topical categories keeps the labeling task well-defined.

---

## 2. Taxonomy

Multi-label, 11 labels. An email can have 0..k labels (empty set = "Other", shown as *Uncategorized*).

| Label | Definition (draft — the annotation guideline will add positive/negative examples) |
|---|---|
| Business | Work/professional correspondence not covered by a more specific label (clients, colleagues, vendors, academic/admin) |
| Customer Support | Support tickets, help-desk replies, service status about the user's own account/order |
| Events | Invitations, registrations, event logistics, webinars, meetups |
| Finance | Bills, invoices, payments, bank/card statements, receipts, payroll, taxes |
| Job Application | Recruiting and hiring: applications, ATS confirmations, assessments, interviews, offers, rejections, recruiter outreach |
| Newsletters | Recurring editorial content the user subscribed to |
| Personal | Messages from individuals in a personal capacity (friends, family) |
| Promotions | Marketing, sales, discounts, product announcements |
| Reminders | Automated or human reminders of something scheduled or due (appointments, renewals, due dates) |
| Security & Account | Account security and access: one-time codes, sign-in alerts, password resets, verification emails, account or permission changes *(added in Phase 0 review)* |
| Travel | Bookings, itineraries, check-in, boarding passes, travel changes |

Notes:
- Overlaps are expected and allowed: an interview invite is `Job Application` + `Events`; a flight receipt is `Travel` + `Finance`.
- Labels are defined once in `ml/src/radar_ml/taxonomy.py` (taxonomy version `1.0.0`, 11 labels). Any change bumps the version and invalidates comparisons with earlier runs.

---

## 3. Dataset strategy

### 3.1 What exists publicly — and why it's not enough

| Source | Content | License / terms | Usable for | Problems |
|---|---|---|---|---|
| Enron email corpus (CMU release) | ~500k corporate emails, 2000–2002 | Released into the public record via FERC; no explicit open license | Business, some Personal/Events/Reminders | Real people's PII; 20-year-old corporate language; no modern consumer mail (no ATS, no e-commerce) |
| SpamAssassin public corpus | Spam/ham, early 2000s | Published for research use | Weak signal for Promotions | Spam ≠ Promotions; dated |
| TREC 2005/2007 spam corpora | Spam/ham | Research agreement | Same as above | Same as above |
| Kaggle / Hugging Face "email classification" datasets | Varies | Frequently unclear or scraped provenance | — | **Not used unless the license and provenance are verified and documented** |
| Avocado (LDC) | Corporate email | Paid LDC license | — | Cost, restrictive terms |

**Conclusion:** no legitimate public dataset covers RADAR's 10-label consumer taxonomy. We need three data tiers with different roles.

### 3.2 Three data tiers

| Tier | Source | Role | Stored where | Committed to git? |
|---|---|---|---|---|
| **T1 Synthetic** | Generated with Claude from a parameterized spec | Training (bulk), unit tests, public fixtures | `ml/data/synthetic/` (regenerable) | Generation **specs** and a small sample yes; bulk data no (regenerable, hash-pinned) |
| **T2 Real, consented, labeled ("gold")** | Your own mailbox + volunteers who give written consent, labeled locally | **Validation, threshold tuning, final test, model selection** | Encrypted, on the labeler's machine / private bucket | **Never** |
| **T3 Real, weakly labeled (optional)** | Gmail system categories (Promotions/Social/Updates/Forums) from consenting donors' mailboxes | Additional training signal for Promotions/Newsletters | Same as T2 | Never |

Real data is what we measure on. Synthetic data is only a training aid, and **a model is never selected or reported based on synthetic test scores.**

### 3.3 Synthetic generation (T1)

- **Spec-driven, not "write me 2,000 emails":** a YAML spec enumerates label combinations (including multi-label and empty-set), sender archetypes (person, company, ATS such as Greenhouse/Lever/Workday-style, bank, airline, SaaS), tone, length buckets, formatting noise (HTML remnants, signatures, quoted replies, footers, unsubscribe text), locale/date formats, and **hard negatives** (a promotional email *about* jobs, a newsletter that mentions an event).
- **Fictional entities only:** generated names/companies from a seeded fake-entity list; reserved domains (`example.com`, `.test`) for addresses; no real people.
- **Label assignment:** the label set is chosen *before* generation (it's the prompt's target), then a second, independent LLM pass plus a sample human review checks the email actually fits. Mismatches are dropped, not relabeled silently.
- **Anti-shortcut checks:** template/phrase frequency analysis, near-duplicate removal (MinHash), and a "can a bag-of-words model tell synthetic from real?" probe on T2 to measure the distribution gap.
- Generation is reproducible: spec version + model + seed + prompt version are recorded in the manifest.

### 3.4 Gold set (T2) — privacy-preserving collection

1. Donor runs a **local** export script (Gmail API, read-only, their own OAuth client) → data stays on their machine.
2. Local PII redaction pass (emails, phones, addresses, account numbers, names via NER) with manual spot-check. Redaction is applied *before* anything is shared with another person.
3. Labeling in a small local tool (Phase 3) using the annotation guideline; double-labeling on a ~15% subset to measure inter-annotator agreement (Cohen's/Krippendorff's κ per label). Labels with poor agreement get their definitions revised before training.
4. Target size: 600–1,000 emails, stratified so each of the 11 labels has ≥40 positives (below that, per-label F1 confidence intervals are too wide to be useful — we will report the CIs either way).
5. Split **by time and by sender domain** (see §4) into validation / test. Test is opened once per model-selection decision, not per experiment.
6. Consent form states purpose, retention (deleted after model release + N months), and right to withdraw.

### 3.5 In-product feedback (later, opt-in)

User corrections ("not Promotions", "this is Finance") are stored as `classification_feedback`. They are used to **evaluate** drift by default; using them for **training** requires separate explicit opt-in, and is out of scope for the MVP.

---

## 4. Leakage prevention

- **Group splits:** all messages in a Gmail thread go to the same split; sender domains are grouped so the model can't memorize `@acme-recruiting.example` → Job Application across splits.
- **Near-duplicate dedup across splits** (MinHash/Jaccard over shingles) — newsletters and receipts are highly templated.
- **Temporal split for T2:** validation/test emails are newer than training emails where real data is used for training.
- **Preprocessing is fit on train only** (TF-IDF vocabulary, scalers, label thresholds).
- A unit test asserts no thread id / near-duplicate hash appears in more than one split.

---

## 5. Preprocessing (shared by training and serving)

`radar_ml.preprocessing` — one implementation, imported by both.

1. Input: `subject`, `from` (display name + domain), `text body` (already sanitized from HTML by the backend parser), selected headers (`List-Unsubscribe` presence, `Precedence: bulk`, `Auto-Submitted`).
2. Strip quoted replies and signatures (heuristics; tested on fixtures).
3. Normalize whitespace, unicode (NFKC), URLs → `<URL:domain>`, numbers/amounts → typed tokens (`<AMOUNT>`, `<DATE>`), email addresses → `<EMAIL:domain>`.
4. Truncate to a fixed token budget (head-weighted: subject + first N tokens).
5. Header features are passed as explicit tokens/features (e.g. `__has_list_unsubscribe__`) — strong, cheap, honest signals.

---

## 6. Models — experiment ladder

Each rung is only climbed if the previous one leaves measurable headroom on the **real validation set**, within the latency budget.

| Rung | Model | Why include it |
|---|---|---|
| 0 | Rules/keyword + header heuristics | The floor: any learned model must beat this clearly |
| 1 | TF-IDF (word + char n-grams) → One-vs-Rest Logistic Regression (and LinearSVC + calibration) | Strong, fast, interpretable baseline |
| 2 | Frozen sentence-embedding model (small, CPU-friendly, ONNX) → per-label logistic heads | Better semantic generalization from synthetic → real with tiny inference cost |
| 3 | Fine-tuned small transformer (e.g. DistilBERT/MiniLM-class) with BCE multi-label head, exported to ONNX | Only if rung 2 leaves real headroom; costs more to train/serve |
| Ref | Claude zero-shot classifier on the gold set | **Reference only** (to know the ceiling and to pre-label); not used for every email (cost, privacy, latency) |

**Selection rule:** choose the simplest model whose micro-F1 on real validation data is within the bootstrap 95% CI of the best model and meets p95 latency. Ties go to the cheaper/more interpretable model.

---

## 7. Evaluation protocol

Reported for every run, on each split, **with synthetic and real results in separate tables**:

- Micro / macro / weighted F1, per-label precision, recall, F1, support
- Subset accuracy, Hamming loss, label cardinality (predicted vs true)
- PR-AUC per label
- Calibration: per-label reliability, Expected Calibration Error, Brier score
- 95% bootstrap confidence intervals (1,000 resamples) for headline metrics
- Confusion of co-occurring labels (which pairs get mixed up)
- Latency (p50/p95) and model size

### Thresholds and uncertainty

- **Per-label thresholds** tuned on the real validation set to maximize F1 (or a configured precision floor for labels where false positives hurt, e.g. Finance). Global threshold is reported as a comparison only.
- **Calibration** (Platt / isotonic on validation) before thresholding, so "0.8" means roughly 80%.
- **Uncertainty band:** a prediction with `|p − threshold| < margin` (margin per label, tuned on validation) is marked `uncertain` and displayed as such in the UI.
- Thresholds are stored in the artifact, not in code, and are configurable per user only as a *global sensitivity* offset (to avoid per-user thresholds drifting into nonsense).

### Required ML tests (in `ml/tests/`)

- Split integrity (no thread/dup leakage); preprocessing determinism; train/serve parity (same input → same features in both code paths)
- Inference contract: output has every label, probabilities in [0,1], thresholds applied, uncertainty flag correct
- **Regression gate in CI:** a small, committed *synthetic* evaluation set with a minimum score the current artifact must exceed — this catches broken pipelines, it is *not* a quality claim
- Behavioral tests (CheckList-style): invariance (changing a person's name doesn't change the label), directional (adding "unsubscribe" footer raises Promotions/Newsletters score), and a curated set of hard negatives

---

## 8. Reproducibility and artifacts

- `ml/training/configs/*.yaml` fully specifies a run (data manifest, featurizer, model, hyperparameters, seed).
- `ml/data/manifests/*.json` lists sample ids + content hashes for each split, so the exact data is identifiable without committing it.
- `make train CONFIG=…` → `ml/artifacts/<version>/` containing model (skops/ONNX), thresholds, calibration, label list, taxonomy version, preprocessing version, metrics, SHA-256 of every file.
- `ml/artifacts/registry.json` (committed) maps version → hashes → report. The backend loads a pinned version and **verifies hashes at startup**.
- **No pickle.** sklearn models via `skops` with an allowlist of types; transformers via ONNX. Loading an untrusted pickle is arbitrary code execution.
- Artifacts are never overwritten; new versions are new directories (rule 11 of the brief).
- Model card (`docs/ML_MODEL_CARD.md`) is generated from the chosen run's report: intended use, data sources, metrics with CIs, known failure modes, limitations.

---

## 9. Priority scoring (not ML in the MVP)

Transparent additive score 0–100, stored with each feature's contribution so the UI can show "why".

| Signal | Example contribution (initial, tunable) |
|---|---|
| Sender is in user's important-senders list | +30 |
| User has replied to this sender before / sender in thread the user participates in | +15 |
| Email addressed directly to user (To, not CC/BCC/list) | +5 / list mail −10 |
| Bulk indicators (`List-Unsubscribe`, `Precedence: bulk`) | −15 |
| Classifier labels (weighted, e.g. Job Application, Finance higher than Promotions) | label weight × probability |
| Extracted deadline: overdue / ≤24h / ≤3d / ≤7d | +35 / +25 / +15 / +8 |
| Action required (LLM, grounded) | +15 |
| Interview / offer / payment due (structured extraction types) | +20 |
| Urgency wording | +5 at most (deliberately weak) |
| User rule matches | user-defined ± |

Buckets: Critical ≥ 75, High ≥ 50, Medium ≥ 25, Low < 25 (initial; tuned against a small set of real emails ranked by you). Weights live in config and per-user preferences, not in code. A learned ranker is a post-MVP option once there's feedback data.

---

## 10. LLM extraction evaluation (Phase 4)

Separate from the classifier, but measured with the same discipline:
- Gold extraction set: ~150 real (redacted) + synthetic emails with hand-annotated summary facts, tasks, deadlines (with precision), entities.
- Metrics: task precision/recall, deadline exact-match and "precision-correctness" (vague must stay vague), **hallucination rate** (facts without verifiable evidence; target is 0 in output because the grounding check drops them — we also measure how often it had to drop), schema-validity rate, cost and latency per email.
- Any model/prompt change re-runs this eval before shipping.
