from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, Text
from sqlalchemy.dialects.postgresql import CITEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A RADAR user, keyed by the stable Google subject id (never by email address)."""

    __tablename__ = "users"

    google_sub: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    primary_email: Mapped[str] = mapped_column(CITEXT, nullable=False)
    display_name: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default="UTC")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
