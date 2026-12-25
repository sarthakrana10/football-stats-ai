"""What several requests at once do when the names have to be read again."""
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import psycopg
import pytest

from app import db, names
from tests import conftest


class Database:
    """Gives one more player each time the names are read. A reading can be made to wait or to fail."""
    def __init__(self):
        self.readings, self.started, self.go_on, self.fails = 0, threading.Event(), threading.Event(), False
        self.go_on.set()

    def names(self, conn, everyone=False):
        self.readings += 1
        reading = self.readings
        self.started.set()
        assert self.go_on.wait(10)
        if self.fails:
            raise psycopg.OperationalError("the connection is lost")
        return [{"id": str(n), "name": f"Player {n}", "club": "PSV"} for n in range(reading)]

    def hold(self):
        self.started.clear()
        self.go_on.clear()


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(names, "time", SimpleNamespace(monotonic=lambda: clock.now))
    return clock


@pytest.fixture
def database(monkeypatch):
    database = Database()
    monkeypatch.setattr(db, "names", database.names)
    yield database
    database.go_on.set()


@pytest.fixture
def pool(database):
    with ThreadPoolExecutor(8) as pool:
        yield pool
        database.go_on.set()


def known():
    return len(conftest.names_index(None).rows)


def test_one_request_reads_the_names_again_and_the_others_go_on_with_the_old_ones(clock, database, pool):
    known()
    clock.now += names.RELOAD_SECONDS
    database.hold()
    reader = pool.submit(known)
    assert database.started.wait(5)
    assert [f.result(5) for f in [pool.submit(known) for _ in range(5)]] == [1] * 5
    database.go_on.set()
    assert reader.result(5) == known() == 2


def test_the_first_requests_wait_for_one_reading(clock, database, pool):
    database.hold()
    first = [pool.submit(known) for _ in range(6)]
    assert database.started.wait(5)
    database.go_on.set()
    assert [f.result(5) for f in first] == [1] * 6


@pytest.mark.parametrize("read_before", [False, True])
def test_after_a_failed_reading_the_next_request_tries_again(clock, database, read_before):
    if read_before:
        known()
        clock.now += names.RELOAD_SECONDS
    database.fails = True
    with pytest.raises(psycopg.OperationalError):
        known()
    database.fails = False
    assert known() == 2 + read_before


def test_the_first_requests_each_try_when_a_reading_fails(clock, database, pool):
    database.hold()
    database.fails = True
    first = [pool.submit(known) for _ in range(4)]
    assert database.started.wait(5)
    database.go_on.set()
    assert all(isinstance(f.exception(5), psycopg.OperationalError) for f in first)
    assert database.readings == 4


def test_another_request_reads_the_names_when_a_reading_hangs(clock, database, pool):
    known()
    clock.now += names.RELOAD_SECONDS
    database.hold()
    hung = pool.submit(known)
    assert database.started.wait(5)
    clock.now += names.READING_SECONDS
    database.started.clear()
    second = pool.submit(known)
    assert database.started.wait(5)
    assert not hung.done()
    database.go_on.set()
    assert second.result(5) == 3


def test_the_first_requests_do_not_wait_for_long_on_a_reading_that_hangs(clock, database, pool, monkeypatch):
    monkeypatch.setattr(names, "READING_SECONDS", 0.05)
    database.hold()
    hung = pool.submit(known)
    assert database.started.wait(5)
    database.started.clear()
    second = pool.submit(known)
    assert database.started.wait(5)
    assert not hung.done()
    database.go_on.set()
    assert second.result(5) == 2
