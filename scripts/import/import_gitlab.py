#!/usr/bin/env python3
"""Copy a database from the old GitLab Hearth into a fresh GitHub Hearth one.

The two apps have separate migration chains, so the GitHub alembic cannot
upgrade a GitLab database. This copies the data across instead:

    export HEARTH_DATA_DIR=/some/empty/dir
    cd hearth && .venv/bin/python -m alembic upgrade head      # makes DEST
    HEARTH_PEOPLE=first,second .venv/bin/python ../scripts/import/import_gitlab.py \
        SRC_DB "$HEARTH_DATA_DIR/hearth.db" [--force]

SRC is opened read-only. DEST must be at the GitHub head and still unused;
--force empties the tables this writes to first. Every table in both schemas
is copied column by column, keeping ids so links between rows hold. Columns
and tables GitHub has no place for are listed, not copied. One transaction:
a failure leaves DEST as it was.

People: GitLab names a person by lowercased name ("person", garment
"owner"); GitHub uses user ids 1 and 2. HEARTH_PEOPLE gives the two names in
slot order, as the people-as-ids migration reads it; unset, the names found
are sorted. A name outside the two stops the import before anything changes.
"""
from __future__ import annotations

import os
import pathlib
import sqlite3
import sys

APP = pathlib.Path(__file__).resolve().parents[2] / "hearth"

# gitlab column that names a person, per table; on github it holds the slot
PERSON = {"verdict": "person", "choredone": "person", "workoutset": "person",
          "stretchlog": "person", "garment": "owner"}
# gitlab column -> github column, per table
RENAMES = {t: {c: "owner_id" if t == "garment" else "user_id"} for t, c in PERSON.items()}
RENAMES["car"] = {"pickerl_due": "inspection_due"}
# not copied as tables: github keeps these as the two slots and its settings
SPECIAL = {"alembic_version", "user", "household"}
# rows a fresh github database is migrated with: replaced, not "in use"
SEEDED = {"listdef"}


def github_head() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    return ScriptDirectory.from_config(Config(str(APP / "alembic.ini"))).get_current_head()


def tables(con) -> set[str]:
    return {r[0] for r in con.execute(
        "select name from sqlite_master where type='table' and name not like 'sqlite_%'")}


def columns(con, table) -> list[str]:
    return [r[1] for r in con.execute(f'pragma table_info("{table}")')]


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def people(src, src_tables) -> list[str]:
    """The two names in slot order. Raises if a row names anyone else."""
    seen = set()
    for t, col in PERSON.items():
        if t in src_tables and col in columns(src, t):
            seen |= {r[0] for r in src.execute(f"select distinct {q(col)} from {q(t)}") if r[0]}
    env = [p.strip().lower() for p in os.environ.get("HEARTH_PEOPLE", "").split(",") if p.strip()]
    names = env or sorted(seen)
    unknown = sorted(n for n in seen if n not in names)
    if unknown or len(names) > 2:
        raise SystemExit(f"cannot map {unknown or names} onto two people. Set HEARTH_PEOPLE "
                         "to the two names the GitLab rows use. Nothing was changed.")
    return names


def fix_slugs(rows: list[dict]) -> int:
    """GitHub's recipe slug is unique; GitLab's was not. Same rule as
    b3e8f1a2c4d6: the oldest keeps it, later ones get -2, -3, ..."""
    taken = {r["slug"] for r in rows}
    seen, changed = set(), 0
    for r in sorted(rows, key=lambda r: r["id"]):
        if r["slug"] in seen:
            n = 2
            while f"{r['slug']}-{n}" in taken:
                n += 1
            r["slug"] = f"{r['slug']}-{n}"
            taken.add(r["slug"])
            changed += 1
        seen.add(r["slug"])
    return changed


