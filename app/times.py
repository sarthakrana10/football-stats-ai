"""Times the parts of one question that aren't the AI, for the trace. Each request runs in its own context, so questions asked at once don't mix."""
import time
from contextvars import ContextVar
from functools import wraps

import psycopg
from psycopg.rows import dict_row

SQL_SHOWN = 200  # Enough to tell the queries apart without filling the log.

current = ContextVar("times", default=None)
in_names = ContextVar("in_names", default=False)


def ms_from(started):
    return round(1000 * (time.monotonic() - started))


def start(conn):
    """Starts the times of a question. Its main connection was made before this, in another context, so its time comes with it."""
    connected = getattr(conn, "connected", None)
    times = {"connections": [connected] if connected else [], "names_ms": 0, "queries": []}
    current.set(times)
    return times


class TimedCursor(psycopg.Cursor):
    def execute(self, query, *args, **kwargs):
        times, started = current.get(), time.monotonic()
        try:
            return super().execute(query, *args, **kwargs)
        finally:
            if times:
                times["queries"].append({"sql": " ".join(str(query).split())[:SQL_SHOWN], "ms": ms_from(started)})


def connect(to, url, **kwargs):
    times, started, conn = current.get(), time.monotonic(), None
    try:
        conn = psycopg.connect(url, prepare_threshold=None, row_factory=dict_row, cursor_factory=TimedCursor, **kwargs)
        return conn
    finally:
        connected = {"to": to, "ms": ms_from(started)}
        if conn:
            conn.connected = connected
        if times:
            times["connections"].append(connected)


def finding_names(find):
    """Adds the time of a function that finds names, once if it calls another."""
    @wraps(find)
    def timed(*args, **kwargs):
        times = current.get()
        if not times or in_names.get():
            return find(*args, **kwargs)
        started, token = time.monotonic(), in_names.set(True)
        try:
            return find(*args, **kwargs)
        finally:
            in_names.reset(token)
            times["names_ms"] += ms_from(started)
    return timed
