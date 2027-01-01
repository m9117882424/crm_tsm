"""Static CRM checks. No imports of the application, storage or notification clients."""
import ast
import datetime
from pathlib import Path
import re

from freshness import read, require

WATCH = {
    "api": ["portal/app.py", "portal/contact.py", "portal/requirements.txt", "portal/store.py",
            "portal/contact_models.py"],
    "guides": ["portal/templates/*.html", "portal/static/*.js", "portal/app.py",
               "portal/contact.py", "portal/work_journal.py", "portal/config.py", "README.md"],
    "ops": ["portal/jobs.py", "portal/reports.py", "portal/store.py", "portal/telegram.py",
            "portal/config.py", "portal/contact_sync.py", "portal/compose.postgres.yml",
            "docs/08-releases/README.md", "README.md"],
}


def assignment(tree, name):
    values = [s.value for s in tree.body if isinstance(s, ast.Assign)
              and any(getattr(t, "id", "") == name for t in s.targets)]
    require(len(values) == 1, f"check {name}")
    return values[0]


def routes():
    registered = {}
    app = read("portal/app.py")
    require("register_contact(app," in app, "contact routes are not registered")
    for path in sorted(Path("portal").rglob("*.py")):
        if "tests" in path.parts or path.name.startswith("test_"):
            continue
        tree = ast.parse(read(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                require(node.func.attr not in {"include_router", "add_api_route", "add_route"},
                        f"{path}: extend route extraction for {node.func.attr}")
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                if not isinstance(deco, ast.Call) or not isinstance(deco.func, ast.Attribute):
                    continue
                method = deco.func.attr.upper()
                if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS",
                                  "API_ROUTE", "ROUTE", "WEBSOCKET"}:
                    continue
                require(getattr(deco.func.value, "id", "") == "app" and deco.args
                        and method not in {"API_ROUTE", "ROUTE", "WEBSOCKET"},
                        f"{path}:{node.lineno}: unsupported route")
                expr = deco.args[0]
                if isinstance(expr, ast.Name):
                    expr = assignment(tree, expr.id)
                url = ast.literal_eval(expr)
                require(isinstance(url, str) and url.startswith("/") and (method, url) not in registered,
                        f"{path}: duplicate or invalid route {method} {url}")
                registered[method, url] = node.name
    require(registered, "no CRM routes")
    return registered


def api(items):
    doc = read("docs/03-api/README.md").split("<!-- tsm:facts:start -->")[0]
    for url in ["/tasks", "/works", "/reports", "/files"]:
        require(url in doc and ("GET", url) in items, f"03-api: GET {url}")
    for method, path in re.findall(r"`(GET|POST|PUT|PATCH|DELETE) (/[^?\s`]+)", doc):
        require((method, path) in items, f"03-api: unknown {method} {path}")
    rows = ["## Маршруты портала", "",
            "Пути указаны относительно корня приложения. В таблицу входят формы, страницы и webhook. "
            "Просмотр отчёта не требует отправки.", "",
            "| Метод и путь | Обработчик |", "|---|---|"]
    for (method, path), name in sorted(items.items(), key=lambda x: x[0][::-1]):
        rows.append(f"| `{method} {path}` | `{name}` |")
    print("CRM routes", len(items))
    return "\n".join(rows)


def guides(items):
    labels = {}
    for name in ("work_form", "tasks", "reports"):
        html = read(f"portal/templates/{name}.html")
        for attrs, body in re.findall(r"<form\b([^>]*)>(.*?)</form>", html, re.S):
            route = re.search(r"""action="{{ portal_path\(request, '([^']+)'\) }}" """.strip(), attrs)
            if not route and name == "tasks" and "{{ task.id }}/status" in attrs:
                continue
            require(route, f"{name}: unsupported form action")
            method = re.search(r'method="([^"]+)"', attrs)
            key = (method[1].upper() if method else "GET", route[1])
            button = re.findall(r"<button\b[^>]*>([^<]+)</button>", body)
            require(key in items and key not in labels and len(button) == 1 and button[0].strip(),
                    f"{name}: check form {key}")
            labels[key] = button[0].strip()
    for method, path in [("POST", "/works"), ("POST", "/tasks"), ("GET", "/reports"),
                         ("POST", "/reports/send"), ("POST", "/reports/schedule")]:
        require((method, path) in labels, f"missing form {method} {path}")
    works = read("portal/templates/works.html")
    require("Сообщения из чатов" in works and "Открыть сообщение" in works
            and 'include "work_form.html"' in read("portal/templates/message.html")
            and ("GET", "/messages/{record_id}") in items, "check message → work navigation")
    return f"""## Действия в портале

1. В журнале выберите «Сообщения из чатов» и «Открыть сообщение». Проверьте дату, объект, категорию и количество. Нажмите «{labels['POST', '/works']}» и проверьте запись в итогах.
2. Для отдельного поручения заполните название и срок, затем нажмите «{labels['POST', '/tasks']}».
3. Для предпросмотра отчёта выберите дату и нажмите «{labels['GET', '/reports']}». Кнопка «{labels['POST', '/reports/send']}» ставит отчёт в очередь выбранного чата. Отправка доступна при настроенном боте и получателях.
4. Для регулярной доставки задайте время и чат, включите автоматическую отправку и нажмите «{labels['POST', '/reports/schedule']}»."""


def ops():
    reports = ast.parse(read("portal/reports.py"))
    jobs = ast.parse(read("portal/jobs.py"))
    zone = assignment(reports, "TZ")
    default = assignment(reports, "DEFAULT_SEND_AT")
    require(isinstance(zone, ast.Call) and getattr(zone.func, "id", "") == "ZoneInfo"
            and isinstance(default, ast.Call) and getattr(default.func, "id", "") == "time"
            and len(zone.args) == 1 and len(default.args) == 2 and not default.keywords,
            "reports.py: check timezone and default time")
    tz = ast.literal_eval(zone.args[0])
    clock = datetime.time(*map(ast.literal_eval, default.args)).strftime("%H:%M")
    require(tz == "Europe/Istanbul" and f"предлагает {clock} по Стамбулу" in read("README.md"),
            "README.md: verify DEFAULT_SEND_AT and TZ")
    commands = sorted(ast.literal_eval(c.args[0]) for c in ast.walk(jobs)
                      if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "add_parser")
    require("report-worker" in commands and "python -m portal.jobs report-worker" in read("README.md"),
            "jobs.py: review report-worker command")
    return (f"## Проверка расписания\n\nЧасовой пояс — `{tz}`. Без сохранённого расписания форма "
            f"предлагает {clock}. Фактическое время проверьте в сохранённом расписании. "
            "Обработчик `python -m portal.jobs report-worker` ставит в очередь отчёт за предыдущий "
            "календарный день. Перед повтором сверьте дату и чат в истории доставки.\n\n"
            "Подкоманды `python -m portal.jobs` для оператора — " + ", ".join(f"`{c}`" for c in commands) + ".")


def facts():
    items = routes()
    return {"api": api(items), "guides": guides(items), "ops": ops()}
