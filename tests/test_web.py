"""Web API and page smoke tests using a temporary data folder."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from royalrips import logs
from royalrips.fetch import FetchResult
from royalrips.web.config import WebConfig
from royalrips.web.jobs import Job
from royalrips.web.main import create_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(logs.paths, "LOGS_DIR", tmp_path / "logs")
    config = WebConfig(data_dir=tmp_path)
    return create_app(config)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        response = test_client.post(
            "/setup",
            data={
                "username": "tester",
                "password": "hunter2hunter2",
                "confirm_password": "hunter2hunter2",
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        yield test_client


def login(client: TestClient, username: str = "tester", password: str = "hunter2hunter2"):
    response = client.post(
        "/setup",
        data={"username": username, "password": password, "confirm_password": password},
        follow_redirects=False,
    )
    assert response.status_code == 303
    return client


def test_existing_install_is_not_seeded(tmp_path):
    (tmp_path / "web.json").write_text("{}", encoding="utf-8")
    config = WebConfig(data_dir=tmp_path)
    assert config.is_new is False
    create_app(config)
    assert not (tmp_path / "schedules.json").exists()


def test_first_run_setup_and_login(app):
    client = TestClient(app)
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/setup"

    setup_page = client.get("/setup")
    assert setup_page.status_code == 200
    assert "First run" in setup_page.text

    created = client.post(
        "/setup",
        data={"username": "alice", "password": "longpassword", "confirm_password": "longpassword"},
        follow_redirects=False,
    )
    assert created.status_code == 303
    assert created.headers["location"] == "/books"

    assert app.state.royalrips.config.check_credentials("alice", "longpassword")
    assert not app.state.royalrips.config.needs_setup

    client.post("/logout", follow_redirects=False)
    bad = client.post(
        "/login",
        data={"username": "alice", "password": "wrong"},
        follow_redirects=False,
    )
    assert bad.status_code == 401

    good = client.post(
        "/login",
        data={"username": "alice", "password": "longpassword"},
        follow_redirects=False,
    )
    assert good.status_code == 303
    assert good.headers["location"] == "/books"


def test_pages_and_api_require_login(client):
    for path in ("/books", "/chapters", "/editor", "/logs", "/settings", "/about", "/scheduler"):
        assert client.get(path).status_code == 200

    assert client.get("/api/books").status_code == 200

    anonymous = TestClient(client.app)
    unauthorized = anonymous.get("/api/books")
    assert unauthorized.status_code == 401

    redirect = anonymous.get("/books", follow_redirects=False)
    assert redirect.status_code == 307
    assert redirect.headers["location"] == "/login"


def test_book_crud_and_status(client):
    created = client.post(
        "/api/books",
        json={
            "url": "https://www.royalroad.com/fiction/1/example",
            "title": "Example",
            "author": "Author",
            "tags": ["Fantasy", "Adventure"],
            "status": "Active",
            "badge": "Ongoing",
            "fetch_info": False,
        },
    )
    assert created.status_code == 201
    book = created.json()["book"]
    assert book["title"] == "Example"
    assert book["tags"] == ["Fantasy", "Adventure"]

    listing = client.get("/api/books").json()
    assert listing["statuses"] == ["Active", "Complete", "Inactive"]
    assert "Ongoing" in listing["badges"]
    assert "Deleted" in listing["badges"]
    assert len(listing["books"]) == 1

    updated = client.put(
        f"/api/books/{book['id']}",
        json={"title": "Renamed", "badge": "Completed"},
    )
    assert updated.status_code == 200
    assert updated.json()["book"]["title"] == "Renamed"
    assert updated.json()["book"]["badge"] == "Completed"

    cycled = client.post(f"/api/books/{book['id']}/status", json={})
    assert cycled.json()["book"]["status"] == "Complete"

    deleted = client.delete(f"/api/books/{book['id']}")
    assert deleted.status_code == 200
    assert client.get("/api/books").json()["books"] == []


def test_refresh_info_marks_deleted_as_badge_and_inactive(client, monkeypatch):
    created = client.post(
        "/api/books",
        json={
            "url": "https://www.royalroad.com/fiction/2/gone",
            "title": "Gone",
            "author": "Author",
            "status": "Active",
            "fetch_info": False,
        },
    )
    book = created.json()["book"]

    from royalrips.scrape import BookGone
    from royalrips.web import books_api

    def gone(url):
        raise BookGone(url)

    monkeypatch.setattr(books_api, "fetch_book_info", gone)
    response = client.post(f"/api/books/{book['id']}/refresh-info")

    assert response.status_code == 410
    payload = response.json()
    assert payload["deleted"] is True
    assert payload["book"]["badge"] == "Deleted"
    assert payload["book"]["status"] == "Inactive"


def test_fetch_all_targets_only_active_books(client, monkeypatch):
    ids = {}
    for status in ("Active", "Complete", "Inactive"):
        created = client.post(
            "/api/books",
            json={
                "url": f"https://www.royalroad.com/fiction/{status.lower()}",
                "title": status,
                "status": status,
                "fetch_info": False,
            },
        )
        ids[status] = created.json()["book"]["id"]

    captured = {}
    state = client.app.state.royalrips

    def fake_start_fetch(books, delay_ms=0):
        captured["ids"] = [book.id for book in books]

        class Job:
            id = "job-test"

            def as_dict(self):
                return {"id": self.id}

        return Job()

    monkeypatch.setattr(state.jobs, "start_fetch", fake_start_fetch)
    response = client.post("/api/fetch", json={})

    assert response.status_code == 202
    assert captured["ids"] == [ids["Active"]]


def test_job_registry_allows_only_one_active_job(client, monkeypatch):
    state = client.app.state.royalrips
    monkeypatch.setattr(state.jobs, "_start", lambda job, target, args: job)

    first = state.jobs.start_fetch([], 0)
    with pytest.raises(RuntimeError):
        state.jobs.start_fetch([], 0)
    with pytest.raises(RuntimeError):
        state.jobs.start_chapter_fetch(None, [], 0)

    state.jobs._release(first)
    second = state.jobs.start_fetch([], 0)
    assert second.id != first.id
    state.jobs._release(second)


def test_stale_job_cleanup_does_not_free_a_new_job(client, monkeypatch):
    state = client.app.state.royalrips
    monkeypatch.setattr(state.jobs, "_start", lambda job, target, args: job)

    old = state.jobs.start_fetch([], 0)
    state.jobs._release(old)
    new = state.jobs.start_fetch([], 0)

    # The old worker finishing late must not clear the new job's slot.
    state.jobs._release(old)
    assert state.jobs.active_fetch() is new
    with pytest.raises(RuntimeError):
        state.jobs.start_fetch([], 0)

    state.jobs._release(new)


def test_notifications_api(client):
    state = client.app.state.royalrips
    event = state.notifications.publish("success", "Done", "The task finished.", page="/books")

    listing = client.get("/api/notifications?limit=10").json()
    assert listing["latest"] == event["id"]
    assert listing["events"][0]["title"] == "Done"
    assert listing["events"][0]["page"] == "/books"

    one = client.get(f"/api/notifications/{event['id']}")
    assert one.status_code == 200
    assert one.json()["event"]["message"] == "The task finished."

    assert client.get("/api/notifications/9999").status_code == 404
    assert client.post("/api/notifications/clear").status_code == 200
    assert client.get("/api/notifications").json()["events"] == []


def test_fetch_job_publishes_one_notification_with_details(client):
    state = client.app.state.royalrips
    job = Job(id="job-test", kind="fetch")
    job.logs = [{"level": "INFO", "message": "Checked Example: 2 new chapter(s)", "ts": 1.0}]
    result = FetchResult(books_updated=1, chapters_fetched=2)

    # Calling the publisher twice must not create a second event.
    state.jobs._publish(job, result)
    state.jobs._publish(job, result)

    events = client.get("/api/notifications?limit=20").json()["events"]
    relevant = [event for event in events if event["title"] == "Check and fetch finished"]
    assert len(relevant) == 1
    assert relevant[0]["details"][0]["message"] == "Checked Example: 2 new chapter(s)"
    assert relevant[0]["details"][0]["ts"] == 1.0


def test_notification_details_keep_timestamps(client):
    state = client.app.state.royalrips
    event = state.notifications.publish(
        "error",
        "Failed",
        "Something failed.",
        details=[
            {"level": "ERROR", "message": "with ts", "ts": 123.5},
            {"level": "ERROR", "message": "without ts"},
        ],
    )

    details = event["details"]
    assert details[0]["ts"] == 123.5
    assert details[1]["ts"] > 0


def test_notification_severity_uses_the_most_severe_detail(client):
    state = client.app.state.royalrips

    plain = state.notifications.publish("success", "Done", "The task finished.")
    assert plain["severity"] == "success"

    mixed = state.notifications.publish(
        "success",
        "Finished with a problem",
        "One line failed.",
        details=[
            {"level": "INFO", "message": "ok"},
            {"level": "ERROR", "message": "boom"},
        ],
    )
    assert mixed["severity"] == "error"

    warned = state.notifications.publish(
        "success",
        "Finished with a warning",
        "One line warned.",
        details=[{"level": "WARN", "message": "careful"}],
    )
    assert warned["severity"] == "warning"

    escalated = state.notifications.publish(
        "warning",
        "Warned then failed",
        "One line failed.",
        details=[{"level": "ERROR", "message": "boom"}],
    )
    assert escalated["severity"] == "error"

    listed = client.get("/api/notifications?limit=20").json()["events"]
    by_id = {event["id"]: event for event in listed}
    assert by_id[plain["id"]]["severity"] == "success"
    assert by_id[mixed["id"]]["severity"] == "error"
    assert by_id[warned["id"]]["severity"] == "warning"
    assert by_id[escalated["id"]]["severity"] == "error"


def test_identical_notifications_are_deduped(client):
    state = client.app.state.royalrips
    first = state.notifications.publish("success", "Done", "The task finished.")
    second = state.notifications.publish("success", "Done", "The task finished.")
    assert first["id"] == second["id"]
    events = client.get("/api/notifications?limit=20").json()["events"]
    assert len([event for event in events if event["title"] == "Done"]) == 1


def test_settings_and_scheduler_api(client):
    settings = client.get("/api/settings")
    assert settings.status_code == 200
    assert settings.json()["settings"]["delay"] == 2000
    assert settings.json()["settings"]["requests_per_minute"] == 0

    saved = client.put(
        "/api/settings",
        json={"delay": 500, "requests_per_minute": 8, "rows_per_page": 50, "timezone": "UTC"},
    )
    assert saved.status_code == 200
    assert saved.json()["settings"]["delay"] == 500
    assert saved.json()["settings"]["requests_per_minute"] == 8
    assert saved.json()["settings"]["rows_per_page"] == 50

    schedules = client.get("/api/schedules").json()
    operations = {item["id"] for item in schedules["operations"]}
    assert {"fetch_all", "fetch_book", "backup", "check_updates"} <= operations

    # A brand-new install is seeded with the three recommended schedules.
    seeded = {job["operation"]: job for job in schedules["jobs"]}
    assert set(seeded) == {"backup", "fetch_all", "check_updates"}
    assert seeded["backup"]["frequency"] == "daily"
    assert (seeded["backup"]["hour"], seeded["backup"]["minute"]) == (2, 0)
    assert seeded["fetch_all"]["frequency"] == "daily"
    assert (seeded["fetch_all"]["hour"], seeded["fetch_all"]["minute"]) == (3, 0)
    assert seeded["check_updates"]["frequency"] == "minutes"
    assert seeded["check_updates"]["interval"] == 30

    added = client.post(
        "/api/schedules",
        json={"operation": "backup", "frequency": "daily", "hour": 3, "minute": 30},
    )
    assert added.status_code == 201
    job = added.json()["schedule"]
    assert job["frequency"] == "daily"

    listed = client.get("/api/schedules").json()["jobs"]
    assert len(listed) == 4
    assert any(item["id"] == job["id"] for item in listed)

    removed = client.delete(f"/api/schedules/{job['id']}")
    assert removed.status_code == 200
    assert len(client.get("/api/schedules").json()["jobs"]) == 3


def test_backup_contains_config_and_import_restores(client):
    import io
    import zipfile

    # A book ensures the library is also part of the archive.
    client.post(
        "/api/books",
        json={
            "url": "https://www.royalroad.com/fiction/1/example",
            "title": "Example",
            "author": "Author",
            "status": "Active",
            "fetch_info": False,
        },
    )

    created = client.post("/api/settings/backup")
    assert created.status_code == 200
    name = created.json()["name"]

    config = client.app.state.royalrips.config
    with zipfile.ZipFile(config.backup_dir / name) as archive:
        names = set(archive.namelist())
    assert {"Settings.ini", "web.json", "schedules.json"} <= names
    assert "books/books.xml" in names

    # Importing restores the config captured at backup time.
    changed = client.post(
        "/api/settings/username",
        json={"password": "hunter2hunter2", "username": "changed"},
    )
    assert changed.status_code == 200
    assert client.get("/api/settings").json()["web"]["username"] == "changed"

    with open(config.backup_dir / name, "rb") as handle:
        restored = client.post(
            "/api/settings/import",
            files={"file": (name, handle, "application/zip")},
        )
    assert restored.status_code == 200
    assert restored.json()["imported"] >= 4
    assert client.get("/api/settings").json()["web"]["username"] == "tester"


def test_backup_import_rejects_foreign_zip(client):
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("readme.txt", "not a royalrips backup")
    buffer.seek(0)

    response = client.post(
        "/api/settings/import",
        files={"file": ("other.zip", buffer, "application/zip")},
    )
    assert response.status_code == 400


def test_logs_api(client):
    client.app.state.royalrips.config.username = "tester"
    logs.log_web("hello from the test")

    listing = client.get("/api/logs").json()["groups"]
    assert "Web" in listing
    name = listing["Web"][0]["name"]

    content = client.get(f"/api/logs/{name}")
    assert content.status_code == 200
    assert "hello from the test" in content.json()["content"]

    assert client.get(f"/api/logs/{name}/download").status_code == 200
    assert client.delete(f"/api/logs/{name}").status_code == 200
    assert client.get(f"/api/logs/{name}").status_code == 404


def test_deleting_a_book_records_notification_details_and_log(client):
    created = client.post(
        "/api/books",
        json={
            "url": "https://www.royalroad.com/fiction/99/necromancy",
            "title": "A Farm Girl's Guide to Necromancy",
            "author": "Author",
            "fetch_info": False,
        },
    )
    book = created.json()["book"]

    deleted = client.delete(f"/api/books/{book['id']}")
    assert deleted.status_code == 200
    event = deleted.json()["notification"]
    assert event["title"] == "Book deleted"
    assert event["message"] == "A Farm Girl's Guide to Necromancy"
    assert event["details"]
    assert any("A Farm Girl's Guide to Necromancy" in line["message"] for line in event["details"])
    assert any("chapter record" in line["message"] for line in event["details"])

    groups = client.get("/api/logs").json()["groups"]
    name = groups["Books"][0]["name"]
    content = client.get(f"/api/logs/{name}").json()["content"]
    assert "Book deleted: Deleted A Farm Girl's Guide to Necromancy" in content
    assert "Events" in groups
    audit = groups["Events"][0]["name"]
    audit_content = client.get(f"/api/logs/{audit}").json()["content"]
    assert "Book deleted: Deleted A Farm Girl's Guide to Necromancy" in audit_content


def test_deleting_chapters_records_notification_details(client):
    from royalrips.models import Chapter

    created = client.post(
        "/api/books",
        json={
            "url": "https://www.royalroad.com/fiction/100/chapters",
            "title": "Chapter Book",
            "author": "Author",
            "fetch_info": False,
        },
    )
    book = created.json()["book"]
    state = client.app.state.royalrips
    state.chapters.save_chapters(
        book["id"],
        [
            Chapter(name="Chapter One", date="", url="https://example.com/1"),
            Chapter(name="Chapter Two", date="", url="https://example.com/2"),
        ],
    )

    deleted = client.request(
        "DELETE",
        f"/api/books/{book['id']}/chapters",
        json={"urls": ["https://example.com/1"]},
    )
    assert deleted.status_code == 200
    event = deleted.json()["notification"]
    assert event["title"] == "Chapters deleted"
    assert any("Chapter One" in line["message"] for line in event["details"])
    assert any("HTML files were removed" in line["message"] for line in event["details"])


def test_notification_without_details_gets_a_fallback_line(client):
    state = client.app.state.royalrips
    event = state.notifications.publish("success", "Book deleted", "A Farm Girl's Guide to Necromancy")
    assert len(event["details"]) == 1
    assert event["details"][0]["message"] == "A Farm Girl's Guide to Necromancy"


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_refetch_preview_and_accept(client, app, monkeypatch):
    from royalrips.models import Chapter
    from royalrips.web import chapters_api

    created = client.post(
        "/api/books",
        json={
            "url": "https://example.com/fiction/1/x",
            "title": "Refetch Book",
            "author": "Author",
            "fetch_info": False,
        },
    )
    assert created.status_code == 201
    book_id = created.json()["book"]["id"]
    url = "https://example.com/fiction/1/x/chapter/1"

    state = app.state.royalrips
    state.chapters.save_chapter_html(book_id, url, "<p>old text</p>")
    state.chapters.save_chapters(
        book_id, [Chapter(name="One", date="2026-01-01", url=url, fetched=True)]
    )

    def fake_fetch(chapter_url, book_id_arg, chapter_url_arg, manager, save=True):
        assert save is False
        return "<p>new text</p>"

    monkeypatch.setattr(chapters_api, "epub_fetch_chapter", fake_fetch)

    preview = client.post(
        f"/api/books/{book_id}/chapters/refetch", json={"url": url}
    )
    assert preview.status_code == 200
    data = preview.json()
    assert data["changed"] is True
    assert "old text" in data["old_html"]
    assert "new text" in data["new_html"]

    accepted = client.post(
        f"/api/books/{book_id}/chapters/refetch/accept", json={"token": data["token"]}
    )
    assert accepted.status_code == 200
    assert "new text" in state.chapters.load_chapter_html(book_id, url)

    reused = client.post(
        f"/api/books/{book_id}/chapters/refetch/accept", json={"token": data["token"]}
    )
    assert reused.status_code == 410


def test_cover_url_is_versioned_and_sent_uncached(client, app):
    created = client.post(
        "/api/books",
        json={
            "url": "https://example.com/fiction/2/x",
            "title": "Cover Book",
            "author": "Author",
            "fetch_info": False,
        },
    )
    assert created.status_code == 201
    book_id = created.json()["book"]["id"]

    state = app.state.royalrips
    state.books.save_cover(book_id, b"\xff\xd8\xff" + b"0" * 16)
    book = state.books.get_book(book_id)
    book.has_cover = True
    state.books.update_book(book)

    listed = client.get("/api/books").json()["books"]
    cover_url = next(item["cover_url"] for item in listed if item["id"] == book_id)
    assert cover_url.startswith(f"/api/books/{book_id}/cover?v=")

    response = client.get(cover_url)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/jpeg")
    assert response.headers["cache-control"] == "no-store, max-age=0"
