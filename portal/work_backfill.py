"""Apply a reviewed historical batch without overwriting existing work."""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from portal.config import CATEGORIES, Settings
from portal.jobs import import_messages
from portal.store import Message, Work, connect


def validate(snapshot, review, media):
    evidence = set()
    for channel, rows in snapshot.items():
        for message_id, _, day, _, body, digest, _ in rows:
            date.fromisoformat(day)
            if body.strip():
                evidence.add((channel, str(message_id), day))
            if digest and (not re.fullmatch(r"[0-9a-f]{64}", digest) or not (media / digest[:2] / digest).is_file()):
                raise ValueError("Отсутствует фото из снимка")
    seen = set()
    for channel, message_id, day, object_key, category, quantity, _ in review:
        if (channel, str(message_id), day) not in evidence:
            raise ValueError("Для работы отсутствует сообщение за указанную дату")
        identity = (day, object_key, category)
        if identity in seen or not object_key.strip() or category not in CATEGORIES:
            raise ValueError("Повтор или неизвестная категория работы")
        if type(quantity) is not int or not 1 <= quantity <= 100:
            raise ValueError("Некорректное количество работ")
        seen.add(identity)


def apply(snapshot, review, media, sessions, settings):
    for channel, rows in snapshot.items():
        import_messages(sessions, settings, channel, (
            (message_id, album, date.fromisoformat(day), author, body, digest, error)
            for message_id, album, day, author, body, digest, error in rows
        ), media)
    inserted = 0
    with sessions.begin() as db:
        for channel, message_id, day, object_key, category, quantity, notes in review:
            source_id = db.scalar(select(Message.id).where(Message.channel == channel,
                                                          Message.external_id == str(message_id)))
            if source_id is None:
                raise ValueError("Подтверждающее сообщение не найдено в портале")
            statement = insert(Work).values(day=date.fromisoformat(day), object_key=object_key,
                                           category=category, quantity=quantity, occurrence=1,
                                           notes=notes, message_id=source_id)
            added = db.scalar(statement.on_conflict_do_nothing().returning(Work.id))
            inserted += int(added is not None)
    return inserted


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("media", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        snapshot = json.loads(args.snapshot.read_text())
        review = json.loads(args.review.read_text())
        validate(snapshot, review, args.media)
        inserted = None
        if args.apply:
            settings = Settings.from_env()
            inserted = apply(snapshot, review, args.media, connect(settings), settings)
    except Exception as error:
        # Source messages and SQL parameters may contain private operational data.
        print(f"Импорт прерван: {type(error).__name__}", file=sys.stderr)
        return 1
    print(json.dumps({"messages": sum(map(len, snapshot.values())), "work_rows": len(review), "inserted": inserted}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
