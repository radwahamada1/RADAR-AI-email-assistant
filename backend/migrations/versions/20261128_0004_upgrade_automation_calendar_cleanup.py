"""upgrade: automation preferences, triage flags, notification center, calendar, cleanup

Additive only: new columns have server defaults, so existing rows stay valid; nothing is dropped
on upgrade. Downgrade removes exactly what this revision added and restores the old checks.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-28 20:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NOW = sa.text("now()")


def _bool(name: str, default: bool) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, sa.Boolean(), server_default="true" if default else "false", nullable=False
    )


def upgrade() -> None:
    # --- emails: triage flags -------------------------------------------------------------
    op.add_column("emails", _bool("action_required", False))
    op.add_column("emails", _bool("urgent", False))
    op.add_column("emails", sa.Column("rules_version", sa.String(length=16), nullable=True))

    # --- user_preferences ----------------------------------------------------------------
    up = "user_preferences"
    op.add_column(up, sa.Column("theme", sa.String(8), server_default="system", nullable=False))
    op.add_column(
        up, sa.Column("assistant_detail", sa.String(16), server_default="concise", nullable=False)
    )
    op.add_column(up, _bool("auto_extract_tasks", True))
    op.add_column(up, _bool("auto_extract_events", True))
    op.add_column(
        up, sa.Column("auto_confirm_confidence", sa.Float(), server_default="0.85", nullable=False)
    )
    op.add_column(
        up,
        sa.Column("important_min_priority", sa.String(16), server_default="high", nullable=False),
    )
    op.add_column(up, _bool("low_priority_suggestions", True))
    op.add_column(up, _bool("notify_important_email", True))
    op.add_column(up, _bool("notify_new_tasks", True))
    op.add_column(up, _bool("notify_new_events", True))
    op.add_column(up, _bool("notify_suggestions", True))
    op.add_column(up, _bool("desktop_notifications", True))
    op.add_column(
        up, sa.Column("calendar_default_view", sa.String(8), server_default="month", nullable=False)
    )
    op.add_column(up, _bool("calendar_auto_add", True))
    op.add_column(up, _bool("cleanup_enabled", False))
    op.add_column(
        up,
        sa.Column(
            "cleanup_categories",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{promotions,social,updates}'::text[]"),
            nullable=False,
        ),
    )
    op.add_column(
        up, sa.Column("cleanup_older_than_days", sa.Integer(), server_default="30", nullable=False)
    )
    op.add_column(
        up, sa.Column("cleanup_interval_days", sa.Integer(), server_default="7", nullable=False)
    )
    op.add_column(up, sa.Column("cleanup_last_run_at", sa.DateTime(timezone=True), nullable=True))
    for name, expr in (
        ("theme_valid", "theme IN ('system', 'light', 'dark')"),
        ("detail_valid", "assistant_detail IN ('concise', 'detailed')"),
        ("min_priority_valid", "important_min_priority IN ('critical', 'high', 'medium')"),
        ("calendar_view_valid", "calendar_default_view IN ('month', 'week')"),
        ("confidence_range", "auto_confirm_confidence >= 0 AND auto_confirm_confidence <= 1"),
        ("cleanup_age_range", "cleanup_older_than_days BETWEEN 1 AND 3650"),
        ("cleanup_interval_range", "cleanup_interval_days BETWEEN 1 AND 90"),
    ):
        op.create_check_constraint(op.f(f"ck_user_preferences_{name}"), up, expr)

    # --- tasks ---------------------------------------------------------------------------
    op.add_column(
        "tasks", sa.Column("category", sa.String(32), server_default="other", nullable=False)
    )
    op.add_column("tasks", sa.Column("remind_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tasks", _bool("user_edited", False))
    op.drop_constraint(op.f("ck_tasks_origin_valid"), "tasks", type_="check")
    op.create_check_constraint(
        op.f("ck_tasks_origin_valid"),
        "tasks",
        "origin IN ('extracted', 'rules', 'manual', 'agent')",
    )
    op.create_check_constraint(
        op.f("ck_tasks_category_valid"),
        "tasks",
        "category IN ('registration', 'application', 'assignment', 'payment', 'document', "
        "'event', 'meeting', 'follow_up', 'action', 'other')",
    )

    # --- action_proposals: new approval-gated inbox actions -------------------------------
    op.drop_constraint(op.f("ck_action_proposals_type_valid"), "action_proposals", type_="check")
    op.create_check_constraint(
        op.f("ck_action_proposals_type_valid"),
        "action_proposals",
        "action_type IN ('create_draft', 'create_calendar_event', 'trash_emails', "
        "'archive_emails')",
    )

    # --- notifications: notification center ----------------------------------------------
    op.add_column(
        "notifications",
        sa.Column("category", sa.String(16), server_default="reminder", nullable=False),
    )
    op.add_column("notifications", sa.Column("read_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "notifications", sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        "ix_notifications_user_open",
        "notifications",
        ["user_id", "dismissed_at", "read_at"],
        unique=False,
    )
    op.create_check_constraint(
        op.f("ck_notifications_category_valid"),
        "notifications",
        "category IN ('reminder', 'email', 'task', 'event', 'suggestion', 'cleanup', 'system')",
    )
    # Reminders that were already delivered as desktop notifications count as read.
    op.execute("UPDATE notifications SET read_at = delivered_at WHERE delivered_at IS NOT NULL")

    # --- calendar_entries -----------------------------------------------------------------
    op.create_table(
        "calendar_entries",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("source_email_id", sa.UUID(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("location", sa.Text(), nullable=True),
        sa.Column("kind", sa.String(length=16), server_default="event", nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("all_day", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="suggested", nullable=False),
        sa.Column("origin", sa.String(length=16), server_default="rules", nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("evidence", sa.Text(), nullable=True),
        sa.Column("user_edited", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("google_event_id", sa.String(length=200), nullable=True),
        sa.Column("dedup_key", sa.String(length=200), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.CheckConstraint(
            "status IN ('suggested', 'confirmed', 'dismissed')",
            name=op.f("ck_calendar_entries_status_valid"),
        ),
        sa.CheckConstraint(
            "origin IN ('extracted', 'rules', 'manual', 'agent')",
            name=op.f("ck_calendar_entries_origin_valid"),
        ),
        sa.CheckConstraint(
            "kind IN ('event', 'meeting', 'appointment', 'interview')",
            name=op.f("ck_calendar_entries_kind_valid"),
        ),
        sa.CheckConstraint(
            "ends_at IS NULL OR ends_at >= starts_at",
            name=op.f("ck_calendar_entries_ends_after_start"),
        ),
        sa.ForeignKeyConstraint(
            ["source_email_id"],
            ["emails.id"],
            name=op.f("fk_calendar_entries_source_email_id_emails"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_calendar_entries_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_calendar_entries")),
        sa.UniqueConstraint("user_id", "dedup_key", name=op.f("uq_calendar_entries_user_id")),
    )
    op.create_index(
        "ix_calendar_entries_user_starts",
        "calendar_entries",
        ["user_id", "starts_at"],
        unique=False,
    )

    # --- cleanup_runs ---------------------------------------------------------------------
    op.create_table(
        "cleanup_runs",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("connected_account_id", sa.UUID(), nullable=False),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="running", nullable=False),
        sa.Column("categories", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("older_than_days", sa.Integer(), nullable=False),
        sa.Column("candidates", sa.Integer(), server_default="0", nullable=False),
        sa.Column("trashed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("protected", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "message_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "trigger IN ('scheduled', 'manual')", name=op.f("ck_cleanup_runs_trigger_valid")
        ),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'undone')",
            name=op.f("ck_cleanup_runs_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["connected_account_id"],
            ["connected_accounts.id"],
            name=op.f("fk_cleanup_runs_connected_account_id_connected_accounts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_cleanup_runs_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cleanup_runs")),
    )
    op.create_index(
        "ix_cleanup_runs_user_started", "cleanup_runs", ["user_id", "started_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_cleanup_runs_user_started", table_name="cleanup_runs")
    op.drop_table("cleanup_runs")
    op.drop_index("ix_calendar_entries_user_starts", table_name="calendar_entries")
    op.drop_table("calendar_entries")

    op.drop_constraint(op.f("ck_notifications_category_valid"), "notifications", type_="check")
    op.drop_index("ix_notifications_user_open", table_name="notifications")
    for col in ("dismissed_at", "read_at", "category"):
        op.drop_column("notifications", col)

    # Rows using the new action types / task origins must go before the old checks return.
    op.execute(
        "DELETE FROM action_proposals WHERE action_type IN ('trash_emails', 'archive_emails')"
    )
    op.drop_constraint(op.f("ck_action_proposals_type_valid"), "action_proposals", type_="check")
    op.create_check_constraint(
        op.f("ck_action_proposals_type_valid"),
        "action_proposals",
        "action_type IN ('create_draft', 'create_calendar_event')",
    )

    op.execute("UPDATE tasks SET origin = 'extracted' WHERE origin = 'rules'")
    op.drop_constraint(op.f("ck_tasks_category_valid"), "tasks", type_="check")
    op.drop_constraint(op.f("ck_tasks_origin_valid"), "tasks", type_="check")
    op.create_check_constraint(
        op.f("ck_tasks_origin_valid"), "tasks", "origin IN ('extracted', 'manual', 'agent')"
    )
    for col in ("user_edited", "remind_at", "category"):
        op.drop_column("tasks", col)

    up = "user_preferences"
    for name in (
        "cleanup_interval_range",
        "cleanup_age_range",
        "confidence_range",
        "calendar_view_valid",
        "min_priority_valid",
        "detail_valid",
        "theme_valid",
    ):
        op.drop_constraint(op.f(f"ck_user_preferences_{name}"), up, type_="check")
    for col in (
        "cleanup_last_run_at",
        "cleanup_interval_days",
        "cleanup_older_than_days",
        "cleanup_categories",
        "cleanup_enabled",
        "calendar_auto_add",
        "calendar_default_view",
        "desktop_notifications",
        "notify_suggestions",
        "notify_new_events",
        "notify_new_tasks",
        "notify_important_email",
        "low_priority_suggestions",
        "important_min_priority",
        "auto_confirm_confidence",
        "auto_extract_events",
        "auto_extract_tasks",
        "assistant_detail",
        "theme",
    ):
        op.drop_column(up, col)

    for col in ("rules_version", "urgent", "action_required"):
        op.drop_column("emails", col)
