"""Base interface for platform fetchers."""

from __future__ import annotations

from abc import ABC, abstractmethod

from playwright.sync_api import BrowserContext

from ..models import PlatformId, TaskItem


class LoginRequiredError(RuntimeError):
    """Raised when the saved browser session is missing or expired."""


class BasePlatformFetcher(ABC):
    """Abstract fetcher implemented by each learning platform."""

    platform: PlatformId
    display_name: str
    login_url: str

    @abstractmethod
    def fetch_tasks(self, context: BrowserContext) -> list[TaskItem]:
        """Fetch all upcoming/pending tasks using the persistent browser context."""