def main(argv: list[str]) -> int:
    force = "--force" in argv
    args = [a for a in argv if a != "--force"]
    if len(args) != 2:
        print(__doc__)
        return 2
    src_path, dest_path = (pathlib.Path(a).resolve() for a in args)
    for p in (src_path, dest_path):
        if not p.is_file():
            print(f"no such file: {p}")
            return 2
    src = sqlite3.connect(src_path.as_uri() + "?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    dest = sqlite3.connect(dest_path.as_uri() + "?mode=rw", uri=True)

    head = github_head()
    dt = tables(dest)
    at = dest.execute("select version_num from alembic_version").fetchone() \
        if "alembic_version" in dt else None
    if not at or at[0] != head:
        print(f"{dest_path} is at {at[0] if at else 'no revision'}, not the GitHub head {head}.\n"
              f"Migrate it first: cd {APP} && HEARTH_DATA_DIR={dest_path.parent} "
              ".venv/bin/python -m alembic upgrade head")
        return 1

    st = tables(src)
    common = sorted((st & dt) - SPECIAL)
    in_use = [t for t in common if t not in SEEDED and dest.execute(f"select 1 from {q(t)} limit 1").fetchone()]
    if dest.execute('select 1 from "user" where display_name != \'\' limit 1').fetchone():
        in_use.append("user (names set)")
    if dest.execute("select 1 from household where setup_done limit 1").fetchone():
        in_use.append("household (setup done)")
    if in_use and not force:
        print(f"{dest_path} already has data in: {', '.join(in_use)}.\n"
              "Refusing to mix two databases. Use a fresh one, or --force to empty these first.")
        return 1

    names = people(src, st)
    slot = {n: i for i, n in enumerate(names, 1)}
    rev = src.execute("select version_num from alembic_version").fetchone() \
        if "alembic_version" in st else None
    print(f"source {src_path} (GitLab revision {rev[0] if rev else '?'})")
    print(f"dest   {dest_path} (GitHub {head})")
    print(f"people: {', '.join(f'{n} -> user {i}' for n, i in slot.items()) or 'none found'}\n")

    report = []
    with dest:     # one transaction: commits at the end, rolls back on any error
        for t in common:
            ren = RENAMES.get(t, {})
            dcols = set(columns(dest, t))
            pairs = [(c, ren.get(c, c)) for c in columns(src, t) if ren.get(c, c) in dcols]
            dropped = [c for c in columns(src, t) if ren.get(c, c) not in dcols]
            rows = [{d: r[s] for s, d in pairs}
                    for r in src.execute(f"select * from {q(t)} order by rowid")]
            if t in PERSON and PERSON[t] in ren:
                d = ren[PERSON[t]]
                for r in rows:
                    r[d] = slot.get(r[d])      # "" (a shared garment) -> None
            notes = [f"{s} -> {d}" for s, d in pairs if s != d]
            if force or (t in SEEDED and rows):
                dest.execute(f"delete from {q(t)}")
            if t == "recipe" and (n := fix_slugs(rows)):
                notes.append(f"{n} duplicate slugs renumbered")
            if rows:
                cols = [d for _, d in pairs]
                dest.executemany(
                    f"insert into {q(t)} ({', '.join(map(q, cols))}) "
                    f"values ({', '.join('?' * len(cols))})",
                    [[r[c] for c in cols] for r in rows])
            for c in dropped:
                n = src.execute(f"select count(*) from {q(t)} where {q(c)} is not null "
                                f"and {q(c)} not in ('', 0)").fetchone()[0]
                notes.append(f"dropped {c} ({n} rows had a value)")
            report.append(f"copied   {t:<16}{len(rows):>6}  {'; '.join(notes)}")

        for i in (1, 2):
            name = names[i - 1].capitalize() if len(names) >= i else ""
            dest.execute('insert into "user" (id, display_name, is_admin) values (?, ?, 0) '
                         'on conflict(id) do update set display_name = excluded.display_name',
                         (i, name))
        dest.execute("insert into household (id, setup_done, last_backup_error) "
                     "values (1, ?, '') on conflict(id) do update set "
                     "setup_done = excluded.setup_done", (len(names) == 2,))

    for t in sorted(st - dt - SPECIAL):
        n = src.execute(f"select count(*) from {q(t)}").fetchone()[0]
        report.append(f"skipped  {t:<16}{n:>6}  no such table in GitHub Hearth")
    users = src.execute('select count(*) from "user"').fetchone()[0]
    report.append(f"skipped  {'user':<16}{users:>6}  GitHub's users are the two people above; "
                  "display_name, email and cr_profile_id are not kept")
    print("\n".join(report))
    for t in ("listdef", "progress", "watchstate"):
        col = "owner_user_id" if t == "listdef" else "user_id"
        if t in common and dest.execute(
                f"select 1 from {q(t)} where {col} not in (1, 2) limit 1").fetchone():
            print(f"warning: {t}.{col} has ids other than 1 and 2; GitHub has only those users")
    gallery = src_path.parent.parent / "gallery"
    print(f"\nPhotos: no table points at a file. The gallery is a directory: copy\n"
          f"  {gallery}/  (the photos and wheel.json)\n"
          f"to  $HEARTH_DATA_DIR/gallery/  yourself; this script does not.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
