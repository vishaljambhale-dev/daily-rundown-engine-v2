"""News window and NSE trading calendar.

Default window: 09:00 IST on the last trading day before the rundown date, to
06:00 IST on the rundown date. Weekends and NSE holidays widen it, e.g. a
Monday rundown covers Friday 09:00 to Monday 06:00.
Holidays live in rundown_config.toml [holidays.dates]; the source each year is
the NSE trading-holiday circular.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def holidays(cfg) -> dict[date, str]:
    return {date.fromisoformat(k): v for k, v in cfg.get("holidays", {}).get("dates", {}).items()}


def holiday_years(cfg) -> set[int]:
    return {d.year for d in holidays(cfg)}


def closed_reason(day: date, cfg) -> str:
    """Why NSE is shut on this day ('' if it is a trading day)."""
    if day.weekday() >= 5:
        return "weekend"
    return holidays(cfg).get(day, "")


def previous_trading_day(day: date, cfg) -> date:
    d = day - timedelta(days=1)
    for _ in range(30):
        if not closed_reason(d, cfg):
            return d
        d -= timedelta(days=1)
    raise ValueError(f"no trading day found in the 30 days before {day}")


def _hhmm(text: str) -> time:
    h, m = text.split(":")
    return time(int(h), int(m))


def default_window(day: date, cfg) -> tuple[datetime, datetime]:
    tz = ZoneInfo(cfg["app"]["timezone"])
    w = cfg["window"]
    start = datetime.combine(previous_trading_day(day, cfg), _hhmm(w["start_time"]), tz)
    end = datetime.combine(day, _hhmm(w["end_time"]), tz)
    return start, end


def fetch_age(fetched_at: str, now: datetime) -> tuple[str, bool]:
    """('3 h 20 min ago', is_old) for a stored fetch timestamp; ('', False) if it can't be read.

    is_old is True from 2 hours on, so the app can nudge a fresh fetch.
    """
    try:
        then = datetime.fromisoformat(fetched_at)
    except (TypeError, ValueError):
        return "", False
    if then.tzinfo is None and now.tzinfo is not None:
        then = then.replace(tzinfo=now.tzinfo)
    minutes = max(0, int((now - then).total_seconds() // 60))
    hours, mins = divmod(minutes, 60)
    if hours >= 24:
        text = f"{hours // 24} d {hours % 24} h ago"
    elif hours:
        text = f"{hours} h {mins} min ago"
    else:
        text = "just now" if mins < 1 else f"{mins} min ago"
    return text, minutes >= 120
