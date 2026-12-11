from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from portal.config import CATEGORIES
from portal.store import ReportDelivery, ReportSchedule, Work
from portal.telegram import send_message

TZ = ZoneInfo("Europe/Istanbul")
DEFAULT_SEND_AT = time(6, 15)
SCHEDULE_ID = 1


def local_now():
    return datetime.now(TZ)


def report_body(db, day):
    totals = dict(db.execute(select(Work.category, func.sum(Work.quantity)).where(
        Work.day == day
    ).group_by(Work.category)).all())
    lines = [f"Итоги работ отдела за {day:%d.%m.%Y}"]
    if totals:
        lines.extend(f"• {title} — {totals[key]}" for key, title in CATEGORIES.items() if key in totals)
    else:
        lines.append("За эту дату в портале нет подтверждённых работ.")
    return "\n".join(lines)


def queue_report(db, day, destination, chat_id, trigger):
    current = select(ReportDelivery).where(ReportDelivery.day == day, ReportDelivery.chat_id == chat_id)
    values = dict(day=day, destination=destination, chat_id=chat_id,
                  body=report_body(db, day), trigger=trigger, state="pending")
    statement = insert(ReportDelivery).values(**values).on_conflict_do_nothing(
        index_elements=[ReportDelivery.day, ReportDelivery.chat_id],
    ).returning(ReportDelivery.id)
    report_id = db.scalar(statement)
    if report_id is not None:
        return report_id
    report = db.scalar(current)
    if trigger == "manual" and report.state in {"rejected", "disabled"}:
        # These states establish that the previous attempt did not deliver a message.
        db.execute(update(ReportDelivery).where(
            ReportDelivery.id == report.id, ReportDelivery.state.in_({"rejected", "disabled"}),
        ).values(state="pending", destination=destination, body=values["body"], trigger=trigger))
    return report.id


def save_schedule(db, destination, chat_id, send_at, enabled, now):
    current = db.get(ReportSchedule, SCHEDULE_ID, with_for_update=True)
    if current and (current.destination, current.chat_id, current.send_at, current.enabled) == (
        destination, chat_id, send_at, enabled,
    ):
        return
    start_on = now.date()
    if now.time() >= send_at:
        start_on += timedelta(days=1)
    values = dict(destination=destination, chat_id=chat_id, send_at=send_at,
                  start_on=start_on, enabled=enabled)
    db.execute(insert(ReportSchedule).values(id=SCHEDULE_ID, **values).on_conflict_do_update(
        index_elements=[ReportSchedule.id], set_=values,
    ))


def queue_scheduled_report(sessions, settings, now):
    if not settings.telegram_token:
        return
    with sessions.begin() as db:
        schedule = db.get(ReportSchedule, SCHEDULE_ID, with_for_update=True)
        if not schedule or not schedule.enabled or now.date() < schedule.start_on:
            return
        if now.time() < schedule.send_at:
            return
        if str(settings.destinations.get(schedule.destination)) != schedule.chat_id:
            return
        day = now.date() - timedelta(days=1)
        existing = db.scalar(select(ReportDelivery.id).where(
            ReportDelivery.day == day, ReportDelivery.chat_id == schedule.chat_id,
        ))
        if existing is None:
            queue_report(db, day, schedule.destination, schedule.chat_id, "scheduled")


def dispatch_report(sessions, settings, client):
    if not settings.telegram_token:
        return None
    with sessions.begin() as db:
        report = db.scalar(select(ReportDelivery).where(ReportDelivery.state == "pending")
                           .order_by(ReportDelivery.id).limit(1).with_for_update(skip_locked=True))
        if report is None:
            return None
        report.state = "sending"
    state, remote_id = send_message(settings, client, report.destination, report.chat_id, report.body)
    with sessions.begin() as db:
        db.execute(update(ReportDelivery).where(ReportDelivery.id == report.id)
                   .values(state=state, remote_id=remote_id))
    return state
