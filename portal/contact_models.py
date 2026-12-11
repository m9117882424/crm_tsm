from sqlalchemy import ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from portal.store import Model, utcnow


def utc_stamp():
    return utcnow().strftime("%Y-%m-%d %H:%M:%S")


class Employee(Model):
    __tablename__ = "contact_employees"
    __table_args__ = (Index("contact_unique_phone", "phone", unique=True, postgresql_where=text("phone <> ''")),)
    pass_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    surname: Mapped[str] = mapped_column(Text, default="")
    department: Mapped[str] = mapped_column(Text, default="")
    phone: Mapped[str] = mapped_column(Text, default="")


class Call(Model):
    __tablename__ = "contact_calls"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    number: Mapped[str] = mapped_column(Text, default="")
    pass_id: Mapped[str | None] = mapped_column(ForeignKey("contact_employees.pass_id"), index=True)
    event: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text, default="")
    ts: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(Text, default=utc_stamp, index=True)


class Appeal(Model):
    __tablename__ = "contact_appeals"
    id: Mapped[int] = mapped_column(primary_key=True)
    legacy_id: Mapped[int | None] = mapped_column(unique=True)
    pass_id: Mapped[str] = mapped_column(ForeignKey("contact_employees.pass_id"), index=True)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text, default=utc_stamp)
    author: Mapped[str] = mapped_column(Text, default="")


class CallEvent(Model):
    __tablename__ = "contact_events"
    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    received_at: Mapped[str] = mapped_column(Text, default=utc_stamp)
