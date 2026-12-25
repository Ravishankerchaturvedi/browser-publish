"""HTTP client for a local browser bridge.

The bridge runs on the owner's machine and drives the owner's already-logged-in
browser. It exposes two JSON endpoints:

  GET  /status  -> {"ok": true, "platforms": ["linkedin", ...]}
  POST /post    -> {"id": "...", "link": "https://..."}

Nothing in this module reads, stores or forwards a cookie, password or API token.
The client only talks to the configured local URL.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8765"
USER_AGENT = "browser-publish/0.1"


class BridgeError(RuntimeError):
    """The local bridge could not be reached or returned an unusable response."""


def _real_http(method: str, url: str, payload=None, timeout: float = 15.0):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise BridgeError(f"bridge returned HTTP {e.code}: {detail}") from None
    except urllib.error.URLError as e:
        raise BridgeError(f"bridge unreachable: {e.reason}") from None
    except (TimeoutError, OSError) as e:
        raise BridgeError(f"bridge connection failed: {e}") from None
    try:
        return json.loads(body or "{}")
    except json.JSONDecodeError:
        raise BridgeError("bridge returned a response that is not JSON") from None


class BridgeClient:
    def __init__(self, url: str | None = None, http=None, timeout: float = 15.0):
        self.url = (url or DEFAULT_URL).rstrip("/")
        self.timeout = timeout
        self._http = http or self._default

    def _default(self, method, url, payload):
        return _real_http(method, url, payload, timeout=self.timeout)

    def status(self) -> dict:
        return self._http("GET", f"{self.url}/status", None)

    def post(self, job: dict) -> dict:
        return self._http("POST", f"{self.url}/post", job)
