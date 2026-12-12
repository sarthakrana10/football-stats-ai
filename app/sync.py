import time
from datetime import date

from app import db, espn

COMPETITION = "eng.1"


def main():
    with db.connect() as conn:
        db.create_tables(conn)
        known = db.known_match_ids(conn)
        new = [m for m in espn.finished_match_ids(COMPETITION, espn.season_start(COMPETITION), date.today())
               if m not in known]
        print(f"{len(new)} new finished matches")
        for i, match_id in enumerate(new, 1):
            db.save_match(conn, *espn.parse_match(espn.summary(COMPETITION, match_id)))
            conn.commit()
            print(f"{i}/{len(new)} {match_id}")
            time.sleep(1)


if __name__ == "__main__":
    main()
