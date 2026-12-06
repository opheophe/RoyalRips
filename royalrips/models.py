"""Domain model: books and chapters."""

from dataclasses import dataclass, field
from datetime import datetime, timezone

# Canonical values used by the web UI and the scraper. Keeping them in one
# place stops the status filter, the edit dialog and the fetch pipeline from
# drifting apart.
STATUSES = ("Active", "Complete", "Inactive", "Deleted")
BADGES = ("Ongoing", "Completed", "Hiatus", "Inactive", "Dropped", "Stub")
NEXT_STATUS = {
    "Inactive": "Active",
    "Active": "Complete",
    "Complete": "Inactive",
    "Deleted": "Active",
}


@dataclass
class Book:
    url: str
    title: str = ""
    author: str = ""
    chapters_fetched: int = 0
    chapters_found: int = 0
    chapters_hidden: int = 0
    tags: list[str] = field(default_factory=list)
    status: str = "Active"
    has_cover: bool = False
    id: str = field(default_factory=lambda: datetime.now().strftime("%Y%m%d%H%M%S") + f"{datetime.now().microsecond // 1000:03d}")
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    modified_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    last_server_update: str = ""
    badge: str = ""

    def recount(self, chapters: "list[Chapter]") -> None:
        """Refresh the chapter counters from a chapter list."""
        self.chapters_fetched = sum(1 for c in chapters if c.fetched and not c.hidden)
        self.chapters_found = sum(1 for c in chapters if not c.hidden)
        self.chapters_hidden = sum(1 for c in chapters if c.hidden)


@dataclass
class Chapter:
    name: str
    date: str
    url: str
    hidden: bool = False
    fetched: bool = False
    tag: str = ""
