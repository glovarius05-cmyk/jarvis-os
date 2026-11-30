"""Built-in first party integration providers for Jarvis Integration Engine."""

from __future__ import annotations

from app.integrations.providers.airtable import AirtableProvider
from app.integrations.providers.base import BaseProvider
from app.integrations.providers.clickup import ClickUpProvider
from app.integrations.providers.discord import DiscordProvider
from app.integrations.providers.enterprise_1c import Enterprise1CProvider
from app.integrations.providers.facebook import FacebookProvider
from app.integrations.providers.gmail import GmailProvider
from app.integrations.providers.google_calendar import GoogleCalendarProvider
from app.integrations.providers.google_drive import GoogleDriveProvider
from app.integrations.providers.google_sheets import GoogleSheetsProvider
from app.integrations.providers.hubspot import HubSpotProvider
from app.integrations.providers.instagram import InstagramProvider
from app.integrations.providers.linkedin import LinkedInProvider
from app.integrations.providers.notion import NotionProvider
from app.integrations.providers.reddit import RedditProvider
from app.integrations.providers.signal import SignalProvider
from app.integrations.providers.slack import SlackProvider
from app.integrations.providers.stripe import StripeProvider
from app.integrations.providers.telegram import TelegramProvider
from app.integrations.providers.threads import ThreadsProvider
from app.integrations.providers.twitter import TwitterProvider
from app.integrations.providers.viber import ViberProvider
from app.integrations.providers.whatsapp import WhatsAppProvider
from app.integrations.providers.youtube import YouTubeProvider
from app.integrations.providers.zoom import ZoomProvider

__all__ = [
    "AirtableProvider",
    "BaseProvider",
    "ClickUpProvider",
    "DiscordProvider",
    "Enterprise1CProvider",
    "FacebookProvider",
    "GmailProvider",
    "GoogleCalendarProvider",
    "GoogleDriveProvider",
    "GoogleSheetsProvider",
    "HubSpotProvider",
    "InstagramProvider",
    "LinkedInProvider",
    "NotionProvider",
    "RedditProvider",
    "SignalProvider",
    "SlackProvider",
    "StripeProvider",
    "TelegramProvider",
    "ThreadsProvider",
    "TwitterProvider",
    "ViberProvider",
    "WhatsAppProvider",
    "YouTubeProvider",
    "ZoomProvider",
]
