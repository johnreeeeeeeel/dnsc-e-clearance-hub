"""Clearance deadline: N working days, skipping weekends and Philippine holidays (R6).

Holidays come from Nager.Date (https://date.nager.at) and are cached in the holidays_cache table.
If Nager.Date cannot be reached and a year is not cached, only weekends are skipped and the
result says so (holidays_checked = False), which student.js shows to the student.

Settings (.env or the settings table):
    CLEARANCE_START_DATE      YYYY-MM-DD, the day counting starts (optional)
    CLEARANCE_WORKING_DAYS    default 15
If no start date is set, the first day the deadline is computed is saved in the settings table,
so the deadline stays fixed instead of moving every day.
Standard library only.
"""
import json
import time
import urllib.request
from datetime import date, datetime, timedelta

import config

NAGER_URL = "https://date.nager.at/api/v3/PublicHolidays/{year}/PH"
DEFAULT_WORKING_DAYS = 15
RETRY_AFTER_FAILURE = 600          # seconds before trying Nager.Date again after a failure
_failed_until = {}                 # year -> time when we may try again


def _fetch_year(year, timeout=5):
    req = urllib.request.Request(NAGER_URL.format(year=year), headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, list):
        raise ValueError("unexpected holiday response")
    return [(h["date"], str(h.get("localName") or h.get("name") or "Holiday"))
            for h in data if isinstance(h, dict) and isinstance(h.get("date"), str)]


def get_holidays(conn, year, fetch=_fetch_year):
    """Return (set of date objects, checked). checked is False if the year could not be loaded."""
    def cached():
        rows = conn.execute("SELECT date FROM holidays_cache WHERE year = ?", (year,)).fetchall()
        return {date.fromisoformat(r["date"]) for r in rows}

    found = cached()
    if found:
        return found, True
    if _failed_until.get(year, 0) > time.time():
        return set(), False
    try:
        items = fetch(year)
        for d, name in items:
            conn.execute("INSERT OR REPLACE INTO holidays_cache (date, name, year) VALUES (?,?,?)",
                         (d, name, year))
        conn.commit()
        _failed_until.pop(year, None)
        return cached(), True
    except Exception:                                  # network, bad JSON, bad date: weekends only
        _failed_until[year] = time.time() + RETRY_AFTER_FAILURE
        return set(), False


def add_working_days(conn, start, days, fetch=_fetch_year):
    """Count `days` working days after `start`. Returns (deadline date, all holiday years checked)."""
    holidays, checked_all = {}, True
    current, left = start, days
    while left > 0:
        current += timedelta(days=1)
        if current.year not in holidays:
            holidays[current.year], ok = get_holidays(conn, current.year, fetch)
            checked_all = checked_all and ok
        if current.weekday() < 5 and current not in holidays[current.year]:
            left -= 1
    return current, checked_all


def _setting(conn, key):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _start_date(conn, today):
    text = config.get("CLEARANCE_START_DATE") or _setting(conn, "clearance_start")
    if text:
        try:
            return date.fromisoformat(text)
        except ValueError:
            pass
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('clearance_start', ?)",
                 (today.isoformat(),))
    conn.commit()
    return today


def _working_days(conn):
    text = config.get("CLEARANCE_WORKING_DAYS") or _setting(conn, "clearance_working_days")
    try:
        n = int(text)
        return n if 1 <= n <= 365 else DEFAULT_WORKING_DAYS
    except (TypeError, ValueError):
        return DEFAULT_WORKING_DAYS


def deadline_info(conn, today=None, fetch=_fetch_year):
    """The dict student.js expects: deadline, days_left, overdue, holidays_checked."""
    today = today or datetime.now(config.PH_TZ).date()
    deadline, checked = add_working_days(conn, _start_date(conn, today), _working_days(conn), fetch)
    left = (deadline - today).days
    return {"deadline": deadline.isoformat(), "days_left": max(left, 0),
            "overdue": left < 0, "holidays_checked": checked}