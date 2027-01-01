# API и интеграции · EquipPulse · Рабочий портал

[Все разделы](../README.md)

Для просмотра используются /tasks, /works, /reports и /files. Отправка и планирование отчёта выполняются отдельными POST. При тестировании просмотра не вызывайте отправку.

## Проверить по исходникам

- [portal/app.py](../../portal/app.py)

<!-- tsm:facts:start -->
## Маршруты портала

Пути указаны относительно корня приложения. В таблицу входят формы, страницы и webhook. Просмотр отчёта не требует отправки.

| Метод и путь | Обработчик |
|---|---|
| `GET /` | `home` |
| `GET /contact-center` | `contact_page` |
| `POST /contact-center/appeal` | `add_appeal` |
| `GET /contact-center/calls` | `contact_calls` |
| `POST /contact-center/link` | `link_call` |
| `POST /contact-center/person` | `edit_person` |
| `POST /contact-center/webhook` | `contact_webhook` |
| `GET /files` | `files_page` |
| `POST /files` | `upload` |
| `GET /files/{file_id}` | `download` |
| `GET /files/{file_id}/thumbnail` | `file_thumbnail` |
| `GET /messages/{record_id}` | `message_page` |
| `GET /reports` | `report_page` |
| `POST /reports/schedule` | `report_schedule` |
| `POST /reports/send` | `send_report` |
| `GET /tasks` | `tasks_page` |
| `POST /tasks` | `new_task` |
| `POST /tasks/{task_id}/status` | `task_status` |
| `GET /works` | `works_page` |
| `POST /works` | `new_work` |
<!-- tsm:facts:end -->
