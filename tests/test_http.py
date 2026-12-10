"""HTTP client behaviour: pacing, retries and the urllib fallback."""

import pytest

from royalrips import http


class FakeResponse:
    def __init__(self, status, body=b"", headers=None):
        self.status_code = status
        self.content = body
        self.headers = headers or {}


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def get(self, *args, **kwargs):
        self.calls += 1
        return self.responses.pop(0)


def fake_gate():
    clock = [0.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    gate = http.RequestGate(sleep=sleep, monotonic=lambda: clock[0], jitter=0.0)
    return gate, clock, sleeps


def test_curl_cffi_failure_does_not_retry_with_urllib(monkeypatch):
    class FailingSession:
        def get(self, *args, **kwargs):
            raise OSError("TLS handshake failed")

    def unexpected_urllib(*args, **kwargs):
        pytest.fail("urllib fallback should only run when curl_cffi is missing")

    monkeypatch.setattr(http, "_HAS_CURL_CFFI", True)
    monkeypatch.setattr(http, "_session", FailingSession())
    monkeypatch.setattr(http, "urlopen", unexpected_urllib)

    with pytest.raises(OSError):
        http.get("https://www.royalroad.com/fiction/1/example")


def test_urllib_is_used_when_curl_cffi_is_missing(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"<html></html>"

    monkeypatch.setattr(http, "_HAS_CURL_CFFI", False)
    monkeypatch.setattr(http, "urlopen", lambda request, timeout: Response())

    assert http.get("https://www.royalroad.com/fiction/1/example") == b"<html></html>"


def test_gate_enforces_minimum_spacing():
    gate, _clock, sleeps = fake_gate()
    gate.configure(interval=4.0)

    for _ in range(3):
        with gate.slot():
            pass

    assert sleeps == [4.0, 4.0]


def test_gate_applies_jitter_within_bounds():
    gate, _clock, sleeps = fake_gate()
    gate.configure(interval=4.0, jitter=0.25)

    with gate.slot():
        pass
    with gate.slot():
        pass

    assert 3.0 <= sleeps[0] <= 5.0


def test_gate_enforces_rolling_minute_budget():
    gate, clock, sleeps = fake_gate()
    gate.configure(interval=1.0, max_per_window=3)

    for _ in range(4):
        with gate.slot():
            pass

    # The fourth request has to wait for the first one to age out of the window.
    assert sleeps == [1.0, 1.0, 58.0]
    assert clock[0] == 60.0


def test_http_retries_403_then_succeeds(monkeypatch):
    gate, _clock, sleeps = fake_gate()
    session = FakeSession(
        [
            FakeResponse(403, b"<html><title>Just a moment...</title></html>"),
            FakeResponse(200, b"<html>ok</html>"),
        ]
    )
    monkeypatch.setattr(http, "_HAS_CURL_CFFI", True)
    monkeypatch.setattr(http, "_session", session)
    monkeypatch.setattr(http, "_gate", gate)

    assert http.get("https://www.royalroad.com/fiction/1") == b"<html>ok</html>"
    assert session.calls == 2
    assert 15.0 in sleeps


def test_http_final_403_includes_cloudflare_detail(monkeypatch):
    class AlwaysBlocked:
        def get(self, *args, **kwargs):
            return FakeResponse(
                403,
                b"<html><head><title>Just a moment...</title></head></html>",
                {"cf-ray": "abc123", "cf-mitigated": "challenge"},
            )

    monkeypatch.setattr(http, "_HAS_CURL_CFFI", True)
    monkeypatch.setattr(http, "_session", AlwaysBlocked())
    # Skip the retry wait.
    monkeypatch.setattr(http._gate, "cooldown", lambda _seconds: None)

    with pytest.raises(http.HttpError) as excinfo:
        http.get("https://www.royalroad.com/fiction/1")

    assert excinfo.value.status == 403
    assert "cf-mitigated=challenge" in excinfo.value.detail
    assert "cf-ray=abc123" in excinfo.value.detail
    assert "Just a moment" in excinfo.value.detail
