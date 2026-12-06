"""Shared application state stored on ``app.state``."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from ..storage import BooksManager, ChaptersManager
from .config import WebConfig
from .jobs import JobRegistry
from .notifications import NotificationStore
from .scheduler import SchedulerService


@dataclass
class AppState:
    config: WebConfig
    books: BooksManager
    chapters: ChaptersManager
    notifications: NotificationStore
    jobs: JobRegistry
    scheduler: SchedulerService


def get_state(request: Request) -> AppState:
    return request.app.state.royalrips
