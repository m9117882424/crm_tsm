# Разработка и тестирование · EquipPulse · Рабочий портал

[Все разделы](../README.md)

На временном хранилище сверяйте периоды активности и журнал работ. Отдельно проверяйте миниатюры и синхронизацию контактов с вымышленными данными.

### Проверка в Woodpecker

Для проверки документации запустите из корня чистой копии с Git, Bash и Python 3.10+ команду `woodpecker-cli exec --local --backend-engine local --pipeline-event manual docs/05-development/woodpecker.yml`. При обновлении исходников сверяйте также профильные тесты проекта. Проверка документов не обращается к сервисам.

[Валидатор](../05-development/check_docs.py) · [Конфигурация Woodpecker](../05-development/woodpecker.yml)

## Проверить по исходникам

- [portal/tests/test_work_journal.py](../../portal/tests/test_work_journal.py)
- [portal/tests/test_work_activity.py](../../portal/tests/test_work_activity.py)
