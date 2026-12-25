"""The site's AI calls. They are sent as the anthropic library sends them, as loading that library is most of a cold start."""
import json
import os
import platform
from types import SimpleNamespace

import httpx2

URL = "https://api.runware.ai"
# What the library sends. A test compares them with it, so an update of the library that changes them shows up there.
HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "User-Agent": "Anthropic/Python 2.20.0",
    "X-Stainless-Lang": "python",
    "X-Stainless-Package-Version": "2.20.0",
    "X-Stainless-OS": platform.system(),
    "X-Stainless-Arch": {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine(), platform.machine()),
    "X-Stainless-Runtime": platform.python_implementation(),
    "X-Stainless-Runtime-Version": platform.python_version(),
}


class APIError(Exception):
    pass


class APIConnectionError(APIError):
    pass


class APITimeoutError(APIConnectionError):
    pass


class APIStatusError(APIError):
    def __init__(self, status_code, text=""):
        super().__init__(f"Error code: {status_code} - {text}")
        self.status_code = status_code


class Client:
    def __init__(self):
        self.key = os.environ["RUNWARE_API_KEY"]
        self.http = httpx2.Client(follow_redirects=True)
        self.messages = self

    def create(self, timeout=600, **kwargs):
        headers = {
            "x-stainless-timeout": str(timeout), "x-stainless-retry-count": "0", "x-stainless-read-timeout": str(timeout),
            **HEADERS, "Authorization": f"Bearer {self.key}", "X-Stainless-Async": "false", "anthropic-version": "2026-10-21",
        }
        body = json.dumps(dict(sorted(kwargs.items())), ensure_ascii=False, separators=(",", ":")).encode()
        try:
            response = self.http.post(f"{URL}/v1/messages", content=body, headers=headers, timeout=timeout)
        except httpx2.TimeoutException as e:
            raise APITimeoutError(repr(e)) from e
        except Exception as e:
            raise APIConnectionError(repr(e)) from e
        if not response.is_success:
            raise APIStatusError(response.status_code, response.text)
        return json.loads(response.content, object_hook=lambda fields: SimpleNamespace(**fields))
