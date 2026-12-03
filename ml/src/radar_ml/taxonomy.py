"""Label taxonomy for the RADAR multi-label email classifier.

Changing this file changes what the model predicts. Any change to the set of labels or to a
definition MUST bump ``TAXONOMY_VERSION`` and be recorded in CHANGELOG.md, because metrics from
different taxonomy versions are not comparable.

An email may carry zero or more labels. The empty set is displayed as "Uncategorized".
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

TAXONOMY_VERSION = "1.0.0"


class Label(StrEnum):
    BUSINESS = "business"
    CUSTOMER_SUPPORT = "customer_support"
    EVENTS = "events"
    FINANCE = "finance"
    JOB_APPLICATION = "job_application"
    NEWSLETTERS = "newsletters"
    PERSONAL = "personal"
    PROMOTIONS = "promotions"
    REMINDERS = "reminders"
    SECURITY_ACCOUNT = "security_account"
    TRAVEL = "travel"


@dataclass(frozen=True, slots=True)
class LabelSpec:
    label: Label
    display_name: str
    definition: str


LABEL_SPECS: tuple[LabelSpec, ...] = (
    LabelSpec(
        Label.BUSINESS,
        "Business",
        "Work or professional correspondence (clients, colleagues, vendors, academic or "
        "administrative) not covered by a more specific label.",
    ),
    LabelSpec(
        Label.CUSTOMER_SUPPORT,
        "Customer Support",
        "Support tickets, help-desk replies and service updates about the user's own account "
        "or order.",
    ),
    LabelSpec(
        Label.EVENTS,
        "Events",
        "Invitations, registrations, event logistics, webinars and meetups.",
    ),
    LabelSpec(
        Label.FINANCE,
        "Finance",
        "Bills, invoices, payments, bank or card statements, receipts, payroll and taxes.",
    ),
    LabelSpec(
        Label.JOB_APPLICATION,
        "Job Application",
        "Recruiting and hiring: applications, applicant-tracking confirmations, assessments, "
        "interviews, offers, rejections and recruiter outreach.",
    ),
    LabelSpec(
        Label.NEWSLETTERS,
        "Newsletters",
        "Recurring editorial content the user subscribed to.",
    ),
    LabelSpec(
        Label.PERSONAL,
        "Personal",
        "Messages from individuals writing in a personal capacity (friends, family).",
    ),
    LabelSpec(
        Label.PROMOTIONS,
        "Promotions",
        "Marketing, sales, discounts and product announcements.",
    ),
    LabelSpec(
        Label.REMINDERS,
        "Reminders",
        "Automated or human reminders of something scheduled or due (appointments, renewals, "
        "due dates).",
    ),
    LabelSpec(
        Label.SECURITY_ACCOUNT,
        "Security & Account",
        "Account security and access: one-time codes, sign-in alerts, password resets, "
        "verification emails, account or permission changes.",
    ),
    LabelSpec(
        Label.TRAVEL,
        "Travel",
        "Bookings, itineraries, check-in, boarding passes and travel changes.",
    ),
)

# Stable order used for model outputs (column order of probability vectors).
LABELS: tuple[Label, ...] = tuple(spec.label for spec in LABEL_SPECS)

_SPEC_BY_LABEL = {spec.label: spec for spec in LABEL_SPECS}


def spec_for(label: Label) -> LabelSpec:
    return _SPEC_BY_LABEL[label]
