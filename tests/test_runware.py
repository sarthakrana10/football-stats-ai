import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app import answer, runware

REPLY = {"id": "m", "type": "message", "role": "assistant", "model": "x", "stop_reason": "end_turn",
         "content": [{"type": "thinking", "thinking": "", "signature": "s"}, {"type": "text", "text": '{"question": "é?"}'}],
         "usage": {"input_tokens": 11, "output_tokens": 7, "cache_read_input_tokens": 3, "cache_creation_input_tokens": None}}


@pytest.fixture
def provider(monkeypatch):
    """A stand-in for Runware. Set reply to what it does with a request."""
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            server.got.append((self.path, self.headers.items(), body))
            server.reply(self)

        def send(self, code, body, length=None):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", length or len(body))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.got = []
    server.reply = lambda h: h.send(200, json.dumps(REPLY).encode())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("RUNWARE_API_KEY", "rw-test-key")
    monkeypatch.setattr(runware, "URL", f"http://127.0.0.1:{server.server_port}")
    yield server
    server.shutdown()
    server.server_close()


def ask(client, **options):
    return client.messages.create(model=answer.MODEL, max_tokens=5, messages=[{"role": "user", "content": "hi"}], **options)


def test_the_site_starts_without_the_slow_ai_library():
    loaded = subprocess.check_output([sys.executable, "-c", "import sys, app.main; print('anthropic' in sys.modules)"], text=True)
    assert loaded.strip() == "False"


@pytest.mark.parametrize("options", [{}, {"timeout": 14.25}])
@pytest.mark.parametrize("schema, think", [(answer.Rewritten, True), (answer.Request, True), (answer.Computed, True), (answer.Headline, False)])
def test_a_call_asks_for_the_same_as_the_ai_library_byte_for_byte(provider, options, schema, think):
    class Timed:
        def __init__(self, client):
            self.client, self.messages = client, self

        def create(self, **kwargs):
            return self.client.messages.create(**options, **kwargs)

    for client in (answer.ai_client(), runware.Client()):
        try:
            answer.ask_ai(Timed(client), answer.PICK, 'Müller\'s "goals" \u2028 ⚽', schema, think=think)
        except ValueError:
            pass  # the reply only fits one of the schemas
    def but_for_who_sends_it(request):
        path, headers, body = request
        return path, {k.lower(): v for k, v in headers if k.lower() != "user-agent" and not k.lower().startswith("x-stainless")}, body
    library, ours = provider.got
    assert but_for_who_sends_it(ours) == but_for_who_sends_it(library)
    assert "anthropic" not in dict(ours[1])["User-Agent"].lower()


def test_a_reply_has_the_text_and_the_tokens(provider):
    reply = ask(runware.Client())
    assert next(b.text for b in reply.content if b.type == "text") == '{"question": "é?"}'
    usage = reply.usage
    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_input_tokens, usage.cache_creation_input_tokens) == (11, 7, 3, None)


@pytest.mark.parametrize("code", [400, 401, 408, 409, 429, 500, 529])
def test_a_refusal_says_its_code_and_is_not_sent_again(provider, code):
    provider.reply = lambda h: h.send(code, b'{"error": {"message": "no"}}')
    with pytest.raises(runware.APIStatusError, match=f"{code}.*no") as error:
        ask(runware.Client())
    assert (error.value.status_code, len(provider.got)) == (code, 1)


def test_a_provider_that_says_nothing_is_a_timeout(provider):
    provider.reply = lambda h: time.sleep(0.5)
    with pytest.raises(runware.APITimeoutError):
        ask(runware.Client(), timeout=0.1)


def test_a_connection_dropped_halfway_is_a_connection_error(provider):
    def drop(handler):
        handler.send(200, b'{"content":', length=500)
        handler.close_connection = True

    provider.reply = drop
    with pytest.raises(runware.APIConnectionError) as error:
        ask(runware.Client())
    assert not isinstance(error.value, runware.APITimeoutError)


def test_a_reply_that_is_not_json_is_a_value_error(provider):
    provider.reply = lambda h: h.send(200, b'{"content": [')
    with pytest.raises(ValueError):
        ask(runware.Client())


def test_a_redirect_to_another_host_does_not_pass_the_key_on(provider):
    def redirect(handler):
        if len(provider.got) > 1:
            return handler.send(200, json.dumps(REPLY).encode())
        handler.send_response(307)
        handler.send_header("Location", f"http://localhost:{provider.server_port}/elsewhere")
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    provider.reply = redirect
    ask(runware.Client())
    first, second = [{k.lower() for k, _ in headers} for _, headers, _ in provider.got]
    assert "authorization" in first and "authorization" not in second
