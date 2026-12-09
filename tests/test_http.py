"""HTTP client fallback behaviour."""

import pytest

from royalrips import http


def test_curl_cffi_failure_does_not_retry_with_urllib(monkeypatch):
    class FailingSession:
        def get(self, *args, **kwargs):
            raise OSError("TLS handshake failed")

    def unexpected_urllib(*args, **kwargs):
        pytest.fail("urllib fallback should only run when curl_cffi is missing")

    monkeypatch.setattr(http, "_HAS_CURL_CFFI", True)
    monkeypatch.setattr(http, "_curl_requests", FailingSession())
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
