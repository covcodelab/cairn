from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.templating import Jinja2Templates

from cairn.nav import nav_items

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.globals["nav_items"] = nav_items


UK = ZoneInfo("Europe/London")


def uk_local(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UK)


def format_date(value: date) -> str:
    if isinstance(value, datetime):
        value = uk_local(value)
    return f"{value.day} {value:%B %Y}"


def format_time(value: datetime) -> str:
    if (value.hour, value.minute) == (0, 0):
        return "midnight"
    if (value.hour, value.minute) == (12, 0):
        return "midday"
    hour = value.hour % 12 or 12
    return f"{hour}:{value:%M}{'am' if value.hour < 12 else 'pm'}"


def format_datetime(value: datetime) -> str:
    local = uk_local(value)
    return f"{format_date(local)} at {format_time(local)}"


templates.env.filters["govuk_date"] = format_date
templates.env.filters["govuk_datetime"] = format_datetime
