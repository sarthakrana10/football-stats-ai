import time
from datetime import date

from app import db, espn

COMPETITION = "eng.1"


def run(conn, competition, today):
    known = db.known_match_ids(conn)
    new = [m for m in espn.finished_match_ids(competition, espn.season_start(competition), today)
           if m not in known]
    print(f"{len(new)} new finished matches")
    for i, match_id in enumerate(new, 1):
        with conn.transaction():
            db.save_match(conn, *espn.parse_match(espn.summary(competition, match_id)))
        print(f"{i}/{len(new)} {match_id}")
        time.sleep(1)


def main():
    with db.connect() as conn:
        conn.autocommit = True
        db.create_tables(conn)
        run(conn, COMPETITION, date.today())


if __name__ == "__main__":
    main()
