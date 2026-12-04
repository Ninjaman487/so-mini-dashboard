"""HTTP GET for the exe (urllib) and for a browser (the page's own XMLHttpRequest)."""
from __future__ import annotations

import email.message
import io
import urllib.error
import urllib.request

from .tasks import BROWSER

# Headers a browser sets itself, or that would need the server's permission across origins.
_BROWSER_SKIP = {"user-agent", "accept-encoding", "if-none-match"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class _Response:
    def __init__(self, url: str, status: int, headers, body: bytes):
        self.url, self.status, self.headers = url, status, headers
        self._body = io.BytesIO(body)

    def read(self, n: int = -1) -> bytes:
        return self._body.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _BrowserOpener:
    def open(self, req, timeout=None):
        from js import XMLHttpRequest  # noqa: PLC0415 - only in a browser
        url = req.full_url if isinstance(req, urllib.request.Request) else str(req)
        xhr = XMLHttpRequest.new()
        xhr.open("GET", url, False)
        if isinstance(req, urllib.request.Request):
            for k, v in req.header_items():
                if k.lower() not in _BROWSER_SKIP:
                    xhr.setRequestHeader(k, v)
        try:
            xhr.send()
        except Exception as e:  # noqa: BLE001 - offline or refused
            raise urllib.error.URLError(str(e)) from None
        if xhr.status == 0:
            raise urllib.error.URLError("network error")
        headers = email.message.Message()
        for line in str(xhr.getAllResponseHeaders() or "").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip()] = v.strip()
        body = str(xhr.responseText or "").encode("utf-8")
        if xhr.status >= 300:
            raise urllib.error.HTTPError(url, int(xhr.status), str(xhr.statusText), headers, io.BytesIO(body))
        return _Response(url, int(xhr.status), headers, body)


OPENER = _BrowserOpener() if BROWSER else urllib.request.build_opener(_NoRedirect)


def get(url: str, headers: dict | None = None, timeout: float = 15):
    return OPENER.open(urllib.request.Request(url, headers=headers or {}), timeout=timeout)
