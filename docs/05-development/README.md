# Разработка и тестирование · EquipPulse · Рабочий портал

[Все разделы](../README.md)

На временном хранилище сверяйте периоды активности и журнал работ. Отдельно проверяйте миниатюры и синхронизацию контактов с вымышленными данными.

### Проверка в Woodpecker

Шаг `documentation` в [основном workflow](../../.woodpecker/checks.yaml) запускается на чистой копии до установки зависимостей. [Структурная проверка](check_docs.py) с `--checkout` обходит файлы рабочего каталога без Git. Локально используйте проверку по индексу Git и добавьте в него новые документы. Для ручного прогона в среде с Git, Bash и Python 3.10+ сохранён [локальный workflow](woodpecker.yml).

```bash
python3 -B docs/05-development/check_docs.py
python3 -B docs/05-development/freshness.py
python3 -B docs/05-development/test_freshness.py -v
git diff --check
woodpecker-cli exec --local --backend-engine local --pipeline-event manual docs/05-development/woodpecker.yml
```

[Общее ядро](freshness.py) проверяет три раздела. [Профиль проекта](project_docs.py) задаёт источники и извлекает факты. Если изменились маршруты, подписи или правила, сверьте реализацию и текст, исправьте примеры и выполните `python3 -B docs/05-development/freshness.py --render`. Команда обновляет только блоки между метками tsm:facts. При ошибке в исходном тексте или профиле сначала устраните её. Просмотрите весь diff, включая права, исключения и побочные действия.

Обычный запуск покажет затронутые области и файлы. Для каждой области после содержательной проверки выполните команду ниже, подставив `api`, `guides` или `ops` и своё обоснование. Если текст остался верным, объясните почему. Повторите обычную проверку без параметров после всех сверок.

```bash
python3 -B docs/05-development/freshness.py --review "$area" --note "$reason"
```

[Запись сверки](freshness.lock.json) хранит отпечатки источников и текстов по областям. Включайте её и документы в тот же PR. CI ничего не подтверждает. Рецензент проверяет обоснования, новые источники, профиль, тесты и правки workflow. Отпечаток фиксирует состояние файлов, качество пояснений оценивает человек.

## Проверить по исходникам

- [portal/tests/test_work_journal.py](../../portal/tests/test_work_journal.py)
- [portal/tests/test_work_activity.py](../../portal/tests/test_work_activity.py)
