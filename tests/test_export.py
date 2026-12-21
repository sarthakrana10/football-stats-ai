import gzip
import json
import subprocess

import pytest

from app import sync
from tests.test_sync import TODAY, ask_logged, conn


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def private_repo(tmp_path):
    remote = tmp_path / "remote.git"
    git("init", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    git("clone", str(remote), "checkout", cwd=tmp_path)
    return remote, tmp_path / "checkout"


def exported(remote, tmp_path):
    git("clone", str(remote), "check", cwd=tmp_path)
    return json.loads(gzip.decompress((tmp_path / "check" / "export.json.gz").read_bytes()))


def test_export_commits_every_question_to_the_private_repo(conn, private_repo, tmp_path):
    remote, checkout = private_repo
    first = ask_logged(conn, 1)
    second = ask_logged(conn, 200, flagged=True)
    sync.job(conn, ["export", str(checkout)], TODAY)
    data = exported(remote, tmp_path)
    assert sorted(q["id"] for q in data["questions"]) == sorted([first, second])
    assert data["questions"][0]["trace"] == {"calls": []}
    [run] = conn.execute("select * from sync_runs where kind = 'export'").fetchall()
    assert run["passed"] is True


def test_export_includes_test_runs_when_the_table_exists(conn, private_repo, tmp_path):
    remote, checkout = private_repo
    conn.execute("create table test_runs (id int, passed boolean)")
    conn.execute("insert into test_runs values (1, true)")
    sync.job(conn, ["export", str(checkout)], TODAY)
    assert exported(remote, tmp_path)["test_runs"] == [{"id": 1, "passed": True}]


def test_a_failed_push_records_a_failed_export(conn, tmp_path):
    with pytest.raises(Exception):
        sync.job(conn, ["export", str(tmp_path / "missing")], TODAY)
    [run] = conn.execute("select * from sync_runs where kind = 'export'").fetchall()
    assert run["passed"] is False
