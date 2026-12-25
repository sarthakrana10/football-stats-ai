"""The site's AI calls. They ask for the same as the anthropic library would, as loading that library is most of a cold start."""
import json
import os
from types import SimpleNamespace

import httpx2

URL = "https://api.runware.ai"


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
        headers = {"Accept": "application/json", "Content-Type": "application/json", "Authorization": f"Bearer {self.key}", "anthropic-version": "2026-10-21"}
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
