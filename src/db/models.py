from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.db.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CampaignSessionRow(Base):
    __tablename__ = "campaign_sessions"

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner: Mapped[str] = mapped_column(String(128), default="anonymous", index=True)
    payload: Mapped[str] = mapped_column(Text)
    is_activated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class MetaConnectionRow(Base):
    __tablename__ = "meta_connections"

    owner: Mapped[str] = mapped_column(String(128), primary_key=True)
    meta_user_id: Mapped[str] = mapped_column(String(64))
    meta_user_name: Mapped[str] = mapped_column(String(255), default="")
    access_token: Mapped[str] = mapped_column(Text)
    token_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ad_account_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    ad_account_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    page_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    page_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ChatSessionRow(Base):
    __tablename__ = "chat_sessions"

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner: Mapped[str] = mapped_column(String(128), default="anonymous", index=True)
    payload: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
