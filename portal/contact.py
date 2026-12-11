import json
import re
import secrets
from datetime import datetime, timezone
from urllib.parse import urlencode

from fastapi import Depends, Form, HTTPException, Request
from sqlalchemy import case, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from portal.contact_models import Appeal, Call, CallEvent, Employee, utc_stamp
from portal.reports import TZ

WEBHOOK = "/contact-center/webhook"


def normalize_phone(value):
    digits = re.sub(r"[^0-9]", "", value)
    if len(digits) == 10 and digits.startswith("5"):
        digits = "90" + digits
    elif len(digits) == 11 and digits.startswith("05"):
        digits = "9" + digits
    return "+" + digits if 10 <= len(digits) <= 15 else ""


def display_time(value):
    try:
        if isinstance(value, str) and value.endswith("Z"):
            value = value[:-1] + "+00:00"
        timestamp = datetime.fromisoformat(value)
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return timestamp.astimezone(TZ).strftime("%d.%m.%Y %H:%M")
    except (TypeError, ValueError):
        return value or ""


def find_employee(db, pass_id):
    employee = db.get(Employee, pass_id)
    if employee is None:
        raise HTTPException(404, "Карточка сотрудника не найдена")
    return employee


def latest_calls(db):
    return db.execute(select(Call, Employee.surname).outerjoin(Employee)
                      .order_by(Call.updated_at.desc(), Call.id.desc()).limit(25)).all()


def record_event(db, payload):
    event = payload.get("event")
    if event in ("test", "webhook_test", "test_event"):
        return {"ok": True}
    event_id, call_id = payload.get("event_id"), payload.get("call_id")
    if event not in ("call_started", "call_finished") or not all(
        isinstance(value, str) and 0 < len(value) <= 128 for value in (event_id, call_id)
    ):
        raise HTTPException(400, "Некорректное событие звонка")
    if payload.get("direction") != "incoming":
        return {"ok": True}
    accepted = db.scalar(insert(CallEvent).values(event_id=event_id)
                         .on_conflict_do_nothing().returning(CallEvent.event_id))
    if accepted is None:
        return {"ok": True, "duplicate": True}
    number = normalize_phone(str(payload.get("number") or ""))
    pass_id = db.scalar(select(Employee.pass_id).where(Employee.phone == number)) if number else None
    statement = insert(Call).values(id=call_id, number=number, pass_id=pass_id, event=event,
                                    result=str(payload.get("result") or "")[:80],
                                    ts=str(payload.get("timestamp") or utc_stamp())[:80], updated_at=utc_stamp())
    old = Call.__table__.c
    db.execute(statement.on_conflict_do_update(index_elements=[old.id], set_={
        "number": func.coalesce(func.nullif(statement.excluded.number, ""), old.number),
        "pass_id": func.coalesce(old.pass_id, statement.excluded.pass_id),
        "event": case((old.event == "call_finished", old.event), else_=statement.excluded.event),
        "result": func.coalesce(func.nullif(statement.excluded.result, ""), old.result),
        "updated_at": statement.excluded.updated_at,
    }))
    return {"ok": True}


