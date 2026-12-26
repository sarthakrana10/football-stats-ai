import gzip
import json
import pathlib
import re
import subprocess
import sys
import time
import traceback
from datetime import date, datetime, timedelta, timezone

from app import answer, db, espn, reconcile
from app.db import DETAILED_FROM_SEASON

RECENT_DAYS = 45
CORRECTION_DAYS = 7
DETAILED_MATCHES_PER_RUN = 3
MAX_DAILY_SPEND_USD = 1
COMPETITIONS = ["eng.1", "esp.1", "ger.1", "ita.1", "fra.1", "uefa.champions"]
PRINT_SHOOTOUTS = ["shootouts", "print"]


def save_new(conn, competition, match_ids):
    known = db.known_match_ids(conn) if match_ids else set()
    new = [m for m in match_ids if m not in known]
    print(f"{competition}: {len(new)} new finished matches")
    for i, match_id in enumerate(new, 1):
        with conn.transaction():
            db.save_match(conn, *espn.parse_match(espn.summary(competition, match_id)))
        print(f"{i}/{len(new)} {match_id}")
        time.sleep(1)


def fill_detailed(conn, competition):
    filled = 0
    for match in db.matches_without_detailed(conn, competition, DETAILED_FROM_SEASON, 3 * DETAILED_MATCHES_PER_RUN):
        if filled == DETAILED_MATCHES_PER_RUN:
            break
        try:
            stats = {}
            for p in db.match_players(conn, match["id"]):
                stats[p["player_id"]] = espn.player_detailed(competition, match["id"], p["team_id"], p["player_id"])
                time.sleep(1)
            with conn.transaction():
                db.save_detailed(conn, match["id"], stats)
            filled += 1
        except Exception:
            traceback.print_exc()


def run(conn, competition, today):
    start = today - timedelta(days=RECENT_DAYS)
    save_new(conn, competition, espn.finished_match_ids(competition, start, today))
    fill_detailed(conn, competition)
    table = espn.parse_standings(espn.standings(competition))
    if table["groups"]:
        db.save_standings(conn, competition, table)


def correct(conn, competition, today):
    run(conn, competition, today)
    ids = db.recent_match_ids(conn, competition, today - timedelta(days=CORRECTION_DAYS))
    print(f"{competition}: re-fetching {len(ids)} matches")
    for match_id in ids:
        with conn.transaction():
            db.save_match(conn, *espn.parse_match(espn.summary(competition, match_id)))
        time.sleep(1)


def run_all(conn, today, nightly=False):
    failed = []
    for competition in COMPETITIONS:
        try:
            (correct if nightly else run)(conn, competition, today)
        except Exception:
            traceback.print_exc()
            failed.append(competition)
    db.refresh_ai_views(conn, only_if_changed=not nightly)
    if failed:
        raise RuntimeError(f"{db.SYNC_FAILED}{', '.join(failed)}")
    db.mark_synced(conn)
    answer.compute_examples(conn)
    if nightly:
        problems = []
        try:
            reconcile_all(conn)
        except RuntimeError as e:
            problems.append(str(e))
        spend = db.spend_yesterday(conn)
        if spend > MAX_DAILY_SPEND_USD:
            problems.append(f"Spend yesterday: ${spend:.2f}")
        if problems:
            raise RuntimeError("\n".join(problems))


def reconcile_all(conn):
    found = []
    for competition in COMPETITIONS:
        try:
            found += reconcile.mismatches(conn, competition)
        except Exception:
            traceback.print_exc()
            found.append(f"{competition}: could not be checked")
    if found:
        raise RuntimeError("Reconciliation found differences:\n" + "\n".join(found))


def covered_months(today):
    current = today.year if today.month >= 8 else today.year - 1
    months = []
    for season in range(current - 4, current + 1):
        months += [(season, m) for m in range(8, 13)] + [(season + 1, m) for m in range(1, 8)]
    return [ym for ym in reversed(months) if ym <= (today.year, today.month)]


def load(conn, today, max_months=None):
    done = db.loaded_months(conn)
    todo = [(c, y, m) for y, m in covered_months(today) for c in COMPETITIONS
            if (c, f"{y}{m:02d}") not in done]
    for competition, year, month in todo[:max_months]:
        first = date(year, month, 1)
        save_new(conn, competition, espn.finished_match_ids(competition, first, first))
        if (year, month) < (today.year, today.month):
            db.mark_month_loaded(conn, competition, f"{year}{month:02d}")
    db.refresh_ai_views(conn)


def shootouts(conn, today, only_print=False):
    """Writes nothing but shootout scores, so everything else the app has for these matches stays as it is."""
    matches = db.spring_matches(conn, "uefa.champions", date(*covered_months(today)[-1], 1))
    if only_print:
        for m in matches:
            print(f"{m['day']} {m['id']} {m['home']} {m['home_score']}-{m['away_score']} {m['away']}")
        print(f"{len(matches)} matches to fetch")
        return
    failed, found = [], 0
    for m in matches:
        try:
            match, _, _ = espn.parse_match(espn.summary("uefa.champions", m["id"]))
            if match["home_shootout"] is not None and match["away_shootout"] is not None:
                db.save_shootout(conn, match)
                found += 1
        except Exception:
            traceback.print_exc()
            failed.append(m["id"])
        time.sleep(1)
    print(f"Fetched {len(matches) - len(failed)} of {len(matches)} matches, {found} with a shootout score")
    if failed:
        raise RuntimeError(f"Failed matches: {', '.join(failed)}")


def export(conn, directory):
    data = json.dumps(db.export_tables(conn), default=str).encode()
    (pathlib.Path(directory) / "export.json.gz").write_bytes(gzip.compress(data, mtime=0))
    for args in (["add", "export.json.gz"],
                 ["-c", "user.name=Soccer Stats AI", "-c", "user.email=export@localhost",
                  "commit", "--allow-empty", "-m", "Weekly export"],
                 ["push", "origin", "HEAD"]):
        subprocess.run(["git", *args], cwd=directory, check=True)


def job(conn, args, today):
    if args == PRINT_SHOOTOUTS:
        return shootouts(conn, today, only_print=True)
    kind = args[0] if args else "sync"
    started = datetime.now(timezone.utc)
    try:
        if kind == "correct":
            db.prune_questions(conn)
        if kind == "export":
            export(conn, args[1])
        elif kind == "load":
            load(conn, today, int(args[1]) if len(args) > 1 else None)
        elif kind == "shootouts":
            shootouts(conn, today)
        else:
            run_all(conn, today, nightly=kind == "correct")
    except Exception as e:
        db.record_sync_run(conn, kind, started, datetime.now(timezone.utc), str(e) or type(e).__name__)
        raise
    db.record_sync_run(conn, kind, started, datetime.now(timezone.utc))


def main():
    asked = " ".join(sys.argv[1:])
    if not re.fullmatch(r"|correct|load( \d+)?|export .+|shootouts( print)?", asked):
        sys.exit(f"No such job: {asked}")
    with db.connect() as conn:
        conn.autocommit = True
        if sys.argv[1:] != PRINT_SHOOTOUTS:
            db.create_tables(conn)
        job(conn, sys.argv[1:], date.today())


if __name__ == "__main__":
    main()
