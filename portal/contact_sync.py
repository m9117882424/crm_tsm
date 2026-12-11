"""Copy a deliberately limited projection of legacy records into the portal."""
import argparse
import json
import re
import sqlite3
import sys
from contextlib import closing
from itertools import islice
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert

from portal.config import Settings
from portal.contact import normalize_phone
from portal.contact_models import Appeal, Call, CallEvent, Employee
from portal.store import connect


def surname_from_source(full_name, name_ru):
    name = name_ru or full_name
    parts = name.strip().split()
    if not parts:
        return ""
    # The Russian field is surname-first. Latin display names from the old directory use name first.
    return parts[0] if name_ru or re.search(r"[А-Яа-яЁё]", name) else parts[-1]


def export_snapshot(filename, include_people):
    if not filename.is_file():
        raise FileNotFoundError("Исходная база недоступна")
    with closing(sqlite3.connect(filename.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.row_factory = sqlite3.Row
        source.execute("BEGIN")
        employees = []
        if include_people:
            for row in source.execute("SELECT pass_id, full_name, name_ru, phone, department FROM people"):
                employees.append(dict(pass_id=row["pass_id"],
                                      surname=surname_from_source(row["full_name"], row["name_ru"]),
                                      phone=normalize_phone(row["phone"]), department=row["department"]))
        return {
            "people": employees,
            "calls": [dict(row) for row in source.execute("SELECT id, number, pass_id, event, result, ts, updated_at FROM calls")],
            "appeals": [dict(row) for row in source.execute("SELECT id AS legacy_id, pass_id, body, created_at, author FROM appeals")],
            "events": [dict(row) for row in source.execute("SELECT event_id, received_at FROM events")],
        }


def batches(rows, size=300):
    rows = iter(rows)
    while batch := list(islice(rows, size)):
        yield batch


def copy_new(db, model, rows, key):
    for group in batches(rows):
        db.execute(insert(model).values(group).on_conflict_do_nothing(index_elements=[key]))


def import_snapshot(sessions, snapshot):
    with sessions.begin() as db:
        db.execute(text("SELECT pg_advisory_xact_lock(30734019)"))
        # Existing portal cards can be edited independently of the legacy directory.
        limited = ({key: row[key] for key in ("pass_id", "surname", "phone", "department")}
                   for row in snapshot["people"])
        copy_new(db, Employee, limited, Employee.pass_id)
        copy_new(db, CallEvent, snapshot["events"], CallEvent.event_id)
        copy_new(db, Appeal, snapshot["appeals"], Appeal.legacy_id)
        phones = {row["number"] for row in snapshot["calls"] if row["number"] and row["pass_id"] is None}
        employee_by_phone = dict(db.execute(select(Employee.phone, Employee.pass_id)
                                            .where(Employee.phone.in_(phones))).all()) if phones else {}
        calls = [dict(row, pass_id=row["pass_id"] or employee_by_phone.get(row["number"])) for row in snapshot["calls"]]
        for group in batches(calls):
            statement = insert(Call).values(group)
            old = Call.__table__.c
            db.execute(statement.on_conflict_do_update(index_elements=[old.id], set_={
                "number": statement.excluded.number,
                "pass_id": func.coalesce(old.pass_id, statement.excluded.pass_id),
                "event": statement.excluded.event,
                "result": statement.excluded.result,
                "updated_at": statement.excluded.updated_at,
            }, where=old.updated_at < statement.excluded.updated_at))
        return {model.__tablename__: db.scalar(select(func.count()).select_from(model))
                for model in (Employee, Call, Appeal, CallEvent)}


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode", required=True)
    export = sub.add_parser("export-legacy")
    export.add_argument("sqlite", type=Path)
    export.add_argument("--people", action="store_true")
    sub.add_parser("import-snapshot")
    args = parser.parse_args()
    if args.mode == "export-legacy":
        json.dump(export_snapshot(args.sqlite, args.people), sys.stdout, ensure_ascii=False)
    else:
        try:
            counts = import_snapshot(connect(Settings.from_env()), json.load(sys.stdin))
        except Exception as error:
            # A database exception can include employee data in its parameters.
            print(f"Импорт прерван: {type(error).__name__}", file=sys.stderr)
            return 1
        print(json.dumps(counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
