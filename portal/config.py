import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

MODULES = (
    ("Топливо", "FL", (
        ("fuel", "Аналитика топлива", "Заправки, выдачи и расход по технике"),
        ("limits", "Топливные лимиты", "Просмотр и изменение лимитов"),
        ("cards", "Топливные карты", "Статусы, блокировка и разблокировка"),
    )),
    ("Транспорт и техника", "TR", (
        ("bus_analytics", "Аналитика автобусов", "Посадка, СКУД и разнарядка"),
        ("bus_booking", "Бронирование автобусов", "Рейсы, брони и управление"),
        ("bus_live", "Автобусы на карте", "Положение автобусов и рейсы"),
        ("dst", "ДСТ", "Дорожно-строительная техника и показатели работы"),
        ("arvento", "Эффективность Arvento", "Отчёты по работе и пробегу техники"),
        ("taxi", "Корпоративное такси", "Рабочее место диспетчера"),
        ("wialon", "Wialon", "Мониторинг парка и телеметрия"),
        ("bi", "BI-отчёты", "Сводные панели и аналитика"),
    )),
)
CATEGORIES = {
    "tanker": "Сервис АТЗ",
    "chip_install": "Установка чипа",
    "chip_service": "Сервис чипа",
    "gps_install": "Монтаж Teltonika",
    "gps_service": "Сервис Teltonika",
    "arvento": "Сервис Arvento",
    "sensors_install": "Установка ДУТ / ДУН",
    "sensors_service": "Сервис ДУТ / ДУН",
    "bus_install": "Монтаж СКУД в автобусах",
    "bus_service": "Сервис оборудования автобусов",
    "other": "Другие работы",
}


def load_mapping(variable):
    location = os.getenv(variable)
    if not location:
        return {}
    mapping = json.loads(Path(location).read_text())
    if not isinstance(mapping, dict):
        raise ValueError(f"{variable} должен содержать JSON-объект")
    return mapping


@dataclass(frozen=True)
class Settings:
    data: Path
    database: str
    username: str
    password: str
    links: dict
    destinations: dict
    telegram_token: str | None
    password_hash: str | None = None
    contact_webhook_token: str | None = None
    channel_labels: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls):
        data = Path(os.getenv("PORTAL_DATA", "data/portal")).resolve()
        links = load_mapping("PORTAL_LINKS")
        for link in links.values():
            parsed = urlsplit(link)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("Для сервисов укажите HTTPS-ссылки без учётных данных")
        destinations = load_mapping("PORTAL_DESTINATIONS")
        for label, chat in destinations.items():
            if not label.strip() or type(chat) is not int or chat == 0:
                raise ValueError("Укажите название получателя и числовой Telegram chat ID")
        database = os.getenv("PORTAL_DATABASE", "")
        if not database.startswith("postgresql+psycopg://"):
            raise ValueError("Укажите PORTAL_DATABASE в формате postgresql+psycopg://…")
        return cls(
            data, database,
            os.getenv("PORTAL_USER", "admin"), os.getenv("PORTAL_PASSWORD", ""),
            links, destinations, os.getenv("PORTAL_TELEGRAM_TOKEN"),
            os.getenv("PORTAL_PASSWORD_HASH"), os.getenv("PORTAL_CONTACT_WEBHOOK_TOKEN"),
            load_mapping("PORTAL_CHANNEL_LABELS"),
        )
