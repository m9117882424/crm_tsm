import argparse
import json
import re
import time
from datetime import date
from pathlib import Path

import httpx
import psycopg
from sqlalchemy import select, text, update
from sqlalchemy.exc import SQLAlchemyError

from portal.config import Settings
from portal.reports import dispatch_report, local_now, queue_scheduled_report
from portal.telegram import send_message
from portal.store import Attachment, Delivery, Message, Task, connect, store_file


def dispatch_one(sessions, settings, client):
    if not settings.telegram_token or not settings.destinations:
        raise ValueError("Настройте бота и список получателей")
    while True:
        with sessions.begin() as db:
            delivery = db.scalar(select(Delivery).where(Delivery.state == "pending").order_by(Delivery.id).limit(1))
            if not delivery:
                return None
            claimed = db.execute(update(Delivery).where(
                Delivery.id == delivery.id, Delivery.state == "pending"
            ).values(state="sending"))
            if claimed.rowcount == 1:
                task = db.get(Task, delivery.task_id)
                break
    lines = [f"Задача №{task.id} · {task.title}", task.details]
    if task.due:
        lines.append(f"Срок — {task.due:%d.%m.%Y}")
    state, remote_id = send_message(
        settings, client, delivery.destination, delivery.chat_id, "\n".join(lines).strip(),
    )
    with sessions.begin() as db:
        db.execute(update(Delivery).where(Delivery.id == delivery.id).values(state=state, remote_id=remote_id))
    return state


SOURCE_QUERY = """
    SELECT m.message_id, m.album, (m.sent_at AT TIME ZONE 'Europe/Istanbul')::date,
           coalesce(m.author_name, ''), m.body, m.digest, m.media_error
    FROM ops.latest_messages m
    JOIN ops.channels c ON c.id=m.channel_id
    WHERE c.network='telegram' AND c.external_id=%s
      AND m.sent_at >= (%s::date::timestamp AT TIME ZONE 'Europe/Istanbul')
      AND m.sent_at < ((%s::date+1)::timestamp AT TIME ZONE 'Europe/Istanbul')
    ORDER BY m.sent_at, m.message_id
"""


def import_messages(sessions, settings, channel, rows, media_root):
    with sessions.begin() as db:
        lock_import(db, channel)
        for external_id, album, day, author, body, digest, error in rows:
            record = upsert_message(db, channel, external_id, album, day, author, body, error)
            if not digest or db.scalar(select(Attachment.id).where(
                Attachment.message_id == record.id, Attachment.digest == digest
            )):
                continue
            if not media_root or not re.fullmatch(r"[0-9a-f]{64}", digest):
                record.media_error = "Файл недоступен для копирования"
                continue
            try:
                with (media_root / digest[:2] / digest).open("rb") as file:
                    attachment = store_file(settings, file, f"telegram-{external_id}.jpg", digest)
            except (OSError, ValueError):
                record.media_error = "Файл недоступен или не прошёл проверку"
            else:
                attachment.message_id = record.id
                db.add(attachment)


def lock_import(db, channel):
    db.execute(text("SELECT pg_advisory_xact_lock(27310, hashtext(:channel))"), {"channel": channel})


def upsert_message(db, channel, external_id, album, day, author, body, error):
    record = db.scalar(select(Message).where(
        Message.channel == channel, Message.external_id == str(external_id)))
    if record is None:
        record = Message(channel=channel, external_id=str(external_id))
        db.add(record)
    record.album = album
    record.day = day
    record.author = author[:150]
    record.body = body
    record.media_error = error
    db.flush()
    return record


def import_archive(sessions, settings, channel, index, media_root):
    media_root = media_root.resolve(strict=True)
    entries = json.loads(index.read_text())
    if not isinstance(entries, list):
        raise ValueError("Индекс архива должен содержать JSON-массив")
    with sessions.begin() as db:
        lock_import(db, channel)
        for entry in entries:
            external_id = entry["id"]
            if type(external_id) is not int or external_id < 1:
                raise ValueError("В индексе требуется положительный ID сообщения")
            record = upsert_message(
                db, channel, external_id, entry.get("album"), date.fromisoformat(entry["date"]),
                entry.get("author", ""), entry.get("text", ""), None,
            )
            for item in entry.get("files", []):
                candidate = (media_root / item["path"]).resolve()
                if not candidate.is_relative_to(media_root) or not candidate.is_file():
                    raise ValueError("Файл не найден в каталоге архива")
                with candidate.open("rb") as stream:
                    attachment = store_file(settings, stream, item["name"])
                if not db.scalar(select(Attachment.id).where(
                    Attachment.message_id == record.id, Attachment.digest == attachment.digest
                )):
                    attachment.message_id = record.id
                    db.add(attachment)

def report_worker(sessions, settings):
    if not settings.telegram_token or not settings.destinations:
        raise ValueError("Настройте бота и список получателей")
    with httpx.Client(timeout=20) as client:
        while True:
            try:
                queue_scheduled_report(sessions, settings, local_now())
                result = dispatch_report(sessions, settings, client)
                if result:
                    print(f"report delivery: {result}", flush=True)
                    continue
            except SQLAlchemyError:
                # Avoid writing database parameters or notification content to the service log.
                print("report worker: PostgreSQL temporarily unavailable", flush=True)
            time.sleep(10)


def main():
    import os

    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("dispatch-one")
    commands.add_parser("report-worker")
    importer = commands.add_parser("import-ops")
    importer.add_argument("channel", help="Согласованный ID чата из ops.channels")
    importer.add_argument("start", type=date.fromisoformat)
    importer.add_argument("end", type=date.fromisoformat)
    archive = commands.add_parser("import-archive")
    archive.add_argument("channel")
    archive.add_argument("index", type=Path)
    archive.add_argument("media_root", type=Path)
    args = parser.parse_args()
    if args.command in {"import-archive", "import-ops"} and not re.fullmatch(r"-?\d+", args.channel):
        parser.error("Проверьте ID чата")
    settings = Settings.from_env()
    sessions = connect(settings)
    if args.command == "dispatch-one":
        with httpx.Client(timeout=20) as client:
            print(dispatch_one(sessions, settings, client) or "empty")
    elif args.command == "report-worker":
        report_worker(sessions, settings)
    elif args.command == "import-archive":
        import_archive(sessions, settings, args.channel, args.index, args.media_root)
    else:
        if args.end < args.start:
            parser.error("Проверьте период")
        source = os.getenv("PORTAL_OPS_DSN")
        if not source:
            parser.error("Укажите PORTAL_OPS_DSN с доступом только на чтение")
        media = os.getenv("PORTAL_OPS_MEDIA")
        with psycopg.connect(source) as connection:
            connection.read_only = True
            with connection.cursor(name="portal_import") as cursor:
                cursor.execute(SOURCE_QUERY, (args.channel, args.start, args.end))
                import_messages(sessions, settings, args.channel, cursor, Path(media) if media else None)


if __name__ == "__main__":
    main()
