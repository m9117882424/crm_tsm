from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil

INSTALLATIONS = frozenset({"chip_install", "gps_install", "sensors_install", "bus_install"})
SERVICE = frozenset({"tanker", "chip_service", "gps_service", "arvento", "sensors_service", "bus_service"})

PLOT_LEFT = 54
PLOT_RIGHT = 860
PLOT_TOP = 16
PLOT_BASE = 196


@dataclass
class ActivityPeriod:
    start: date
    end: date
    label: str
    installations: int = 0
    service: int = 0


@dataclass(frozen=True)
class ActivityPoint:
    period: ActivityPeriod
    x: float
    install_height: float
    service_height: float
    show_label: bool


@dataclass(frozen=True)
class ActivityChart:
    frequency: str
    points: list[ActivityPoint]
    ticks: list[tuple[int, float]]
    bar_width: float
    installations: int
    service: int


def calendar_buckets(start, end):
    days = (end - start).days + 1
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    if days <= 31:
        return "По дням", [start + timedelta(days=offset) for offset in range(days)], "%d.%m"
    if days <= 182:
        first_monday = start - timedelta(days=start.weekday())
        return "По неделям", [
            first_monday + timedelta(days=offset) for offset in range(0, (end - first_monday).days + 1, 7)
        ], "%d.%m"
    if months <= 31:
        first_month = start.year * 12 + start.month - 1
        return "По месяцам", [
            date(month // 12, month % 12 + 1, 1) for month in range(first_month, first_month + months)
        ], "%m.%y"
    years = end.year - start.year + 1
    stride = ceil(years / 30)
    frequency = "По годам" if stride == 1 else f"Интервал {stride} г."
    return frequency, [date(year, 1, 1) for year in range(start.year, end.year + 1, stride)], "%Y"


def activity_chart(start, end, rows):
    frequency, boundaries, date_format = calendar_buckets(start, end)
    periods = [
        ActivityPeriod(max(start, boundary),
                       boundaries[index + 1] - timedelta(days=1) if index + 1 < len(boundaries) else end,
                       max(start, boundary).strftime(date_format))
        for index, boundary in enumerate(boundaries)
    ]
    period_index = 0
    installations = service = 0
    for day, category, quantity in rows:
        while day > periods[period_index].end:
            period_index += 1
        period = periods[period_index]
        if category in INSTALLATIONS:
            period.installations += quantity
            installations += quantity
        elif category in SERVICE:
            period.service += quantity
            service += quantity
    if not installations and not service:
        return ActivityChart(frequency, [], [], 0, 0, 0)

    peak = max(max(period.installations, period.service) for period in periods)
    raw_step = (peak + 3) // 4
    magnitude = 10 ** (len(str(raw_step)) - 1)
    step = next(magnitude * factor for factor in (1, 2, 5, 10) if magnitude * factor >= raw_step)
    ceiling = ((peak + step - 1) // step) * step
    scale = (PLOT_BASE - PLOT_TOP) / ceiling
    spacing = (PLOT_RIGHT - PLOT_LEFT) / len(periods)
    label_stride = ceil(len(periods) / 12)
    points = [
        ActivityPoint(period, PLOT_LEFT + (index + 0.5) * spacing,
                      round(period.installations * scale, 2), round(period.service * scale, 2),
                      index % label_stride == 0)
        for index, period in enumerate(periods)
    ]
    ticks = [(value, round(PLOT_BASE - value * scale, 2)) for value in range(0, ceiling + 1, step)]
    return ActivityChart(frequency, points, ticks, min(26, spacing * 0.36), installations, service)
