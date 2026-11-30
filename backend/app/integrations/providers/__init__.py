"""Built-in first party integration providers for Jarvis Integration Engine."""

from __future__ import annotations

from app.integrations.providers.base import BaseProvider
from app.integrations.providers.discord import DiscordProvider
from app.integrations.providers.gmail import GmailProvider
from app.integrations.providers.google_calendar import GoogleCalendarProvider
from app.integrations.providers.google_drive import GoogleDriveProvider
from app.integrations.providers.google_sheets import GoogleSheetsProvider
from app.integrations.providers.instagram import InstagramProvider
from app.integrations.providers.notion import NotionProvider
from app.integrations.providers.slack import SlackProvider
from app.integrations.providers.telegram import TelegramProvider
from app.integrations.providers.threads import ThreadsProvider
from app.integrations.providers.twitter import TwitterProvider
from app.integrations.providers.youtube import YouTubeProvider
from app.integrations.providers.zoom import ZoomProvider

__all__ = [
    "BaseProvider",
    "DiscordProvider",
    "GmailProvider",
    "GoogleCalendarProvider",
    "GoogleDriveProvider",
    "GoogleSheetsProvider",
    "InstagramProvider",
    "NotionProvider",
    "SlackProvider",
    "TelegramProvider",
    "ThreadsProvider",
    "TwitterProvider",
    "YouTubeProvider",
    "ZoomProvider",
]
