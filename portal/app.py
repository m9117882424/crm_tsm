import hashlib
import secrets
from datetime import date, time, timedelta
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from portal.config import CATEGORIES, MODULES, Settings
from portal.contact import WEBHOOK, register_contact
from portal.reports import DEFAULT_SEND_AT, SCHEDULE_ID, local_now, queue_report, report_body, save_schedule
from portal.store import (
    Attachment, Delivery, Message, ReportDelivery, ReportSchedule, Task, Work, connect, file_path, store_file,
)

from portal.thumbnails import is_photo, message_previews, thumbnail
from portal.work_activity import activity_chart
from portal.work_journal import KINDS, day_heading, message_groups, work_groups

HERE = Path(__file__).resolve().parent
STATUS = {"open": "Открыта", "in_progress": "В работе", "done": "Выполнена"}
DELIVERY = {
    "pending": "В очереди", "sending": "Отправляется / требуется сверка",
    "delivered": "Отправлена", "disabled": "Получатель отключён",
    "rejected": "Telegram отклонил", "uncertain": "Доставка не подтверждена",
}


def today():
    return local_now().date()


def create_app(settings=None):
    settings = settings or Settings.from_env()
    if not (settings.password or settings.password_hash):
        raise ValueError("Укажите PORTAL_PASSWORD")
    sessions = connect(settings)
    csrf_token = secrets.token_urlsafe(32)
    basic = HTTPBasic(auto_error=False)
    templates = Jinja2Templates(directory=HERE / "templates")

    def local_path(request: Request):
        return request.url.path.removeprefix(request.scope.get("root_path", ""))

    def portal_path(request: Request, path: str):
        return request.scope.get("root_path", "").rstrip("/") + path

    def redirect(request: Request, path: str):
        return RedirectResponse(portal_path(request, path), 303)

    templates.env.globals.update(portal_path=portal_path, local_path=local_path, is_photo=is_photo)

    def authenticate(request: Request, credentials: HTTPBasicCredentials | None = Depends(basic)):
        if request.method == "POST" and local_path(request) == WEBHOOK:
            return
        if credentials:
            user_ok = secrets.compare_digest(credentials.username.encode(), settings.username.encode())
            password = credentials.password.encode()
            if settings.password_hash:
                method, iterations, salt, digest = settings.password_hash.split("$", 3)
                computed = hashlib.pbkdf2_hmac("sha256", password, bytes.fromhex(salt), int(iterations)).hex()
                password_ok = method == "pbkdf2-sha256" and secrets.compare_digest(computed, digest)
            else:
                password_ok = secrets.compare_digest(password, settings.password.encode())
            if user_ok and password_ok:
                return
        raise HTTPException(401, "Требуется вход", headers={"WWW-Authenticate": "Basic"})

    def protect(csrf: str = Form(..., max_length=128)):
        if not secrets.compare_digest(csrf.encode(), csrf_token.encode()):
            raise HTTPException(403, "Откройте страницу заново перед отправкой формы")

    def render(request, template, **context):
        return templates.TemplateResponse(
            request=request, name=template,
            context={"csrf": csrf_token, "categories": CATEGORIES, "status_labels": STATUS,
                     "delivery_labels": DELIVERY, "channel_labels": settings.channel_labels, **context},
        )

    app = FastAPI(title="EquipPulse · Портал", docs_url=None, redoc_url=None, openapi_url=None,
                  dependencies=[Depends(authenticate)])
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    @app.middleware("http")
    async def response_headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(HTTPException)
    async def show_error(request, exc):
        page = templates.TemplateResponse(request=request, name="error.html",
                                          context={"detail": exc.detail}, status_code=exc.status_code,
                                          headers=exc.headers)
        return page

    @app.get("/")
    def home(request: Request):
        with sessions() as db:
            open_tasks = db.scalar(select(func.count(Task.id)).where(Task.status != "done"))
            recent_work = db.scalar(select(func.count(Work.id)).where(Work.day == today()))
            files = db.scalar(select(func.count(Attachment.id)))
        return render(request, "home.html", modules=MODULES, links=settings.links,
                      open_tasks=open_tasks, recent_work=recent_work, files=files)

    @app.get("/tasks")
    def tasks_page(request: Request):
        with sessions() as db:
            tasks = db.execute(select(Task, Delivery).outerjoin(Delivery)
                               .order_by(Task.created.desc(), Task.id.desc()).limit(100)).all()
            files = db.execute(select(Attachment.id, Attachment.filename, Attachment.task_id)
                               .where(Attachment.task_id.in_([task.id for task, _ in tasks]))).all()
        return render(request, "tasks.html", tasks=tasks, files=files, destinations=settings.destinations,
                      can_deliver=bool(settings.destinations and settings.telegram_token))

    @app.post("/tasks", dependencies=[Depends(protect)])
    def new_task(request: Request, title: str = Form(..., max_length=180), details: str = Form("", max_length=3500),
                 due: str = Form("", max_length=10), destination: str = Form("", max_length=150)):
        if not title.strip():
            raise HTTPException(422, "Введите название задачи")
        if destination and (destination not in settings.destinations or not settings.telegram_token):
            raise HTTPException(422, "Получатель недоступен")
        try:
            deadline = date.fromisoformat(due) if due else None
        except ValueError:
            raise HTTPException(422, "Укажите корректный срок") from None
        with sessions.begin() as db:
            task = Task(title=title.strip(), details=details.strip(), due=deadline)
            db.add(task)
            db.flush()
            if destination:
                db.add(Delivery(task_id=task.id, destination=destination,
                                chat_id=str(settings.destinations[destination])))
        return redirect(request, f"/tasks#task-{task.id}")

    @app.post("/tasks/{task_id}/status", dependencies=[Depends(protect)])
    def task_status(request: Request, task_id: int, status: str = Form(...)):
        if status not in STATUS:
            raise HTTPException(422, "Неизвестный статус")
        with sessions.begin() as db:
            task = db.get(Task, task_id)
            if not task:
                raise HTTPException(404, "Задача не найдена")
            task.status = status
        return redirect(request, f"/tasks#task-{task_id}")

    @app.get("/works")
    def works_page(request: Request, start: date | None = None, end: date | None = None,
                   view: Literal["work", "messages"] = "work",
                   source: str = Query("", max_length=60),
                   kind: Literal["", "installation", "service"] = "",
                   category: str = Query("", max_length=40), q: str = Query("", max_length=120),
                   page: int = Query(1, ge=1)):
        current = today()
        end = end or current
        start = start or date.fromordinal(max(1, end.toordinal() - 6))
        if end < start:
            raise HTTPException(422, "Конец периода должен быть позже начала")
        if category and category not in CATEGORIES:
            raise HTTPException(422, "Неизвестная категория работ")
        q = q.strip()
        if view == "messages" and source == "manual":
            source = ""
        options = dict(start=start, end=end, view=view, source=source, kind=kind, category=category, q=q)

        def journal_url(**changes):
            params = options | changes
            if params["view"] == "messages":
                params.update(kind="", category="")
                if params["source"] == "manual":
                    params["source"] = ""
            return portal_path(request, "/works?" + urlencode({key: val for key, val in params.items() if val}))

        with sessions() as db:
            channels = db.scalars(select(Message.channel).distinct().order_by(Message.channel)).all()
            choices = {key: settings.channel_labels.get(key, "Telegram") for key in channels}
            if view == "messages":
                groups, page, total_pages = message_groups(db, start, end, source, q, page)
                ids = {entry.id for entries in groups.values() for entry in entries}
                chart = None
                totals = {}
            else:
                groups, daily, totals, page, total_pages = work_groups(db, start, end, source, kind, category, q, page)
                ids = {entry.message_id for entries in groups.values() for entry in entries if entry.message_id}
                chart = activity_chart(start, end, daily)
            previews = message_previews(db, ids)
        return render(request, "works.html", groups=groups, choices=choices, kinds=KINDS,
                      current=current, work_form_day=min(end, current), journal_url=journal_url,
                      page=page, total_pages=total_pages, day_heading=day_heading, chart=chart,
                      totals=totals, previews=previews, **options)

    @app.get("/reports")
    def report_page(request: Request, day: date | None = None):
        current = today()
        day = day or current - timedelta(days=1)
        if day > current:
            raise HTTPException(422, "Выберите текущую или прошедшую дату")
        with sessions() as db:
            schedule = db.get(ReportSchedule, SCHEDULE_ID)
            history = db.scalars(select(ReportDelivery)
                                 .order_by(ReportDelivery.id.desc()).limit(20)).all()
            body = report_body(db, day)
        return render(request, "reports.html", day=day, current=current, schedule=schedule,
                      send_at=schedule.send_at if schedule else DEFAULT_SEND_AT, body=body, history=history,
                      destinations=settings.destinations,
                      can_deliver=bool(settings.destinations and settings.telegram_token))

    @app.post("/reports/send", dependencies=[Depends(protect)])
    def send_report(request: Request, day: date = Form(...), destination: str = Form(..., max_length=150)):
        if day > today():
            raise HTTPException(422, "Выберите текущую или прошедшую дату")
        if not settings.telegram_token or destination not in settings.destinations:
            raise HTTPException(422, "Получатель недоступен")
        with sessions.begin() as db:
            queue_report(db, day, destination, str(settings.destinations[destination]), "manual")
        return redirect(request, f"/reports?day={day.isoformat()}#report-history")

    @app.post("/reports/schedule", dependencies=[Depends(protect)])
    def report_schedule(request: Request, send_at: time = Form(...), destination: str = Form("", max_length=150),
                        enabled: bool = Form(False)):
        if send_at.tzinfo or send_at.second or send_at.microsecond:
            raise HTTPException(422, "Укажите время в формате ЧЧ:ММ по Стамбулу")
        with sessions.begin() as db:
            if settings.telegram_token and destination in settings.destinations:
                save_schedule(db, destination, str(settings.destinations[destination]),
                              send_at, enabled, local_now())
            elif enabled:
                raise HTTPException(422, "Для расписания нужен доступный получатель")
            else:
                schedule = db.get(ReportSchedule, SCHEDULE_ID, with_for_update=True)
                if schedule:
                    schedule.enabled = False
        return redirect(request, "/reports#report-schedule")

    @app.get("/messages/{record_id}")
    def message_page(request: Request, record_id: int):
        with sessions() as db:
            record = db.get(Message, record_id)
            if not record:
                raise HTTPException(404, "Сообщение не найдено")
            sources = [record]
            if record.album:
                sources = db.scalars(select(Message).where(Message.album == record.album,
                                                           Message.channel == record.channel).order_by(Message.id)).all()
            source_ids = [source.id for source in sources]
            files = db.scalars(select(Attachment).where(Attachment.message_id.in_(source_ids))).all()
            related = db.scalars(select(Work).where(Work.message_id.in_(source_ids))).all()
        return render(request, "message.html", record=record, sources=sources,
                      files=list({attachment.digest: attachment for attachment in files}.values()), related=related)

    @app.post("/works", dependencies=[Depends(protect)])
    def new_work(request: Request, day: date = Form(...), object_key: str = Form(..., max_length=120),
                 category: str = Form(...), quantity: int = Form(1, ge=1, le=100),
                 occurrence: int = Form(1, ge=1, le=100), notes: str = Form("", max_length=2500),
                 message_id: str = Form("", max_length=20)):
        normalized_key = " ".join(object_key.upper().split())
        if category not in CATEGORIES or not normalized_key or day > today():
            raise HTTPException(422, "Проверьте дату, объект и категорию работы")
        if message_id and not message_id.isdecimal():
            raise HTTPException(422, "Некорректный номер сообщения")
        source_id = int(message_id) if message_id else None
        try:
            with sessions.begin() as db:
                if source_id is not None:
                    message = db.get(Message, source_id)
                    if not message or not message.body.strip():
                        raise HTTPException(422, "Выберите сообщение с описанием работы")
                    if message.album:
                        source_id = db.scalar(select(func.min(Message.id)).where(
                            Message.channel == message.channel, Message.album == message.album,
                            func.trim(Message.body) != "",
                        ))
                db.add(Work(day=day, object_key=normalized_key, category=category, quantity=quantity,
                            occurrence=occurrence, notes=notes.strip(), message_id=source_id))
        except IntegrityError:
            raise HTTPException(409, "Такая работа уже внесена. Для отдельного повторного выезда измените номер работы за день.") from None
        destination = f"/messages/{source_id}" if source_id else f"/works?start={day}&end={day}"
        return redirect(request, destination)

    @app.get("/files")
    def files_page(request: Request):
        with sessions() as db:
            files = db.scalars(select(Attachment).order_by(Attachment.created.desc(), Attachment.id.desc())
                               .limit(100)).all()
        return render(request, "files.html", files=files)

    @app.post("/files", dependencies=[Depends(protect)])
    def upload(request: Request, file: UploadFile = File(...), task_id: str = Form("", max_length=12)):
        if task_id and not task_id.isdecimal():
            raise HTTPException(422, "Некорректный номер задачи")
        with sessions.begin() as db:
            task = db.get(Task, int(task_id)) if task_id else None
            if task_id and not task:
                raise HTTPException(404, "Задача не найдена")
            try:
                attachment = store_file(settings, file.file, file.filename or "file")
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            if task:
                attachment.task_id = task.id
            db.add(attachment)
        return redirect(request, f"/tasks#task-{task.id}" if task else "/files")

    @app.get("/files/{file_id}")
    def download(file_id: int):
        with sessions() as db:
            item = db.get(Attachment, file_id)
        if not item or not (path := file_path(settings, item.digest)).is_file():
            raise HTTPException(404, "Файл не найден")
        return FileResponse(path, media_type="application/octet-stream", filename=item.filename)

    @app.get("/files/{file_id}/thumbnail")
    def file_thumbnail(file_id: int):
        with sessions() as db:
            item = db.get(Attachment, file_id)
        preview = thumbnail(settings, item) if item else None
        if preview is None:
            raise HTTPException(404, "У этого файла нет превью")
        return FileResponse(preview, media_type="image/jpeg")

    register_contact(app, settings, sessions, render, protect, redirect)
    return app
