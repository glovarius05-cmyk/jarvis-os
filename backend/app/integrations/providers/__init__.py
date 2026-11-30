"""Built-in first party integration providers for Jarvis Integration Engine."""

from __future__ import annotations

from app.integrations.providers.base import BaseProvider
from app.integrations.providers.gmail import GmailProvider
from app.integrations.providers.google_calendar import GoogleCalendarProvider
from app.integrations.providers.google_drive import GoogleDriveProvider
from app.integrations.providers.slack import SlackProvider

__all__ = [
    "BaseProvider",
    "GmailProvider",
    "GoogleCalendarProvider",
    "GoogleDriveProvider",
    "SlackProvider",
]
