"""Browser-fingerprint HTTP client for Royal Road.

Royal Road sits behind Cloudflare, which serves a "Just a moment..." JavaScript
challenge to plain Python clients (urllib/httpx). ``curl_cffi`` impersonates a
real browser's TLS handshake, so fiction and chapter pages load normally. When
``curl_cffi`` is not installed we fall back to ``urllib`` so the app still runs,
accepting that Royal Road may then refuse the request.
"""

from __future__ import annotations

from urllib.request import Request, urlopen

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

try:
    from curl_cffi import requests as _curl_requests

    _HAS_CURL_CFFI = True
except Exception:  # pragma: no cover - depends on the environment
    _curl_requests = None
    _HAS_CURL_CFFI = False


class HttpError(Exception):
    """An HTTP error response (status is not 2xx)."""

    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} for {url}")
        self.status = status
        self.url = url


def get(url: str, *, timeout: float = 20.0) -> bytes:
    """Fetch ``url`` and return the response body.

    Raises :class:`HttpError` for non-2xx status codes. Returns an empty byte
    string only for an empty 2xx response body.
    """
    if _HAS_CURL_CFFI:
        try:
            resp = _curl_requests.get(
                url,
                headers={
                    "User-Agent": _USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
                    "image/avif,image/webp,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                    "Referer": "https://www.royalroad.com/",
                },
                timeout=timeout,
                impersonate="chrome120",
            )
            if resp.status_code >= 400:
                raise HttpError(resp.status_code, url)
            return resp.content
        except HttpError:
            raise
        except Exception:
            # Fall through to urllib when curl_cffi fails for any reason.
            pass

    req = Request(url, headers={"User-Agent": _USER_AGENT})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()
