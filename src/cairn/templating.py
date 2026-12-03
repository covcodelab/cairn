from datetime import date, datetime
from pathlib import Path

from fastapi.templating import Jinja2Templates

from cairn.nav import nav_items

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.globals["nav_items"] = nav_items


def format_date(value: date) -> str:
    return f"{value.day} {value:%B %Y}"


def format_datetime(value: datetime) -> str:
    hour = value.hour % 12 or 12
    return f"{format_date(value)} at {hour}:{value:%M}{'am' if value.hour < 12 else 'pm'}"


templates.env.filters["govuk_date"] = format_date
templates.env.filters["govuk_datetime"] = format_datetime
