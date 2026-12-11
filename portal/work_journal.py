import re
from dataclasses import dataclass, field
from datetime import date
from math import ceil

from sqlalchemy import case, func, or_, select

from portal.store import Attachment, Message, Work
from portal.work_activity import INSTALLATIONS, SERVICE

DAYS_PER_PAGE = 7
KINDS = {"installation": ("Монтаж", INSTALLATIONS), "service": ("Сервис", SERVICE)}
WEEKDAYS = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")


@dataclass
class WorkEntry:
    object_key: str
    message_id: int | None
    channel: str | None
    categories: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def escape_like(query):
    return query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def contains(column, query):
    return column.ilike(f"%{escape_like(query)}%", escape="\\")


def day_heading(day):
    return f"{WEEKDAYS[day.weekday()]} · {day:%d.%m.%Y}"


def page_of_days(days, page):
    total_pages = max(1, ceil(len(days) / DAYS_PER_PAGE))
    page = min(page, total_pages)
    offset = (page - 1) * DAYS_PER_PAGE
    return days[offset:offset + DAYS_PER_PAGE], page, total_pages


def work_groups(db, start, end, source, kind, category, query, page):
    conditions = [Work.day.between(start, end)]
    if source == "manual":
        conditions.append(Work.message_id.is_(None))
    elif source:
        conditions.append(Message.channel == source)
    if kind in KINDS:
        conditions.append(Work.category.in_(KINDS[kind][1]))
    if category:
        conditions.append(Work.category == category)
    if query:
        matches = [contains(Work.object_key, query), contains(Work.notes, query), contains(Message.body, query)]
        compact = re.sub(r"[\s.-]", "", query)
        if compact.isalnum() and any(character.isdigit() for character in compact):
            matches.append(contains(func.regexp_replace(Work.object_key, "[^[:alnum:]]", "", "g"), compact))
        conditions.append(or_(*matches))

    daily = db.execute(select(Work.day, Work.category, func.sum(Work.quantity)).select_from(Work)
                       .outerjoin(Message, Message.id == Work.message_id).where(*conditions)
                       .group_by(Work.day, Work.category).order_by(Work.day, Work.category)).all()
    totals = {}
    for _, key, quantity in daily:
        totals[key] = totals.get(key, 0) + quantity
    days, page, total_pages = page_of_days(sorted({row.day for row in daily}, reverse=True), page)
    groups = {day: {} for day in days}
    if days:
        rows = db.execute(select(Work, Message.channel).outerjoin(Message, Message.id == Work.message_id)
                          .where(*conditions, Work.day.in_(days)).order_by(Work.day.desc(), Work.id.desc())).all()
        for work, channel in rows:
            key = (work.object_key, work.message_id, work.occurrence)
            entry = groups[work.day].setdefault(key, WorkEntry(work.object_key, work.message_id, channel))
            entry.categories[work.category] = entry.categories.get(work.category, 0) + work.quantity
            if work.notes.strip() and work.notes not in entry.notes:
                entry.notes.append(work.notes)
    return {day: list(entries.values()) for day, entries in groups.items()}, daily, totals, page, total_pages


def message_groups(db, start, end, source, query, page):
    has_photo = select(Attachment.id).where(Attachment.message_id == Message.id).exists()
    has_caption = func.trim(Message.body) != ""
    conditions = [Message.day.between(start, end), or_(has_caption, has_photo, Message.media_error.is_not(None))]
    if source:
        conditions.append(Message.channel == source)
    if query:
        conditions.append(or_(contains(Message.body, query), contains(Message.author, query)))

    album_or_message = func.coalesce(func.nullif(Message.album, ""), func.concat("message:", Message.id))
    ranked = select(Message.id, Message.day, func.row_number().over(
        partition_by=(Message.channel, album_or_message),
        order_by=(case((has_caption, 0), else_=1), Message.id),
    ).label("position")).where(*conditions).subquery()
    days = db.scalars(select(ranked.c.day).where(ranked.c.position == 1)
                      .distinct().order_by(ranked.c.day.desc())).all()
    days, page, total_pages = page_of_days(days, page)
    groups = {day: [] for day in days}
    if days:
        result = db.scalars(select(Message).join(ranked, ranked.c.id == Message.id)
                            .where(ranked.c.position == 1, ranked.c.day.in_(days))
                            .order_by(Message.day.desc(), Message.id.desc())).all()
        for row in result:
            groups[row.day].append(row)
    return groups, page, total_pages
