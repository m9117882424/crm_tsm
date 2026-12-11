import hashlib
import os
import re
import tempfile
from datetime import date, datetime, time, timezone
from pathlib import Path

from sqlalchemy import Date, DateTime, ForeignKey, String, Text, Time, UniqueConstraint, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

MAX_FILE = 20 * 1024 * 1024


def utcnow():
    return datetime.now(timezone.utc)


class Model(DeclarativeBase):
    pass


class Message(Model):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("channel", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(60))
    external_id: Mapped[str] = mapped_column(String(60))
    album: Mapped[str | None] = mapped_column(String(60))
    day: Mapped[date] = mapped_column(Date, index=True)
    author: Mapped[str] = mapped_column(String(150))
    body: Mapped[str] = mapped_column(Text)
    media_error: Mapped[str | None] = mapped_column(String(100))


class Work(Model):
    __tablename__ = "work"
    __table_args__ = (
        UniqueConstraint("day", "object_key", "category", "occurrence"),
        UniqueConstraint("message_id", "object_key", "category"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    object_key: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(40))
    occurrence: Mapped[int] = mapped_column(default=1)
    quantity: Mapped[int]
    notes: Mapped[str] = mapped_column(Text)
    message_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id"))


class Task(Model):
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(180))
    details: Mapped[str] = mapped_column(Text)
    due: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(24), default="open")
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Delivery(Model):
    __tablename__ = "deliveries"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), unique=True)
    destination: Mapped[str] = mapped_column(String(150))
    chat_id: Mapped[str] = mapped_column(String(30))
    state: Mapped[str] = mapped_column(String(25), default="pending", index=True)
    remote_id: Mapped[str | None] = mapped_column(String(30))


class ReportSchedule(Model):
    __tablename__ = "report_schedule"
    id: Mapped[int] = mapped_column(primary_key=True)
    destination: Mapped[str] = mapped_column(String(150))
    chat_id: Mapped[str] = mapped_column(String(30))
    send_at: Mapped[time] = mapped_column(Time)
    start_on: Mapped[date] = mapped_column(Date)
    enabled: Mapped[bool]


class ReportDelivery(Model):
    __tablename__ = "report_deliveries"
    __table_args__ = (UniqueConstraint("day", "chat_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date)
    destination: Mapped[str] = mapped_column(String(150))
    chat_id: Mapped[str] = mapped_column(String(30))
    body: Mapped[str] = mapped_column(Text)
    trigger: Mapped[str] = mapped_column(String(12))
    state: Mapped[str] = mapped_column(String(25), default="pending", index=True)
    remote_id: Mapped[str | None] = mapped_column(String(30))
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Attachment(Model):
    __tablename__ = "attachments"
    __table_args__ = (UniqueConstraint("message_id", "digest"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    digest: Mapped[str] = mapped_column(String(64))
    size: Mapped[int]
    message_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id"))
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def connect(settings):
    from portal import contact_models  # Register contact-center tables before schema creation.

    settings.data.mkdir(mode=0o700, parents=True, exist_ok=True)
    engine = create_engine(settings.database, pool_pre_ping=True, hide_parameters=True)
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(2730951036)"))
        Model.metadata.create_all(connection)
    return sessionmaker(engine, expire_on_commit=False)


def file_path(settings, digest):
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Неверная контрольная сумма файла")
    return settings.data / "files" / digest[:2] / digest


def store_file(settings, stream, filename, expected_digest=None):
    root = settings.data / "files"
    root.mkdir(mode=0o700, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as buffer:
        temporary = Path(buffer.name)
        try:
            for block in iter(lambda: stream.read(128 * 1024), b""):
                size += len(block)
                if size > MAX_FILE:
                    raise ValueError("Размер файла превышает 20 МБ")
                digest.update(block)
                buffer.write(block)
            if size == 0:
                raise ValueError("Файл пуст")
            actual = digest.hexdigest()
            if expected_digest and actual != expected_digest:
                raise ValueError("Контрольная сумма файла не совпала")
            file = file_path(settings, actual)
            file.parent.mkdir(mode=0o700, exist_ok=True)
            buffer.flush()
            os.fsync(buffer.fileno())
            os.replace(temporary, file)
        finally:
            temporary.unlink(missing_ok=True)
    label = Path(filename.replace("\\", "/")).name.strip()[:255] or "file"
    return Attachment(filename=label, digest=actual, size=size)
