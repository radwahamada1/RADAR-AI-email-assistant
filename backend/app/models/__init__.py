"""ORM models. Import every model here so Alembic autogenerate sees the full metadata."""

from app.models.account import (
    AccountStatus,
    ConnectedAccount,
    OAuthCredential,
    OAuthState,
    SyncState,
)
from app.models.audit_log import AuditLog
from app.models.auth_session import AuthSession
from app.models.email import Email, EmailThread
from app.models.intelligence import (
    ActionProposal,
    CalendarEntry,
    ClassificationFeedback,
    CleanupRun,
    Conversation,
    EmailInsight,
    JobApplication,
    JobApplicationEvent,
    Message,
    Notification,
    SenderRule,
    Task,
    UserPreferences,
)
from app.models.job import Job, JobStatus
from app.models.user import User

__all__ = [
    "AccountStatus",
    "ActionProposal",
    "AuditLog",
    "AuthSession",
    "CalendarEntry",
    "ClassificationFeedback",
    "CleanupRun",
    "ConnectedAccount",
    "Conversation",
    "Email",
    "EmailInsight",
    "EmailThread",
    "Job",
    "JobApplication",
    "JobApplicationEvent",
    "JobStatus",
    "Message",
    "Notification",
    "OAuthCredential",
    "OAuthState",
    "SenderRule",
    "SyncState",
    "Task",
    "User",
    "UserPreferences",
]
