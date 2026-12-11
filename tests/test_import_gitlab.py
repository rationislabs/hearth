"""Checks for scripts/import/import_gitlab.py: a database built by the old
GitLab app's own migrations lands in a fresh GitHub one with ids, renamed
columns and people mapped, and a second run refuses.

Needs the GitLab repo for its migrations (HEARTH_GITLAB_REPO, or the usual
checkout path); without it, as in CI, this skips.

    hearth/.venv/bin/python tests/test_import_gitlab.py
"""
import os
import pathlib
import sqlite3
import subprocess
import sys

GITLAB = pathlib.Path(os.environ.get(
    "HEARTH_GITLAB_REPO", pathlib.Path.home() / "Development/pro/gitlab/rationis_labs/hearth"))
if not (GITLAB / "hearth" / "alembic.ini").exists():
    print("skipped: gitlab repo not found")
    sys.exit(0)

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import _db  # noqa: E402

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "import" / "import_gitlab.py"
SRC = _db.DATA / "gitlab.db"
DEST = _db.DATA / "hearth.db"


def gitlab_db() -> None:
    from alembic import command
    from alembic.config import Config
    cfg = Config()      # no ini file: its env.py then skips the INFO logging setup
    cfg.set_main_option("script_location", str(GITLAB / "hearth" / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{SRC}")
    command.upgrade(cfg, "head")


def put(con, table, **vals) -> None:
    """Insert one row, filling any required column the test does not care about."""
    for _, col, typ, notnull, default, pk in con.execute(f'pragma table_info("{table}")'):
        if notnull and default is None and not pk and col not in vals:
            vals[col] = "2026-01-01" if typ.startswith("DATE") else "" if typ == "VARCHAR" else 0
    cols = ", ".join(f'"{c}"' for c in vals)
    con.execute(f'insert into "{table}" ({cols}) values ({", ".join("?" * len(vals))})',
                list(vals.values()))


def seed() -> None:
    con = sqlite3.connect(SRC)
    put(con, "user", id=1, display_name="anahandle", email="a@example.com", cr_profile_id="cr1")
    put(con, "title", id=5, name="Show", external_id="G123", tmdb_id=9)
    put(con, "listdef", id=3, name="Watching", owner_user_id=1)
    put(con, "membership", id=4, title_id=5, list_id=3)
    put(con, "watchstate", id=6, user_id=1, title_id=5, state="watching")
    put(con, "car", id=7, name="Wagon", pickerl_due="2027-03-01")
    put(con, "verdict", id=1, person="ana", kind="title", row_id=5, value="up",
        updated_at="2026-01-01 00:00:00")
    put(con, "verdict", id=2, person="ben", kind="title", row_id=5, value="down",
        updated_at="2026-01-01 00:00:00")
    put(con, "garment", id=1, name="Tee", owner="ben")
    put(con, "garment", id=2, name="Scarf", owner="")
    put(con, "chore", id=2, name="Mop", room="kitchen")
    put(con, "choredone", id=3, chore_id=2, person="ana", day="2026-02-02")
    put(con, "workoutset", id=4, person="ben", exercise="squat", kg=40, reps=5)
    put(con, "recipe", id=1, name="Chili", slug="chili", created_at="2026-01-01 00:00:00")
    put(con, "recipe", id=2, name="Chili!", slug="chili", created_at="2026-01-02 00:00:00")
    put(con, "wifinetwork", id=1, ssid="home")
    con.commit()
    con.close()


def run(*args, people="ana,ben"):
    p = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True,
                       text=True, env={**os.environ, "HEARTH_PEOPLE": people})
    return p.returncode, p.stdout + p.stderr


def rows(sql):
    con = sqlite3.connect(DEST)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_import_maps_rows_columns_and_people():
    code, out = run(SRC, DEST)
    assert code == 0, out
    assert rows('select id, display_name from "user" order by id') == [(1, "Ana"), (2, "Ben")]
    assert rows("select setup_done from household") == [(1,)]
    assert rows("select id, name from title") == [(5, "Show")]
    assert rows("select id, owner_user_id from listdef") == [(3, 1)]
    assert rows("select title_id, list_id from membership") == [(5, 3)]
    assert rows("select user_id, title_id, state from watchstate") == [(1, 5, "watching")]
    assert rows("select id, inspection_due from car") == [(7, "2027-03-01")]
    assert rows("select user_id, value from verdict order by id") == [(1, "up"), (2, "down")]
    assert rows("select name, owner_id from garment order by id") == [("Tee", 2), ("Scarf", None)]
    assert rows("select id, name from chore") == [(2, "Mop")]
    assert rows("select chore_id, user_id, day from choredone") == [(2, 1, "2026-02-02")]
    assert rows("select user_id, exercise from workoutset") == [(2, "squat")]
    assert rows("select id, slug from recipe order by id") == [(1, "chili"), (2, "chili-2")]
    assert "wifinetwork" in out and "no such table" in out
    assert "dropped pickerl_due" not in out and "pickerl_due -> inspection_due" in out
    assert "dropped external_id (1 rows had a value)" in out


def test_second_run_refuses_and_force_replaces():
    code, out = run(SRC, DEST)
    assert code == 1 and "Refusing" in out, out
    code, out = run(SRC, DEST, "--force")
    assert code == 0, out
    assert rows("select count(*) from verdict") == [(2,)]


def test_unknown_person_changes_nothing():
    code, out = run(SRC, DEST, "--force", people="ana,cy")
    assert code != 0 and "ben" in out, out
    assert rows("select count(*) from verdict") == [(2,)]


def test_unmigrated_dest_refuses():
    empty = _db.DATA / "empty.db"
    sqlite3.connect(empty).close()
    code, out = run(SRC, empty)
    assert code == 1 and "Migrate it first" in out, out


if __name__ == "__main__":
    gitlab_db()
    seed()
    _db.migrate()
    for fn in (test_import_maps_rows_columns_and_people,
               test_second_run_refuses_and_force_replaces,
               test_unknown_person_changes_nothing,
               test_unmigrated_dest_refuses):
        fn()
        print(f"  ok  {fn.__name__}")
    print("import_gitlab checks passed")