def register_contact(app, settings, sessions, render, protect, redirect):
    def card_url(pass_id, call_id="", notice=""):
        return "/contact-center?" + urlencode({"person": pass_id, "call": call_id, "notice": notice})

    @app.get("/contact-center")
    def contact_page(request: Request, q: str = "", person: str = "", call: str = "", notice: str = ""):
        q = q.strip()[:100]
        with sessions() as db:
            active_call = db.get(Call, call) if call else None
            pass_id = person or (active_call.pass_id if active_call else None)
            employee = find_employee(db, pass_id) if pass_id else None
            results = []
            if len(q) >= 2:
                escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                fields = (Employee.pass_id, Employee.phone, Employee.surname)
                matches = [field.ilike(f"%{escaped}%", escape="\\") for field in fields]
                number = normalize_phone(q)
                if number:
                    matches.append(Employee.phone == number)
                results = db.scalars(select(Employee).where(or_(*matches))
                                     .order_by(Employee.surname, Employee.pass_id).limit(40)).all()
            appeals = db.scalars(select(Appeal).where(Appeal.pass_id == pass_id)
                                 .order_by(Appeal.created_at.desc(), Appeal.id.desc()).limit(100)).all() if employee else []
            history = db.scalars(select(Call).where(Call.pass_id == pass_id)
                                 .order_by(Call.updated_at.desc()).limit(100)).all() if employee else []
            calls = latest_calls(db)
        return render(request, "contact.html", q=q, employee=employee, calls=calls, active_call=active_call,
                      results=results, appeals=appeals, history=history, display_time=display_time,
                      card_url=card_url, notice={"saved": "Карточка обновлена", "appeal": "Обращение добавлено",
                                                 "linked": "Звонок привязан"}.get(notice))

    @app.get("/contact-center/calls")
    def contact_calls():
        with sessions() as db:
            return [{"id": call.id, "label": surname or call.number or "Номер скрыт",
                     "time": display_time(call.ts), "status": call.result or (
                         "Входящий" if call.event == "call_started" else "Завершён"
                     ), "incoming": call.event == "call_started",
                     "linked": bool(call.pass_id)}
                    for call, surname in latest_calls(db)]

    @app.post("/contact-center/person", dependencies=[Depends(protect)])
    def edit_person(request: Request, pass_id: str = Form(..., max_length=80),
                    number: str = Form("", max_length=80), surname: str = Form(..., max_length=150),
                    department: str = Form("", max_length=250),
                    call_id: str = Form("", max_length=128)):
        phone = normalize_phone(number)
        if number.strip() and not phone:
            raise HTTPException(422, "Укажите действительный номер телефона")
        if not surname.strip():
            raise HTTPException(422, "Укажите фамилию")
        try:
            with sessions.begin() as db:
                employee = find_employee(db, pass_id)
                employee.phone = phone
                employee.surname = surname.strip()
                employee.department = department.strip()
        except IntegrityError:
            raise HTTPException(409, "Номер уже закреплён за другой карточкой") from None
        return redirect(request, card_url(pass_id, call_id, "saved"))

    @app.post("/contact-center/appeal", dependencies=[Depends(protect)])
    def add_appeal(request: Request, pass_id: str = Form(..., max_length=80),
                   body: str = Form(..., max_length=3000), call_id: str = Form("", max_length=128)):
        if not body.strip():
            raise HTTPException(422, "Введите текст обращения")
        with sessions.begin() as db:
            find_employee(db, pass_id)
            db.add(Appeal(pass_id=pass_id, body=body.strip(), author=settings.username))
        return redirect(request, card_url(pass_id, call_id, "appeal"))

    @app.post("/contact-center/link", dependencies=[Depends(protect)])
    def link_call(request: Request, pass_id: str = Form(..., max_length=80),
                  call_id: str = Form(..., max_length=128)):
        try:
            with sessions.begin() as db:
                employee = find_employee(db, pass_id)
                call = db.get(Call, call_id, with_for_update=True)
                if call is None:
                    raise HTTPException(404, "Звонок не найден")
                if not call.number:
                    raise HTTPException(422, "У звонка скрытый номер")
                employee.phone = call.number
                call.pass_id = pass_id
        except IntegrityError:
            raise HTTPException(409, "Номер уже закреплён за другой карточкой") from None
        return redirect(request, card_url(pass_id, call_id, "linked"))

    @app.post(WEBHOOK)
    async def contact_webhook(request: Request):
        token = settings.contact_webhook_token
        header = request.headers.get("authorization", "")
        if not token or not secrets.compare_digest(header.encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "Webhook недоступен")
        content = bytearray()
        async for chunk in request.stream():
            content.extend(chunk)
            if len(content) > 65536:
                raise HTTPException(413, "Событие слишком велико")
        try:
            payload = json.loads(content)
        except (ValueError, UnicodeError):
            raise HTTPException(400, "Некорректный JSON") from None
        if not isinstance(payload, dict):
            raise HTTPException(400, "Ожидалось событие")
        def store_event():
            with sessions.begin() as db:
                return record_event(db, payload)
        return await run_in_threadpool(store_event)
